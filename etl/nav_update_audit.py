"""日常净值写入前审核, 异常区间使用 AKShare 核对并接续."""

from datetime import date, timedelta
from decimal import Decimal
import importlib.util
import json
import logging
import subprocess

import pandas as pd

from api.akshare_nav import fetch_nav
from database.connection import ROOT
from database.schema import TABLES
from database.writer import write_batch
from etl.import_snapshot import normalize
from etl.nav_reconcile import _check_interval


GAP_TOLERANCE = Decimal("0.02")
PRECISION = Decimal("0.0000000001")


def fetch_reference(code):
    if importlib.util.find_spec("akshare") is not None:
        import akshare

        akshare.set_timeout((10, 30))
        return fetch_nav(akshare, code)
    python = ROOT.parent / "akshare/.venv/Scripts/python.exe"
    if not python.is_file():
        raise ValueError("请安装 AKShare 或保留相邻 akshare 项目的虚拟环境")
    result = subprocess.run([str(python), "-X", "utf8", "-m", "api.akshare_nav", code], cwd=ROOT,
                            capture_output=True, encoding="utf-8", timeout=180)
    if result.returncode:
        error = result.stderr.strip().splitlines()
        raise ValueError("AKShare 请求失败: " + (error[-1][:200] if error else str(result.returncode)))
    data = json.loads(result.stdout)

    def series(key):
        return pd.Series({date.fromisoformat(day): value for day, value in data[key]}, dtype=float).sort_index()
    return series("unit"), series("accum"), {date.fromisoformat(d): v for d, v in data["cash"]}, set(map(date.fromisoformat, data["splits"]))


def _interval(previous, current):
    return {"prev_date": str(previous["nav_date"]), "nav_date": str(current["nav_date"]),
            "unit_nav": str(current["unit_nav"] or ""), "prev_unit_nav": str(previous["unit_nav"] or ""),
            "accum_nav": str(current["accum_nav"] or ""), "prev_accum_nav": str(previous["accum_nav"] or ""),
            "adj_move_pct": str((current["adj_nav"] / previous["adj_nav"] - 1) * 100)
                if current["adj_nav"] and previous["adj_nav"] and min(current["adj_nav"], previous["adj_nav"]) > 0 else ""}


def _calendar(connection, source, start, cutoff, context):
    rows = context["rows"]
    required = set(pd.date_range(start, cutoff).date) if start <= cutoff else set()
    if not required - rows.keys() or context.get("error"):
        return rows
    try:
        for year in range(start.year, cutoff.year + 1):
            left, right = max(start, date(year, 1, 1)), min(cutoff, date(year, 12, 31))
            dates = set(pd.date_range(left, right).date)
            if not dates - rows.keys():
                continue
            raw = source.query("trade_cal", "exchange,cal_date,is_open", exchange="SSE",
                               start_date=left.strftime("%Y%m%d"), end_date=right.strftime("%Y%m%d"))
            frame, _ = normalize("trade_calendar", raw)
            if set(frame.cal_date) != dates or not frame.exchange.eq("SSE").all() or not frame.is_open.isin([0, 1]).all():
                raise ValueError("交易日历不完整")
            write_batch(connection, {"trade_calendar": frame})
            rows.update(zip(frame.cal_date, frame.is_open))
    except Exception as exc:
        context["error"] = str(exc)[:250]
    return rows


def audit_update(connection, prepared, *, end, source, calendar_context):
    record, frames, details = prepared
    if "fund_nav" not in frames:
        return prepared
    incoming = frames["fund_nav"].copy()
    code = record["code"]
    start = date.fromisoformat(record["start"])
    basic = connection.execute("SELECT found_date, due_date, delist_date, fund_type FROM fund_basic WHERE ts_code=?", [code]).fetchone()
    cutoff = min(end, date.today() - timedelta(days=1))
    terminal = [d for d in basic[1:3] if d is not None] if basic else []
    cutoff = min([cutoff, *terminal])
    stored = connection.execute("""
        WITH latest AS (
            SELECT * FROM fund_nav WHERE ts_code=? AND nav_date<=?
            QUALIFY row_number() OVER (PARTITION BY nav_date ORDER BY ann_date DESC NULLS LAST)=1
        ) SELECT ts_code, ann_date, nav_date, unit_nav, accum_nav, adj_nav, accum_div FROM latest
        WHERE nav_date>=? OR nav_date=(SELECT max(nav_date) FROM latest WHERE nav_date<?)
        ORDER BY nav_date
    """, [code, end, start, start]).fetchall()
    columns = list(TABLES["fund_nav"]["columns"])
    local = {row[2]: dict(zip(columns, row)) for row in stored}
    rows = dict(local)
    for row in incoming.sort_values("ann_date").to_dict("records"):
        if row["nav_date"] not in rows or row["ann_date"] >= rows[row["nav_date"]]["ann_date"]:
            rows[row["nav_date"]] = row
    calendar = _calendar(connection, source, start, cutoff, calendar_context)
    expected = {day for day, opened in calendar.items() if opened == 1 and start <= day <= cutoff}
    missing = sorted(expected - rows.keys())
    summary = {"missing_open_dates": list(map(str, missing)), "corrected_dates": [], "filled_dates": [], "unresolved": []}
    record["nav_audit"] = summary
    required = set(pd.date_range(start, cutoff).date) if start <= cutoff else set()
    if calendar_context.get("error") or required - calendar.keys():
        summary["calendar_error"] = calendar_context.get("error") or "交易日历未覆盖审核区间"
    dividend = details.get("fund_dividend")
    if dividend is None:
        dividend = connection.execute("SELECT ex_date, net_ex_date, div_cash, div_proc FROM fund_dividend WHERE ts_code=?", [code]).fetchdf()
    cash = {}
    for item in dividend.to_dict("records"):
        if item.get("div_proc") not in ("实施", "implemented") or not item.get("div_cash") or item["div_cash"] <= 0:
            continue
        day = item.get("net_ex_date")
        if pd.isna(day):
            day = item.get("ex_date")
        if pd.isna(day):
            continue
        day = pd.Timestamp(day).date()
        amount = float(item["div_cash"])
        if day in cash and cash[day] != amount:
            cash[day] = float("nan")
        else:
            cash[day] = amount
    local_unit = pd.Series({d: float(r["unit_nav"]) for d,r in rows.items() if r["unit_nav"] and r["unit_nav"]>0}).sort_index()
    local_accum = pd.Series({d: float(r["accum_nav"]) for d,r in rows.items() if r["accum_nav"] and r["accum_nav"]>0}).sort_index()
    reference = None
    fetch_error = None
    previous = None
    scale = Decimal(1)
    updates = {}
    unresolved_from = None
    for day in sorted(set(rows) | expected):
        current = rows.get(day)
        if day < start:
            previous = current
            continue
        bad = current is None or not current["unit_nav"] or current["unit_nav"] <= 0 or not current["adj_nav"] or current["adj_nav"] <= 0
        adjusted = None
        if not bad:
            adjusted = (current["adj_nav"] * scale).quantize(PRECISION)
            if previous and previous["adj_nav"] and previous["adj_nav"] > 0 and previous["unit_nav"] and previous["unit_nav"] > 0:
                gap = abs(adjusted / previous["adj_nav"] - current["unit_nav"] / previous["unit_nav"])
                if gap >= GAP_TOLERANCE:
                    check = _interval(previous, {**current, "adj_nav": adjusted})
                    bad = _check_interval(check, local_unit, local_accum, cash, set())["review_status"] != "consistent_with_akshare"
        if bad:
            try:
                if reference is None:
                    if fetch_error:
                        raise ValueError(fetch_error)
                    if basic and basic[3] and "货币" in basic[3]:
                        raise ValueError("货币基金异常需要单独核对")
                    try:
                        logging.info("AKShare 净值复核 %s: %s", code, day)
                        reference = fetch_reference(code)
                    except Exception as exc:
                        fetch_error = str(exc)[:250]
                        raise ValueError(fetch_error) from None
                unit, accum, _, _ = reference
                if day not in unit or day not in accum:
                    raise ValueError("AKShare 缺少当日单位或累计净值")
                if current and (not current["unit_nav"] or current["unit_nav"] <= 0):
                    raise ValueError("当日单位净值无效, 需要核对后再写入")
                candidate = current or {"ts_code": code, "nav_date": day, "ann_date": day,
                                        "unit_nav": Decimal(str(unit[day])), "accum_nav": Decimal(str(accum[day])),
                                        "adj_nav": None, "accum_div": None}
                if previous is None and basic and day == basic[0] and unit[day] == accum[day] == 1:
                    adjusted = Decimal(1)
                else:
                    if not previous or not previous["adj_nav"] or previous["adj_nav"] <= 0:
                        raise ValueError("缺少有效的前一笔复权净值")
                    check = _check_interval(_interval(previous, candidate), *reference)
                    if check["review_status"] not in ("consistent_with_akshare", "adj_return_discrepancy", "missing_tushare_adj_return"):
                        raise ValueError(check["review_status"])
                    gain = Decimal(str(check["reference_move_pct"])) / 100 + 1
                    if gain <= 0 or not gain.is_finite():
                        raise ValueError("AKShare 核验收益无效")
                    adjusted = (previous["adj_nav"] * gain).quantize(PRECISION)
                if current and current["adj_nav"] and current["adj_nav"] > 0:
                    scale = adjusted / current["adj_nav"]
                current = candidate
            except Exception as exc:
                summary["unresolved"].append({"nav_date": str(day), "reason": str(exc)[:250]})
                unresolved_from = day
                break
        if adjusted is None or not 0 < adjusted < 10**14:
            summary["unresolved"].append({"nav_date": str(day), "reason": "复权净值无效或超出存储范围"})
            unresolved_from = day
            break
        if day not in rows:
            summary["filled_dates"].append(str(day))
        elif adjusted != current["adj_nav"]:
            summary["corrected_dates"].append(str(day))
        current = {**current, "adj_nav": adjusted}
        updates[day] = current
        previous = current
    if unresolved_from:
        incoming = incoming.loc[incoming.nav_date.lt(unresolved_from)]
    # 已审核日期仅提交最终一条公告版本, 防止旧版本覆盖或绕开审核.
    incoming = incoming.loc[~incoming.nav_date.isin(updates)]
    incoming_days = set(frames["fund_nav"].nav_date)
    corrected_days = set(summary["corrected_dates"])
    approved = [r for day,r in updates.items() if day in incoming_days or day not in local or str(day) in corrected_days]
    frames["fund_nav"] = pd.concat([incoming, pd.DataFrame(approved, columns=columns)], ignore_index=True)
    if summary["unresolved"] or summary.get("calendar_error"):
        record["status"] = "partial"
        logging.warning("净值审核未完成 %s: %s", code, summary["unresolved"] or summary.get("calendar_error"))
    elif summary["filled_dates"] and record["status"] == "empty_nav":
        record["status"] = "ok"
    return prepared
