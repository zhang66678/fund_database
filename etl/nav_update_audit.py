"""日常净值写入前审核, 异常区间使用 AKShare 核对并接续."""

from datetime import date, timedelta
from decimal import Decimal
import importlib.util
import json
import logging
import subprocess
import sys

import pandas as pd
from duckdb import InterruptException

from database.connection import ROOT
from database.repository import uses_money_yield
from database.schema import TABLES
from database.writer import write_batch
from etl.import_snapshot import normalize
from etl.nav_reconcile import _check_interval


GAP_TOLERANCE = Decimal("0.02")
PRECISION = Decimal("0.0000000001")


def fetch_reference(code, day):
    if importlib.util.find_spec("akshare") is None:
        raise ValueError("当前 Python 缺少 AKShare, 请用项目 .venv 安装 requirements.txt")
    try:
        result = subprocess.run([sys.executable, "-X", "utf8", "-m", "api.akshare_nav", code, str(day)], cwd=ROOT,
                                capture_output=True, encoding="utf-8", timeout=180)
    except subprocess.TimeoutExpired:
        raise ValueError("AKShare 单只基金复核超过 180 秒") from None
    if result.returncode:
        error = result.stderr.strip().splitlines()
        raise ValueError("AKShare 请求失败: " + (error[-1][:200] if error else str(result.returncode)))
    data = json.loads(result.stdout)

    def series(key):
        return pd.Series({date.fromisoformat(day): value for day, value in data[key]}, dtype=float).sort_index()
    return series("unit"), series("accum"), {date.fromisoformat(d): v for d, v in data["cash"]}, set(map(date.fromisoformat, data["splits"]))


def review_reference(code, day):
    """后台线程只获取复核数据, 不使用数据库连接."""
    logging.info("AKShare 净值复核 %s: %s", code, day)
    try:
        return fetch_reference(code, day), None
    except Exception as exc:
        return None, str(exc)[:250] or type(exc).__name__


def _interval(previous, current):
    return {"prev_date": str(previous["nav_date"]), "nav_date": str(current["nav_date"]),
            "unit_nav": str(current["unit_nav"] or ""), "prev_unit_nav": str(previous["unit_nav"] or ""),
            "accum_nav": str(current["accum_nav"] or ""), "prev_accum_nav": str(previous["accum_nav"] or ""),
            "adj_move_pct": str((current["adj_nav"] / previous["adj_nav"] - 1) * 100)
                if current["adj_nav"] and previous["adj_nav"] and min(current["adj_nav"], previous["adj_nav"]) > 0 else ""}


def _calendar(connection, source, start, cutoff, context, required):
    rows = context["rows"]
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
    except InterruptException:
        raise
    except Exception as exc:
        context["error"] = str(exc)[:250]
    return rows


def _local_reference(connection, code, rows, details, *, incremental_dividends=False):
    dividend = details.get("fund_dividend")
    if dividend is None or incremental_dividends:
        columns = ["ann_date", "ex_date", "net_ex_date", "div_cash", "div_proc"]
        stored = connection.execute("SELECT " + ",".join(columns) + " FROM fund_dividend WHERE ts_code=?", [code]).fetchall()
        local = pd.DataFrame(stored, columns=columns)
        dividend = local if dividend is None else pd.concat([local, dividend[columns]], ignore_index=True).drop_duplicates(
            ["ann_date", "ex_date", "div_proc"], keep="last")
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
    return local_unit, local_accum, cash, set()


def _disclosure_rule(code, name, fund_type, context):
    if code in context["disclosure_overrides"]:
        return context["disclosure_overrides"][code]
    labels = f"{name or ''} {fund_type or ''} {context['categories'].get(code) or ''}".upper()
    if "FOF" in labels or "基金中基金" in labels:
        return 3, "trading"
    if "QDII" in labels:
        return 2, "trading"
    return 1, "calendar"


def _pending_disclosure_dates(missing, latest_nav_day, completed_through, calendar, grace):
    """仅延后末尾缺失的净值日, 宽限日结束后恢复检查."""
    days, day_type = grace
    tail = sorted(day for day in missing if latest_nav_day is None or day > latest_nav_day)
    if not tail or days == 0:
        return []
    if day_type == "calendar":
        return [day for day in tail if (completed_through - day).days < days]

    # shortcut: 特殊基金以 SSE 开市日近似工作日, 有个别披露规则时按代码配置.
    day = completed_through
    while day > tail[0]:
        if day not in calendar:
            return []  # 日历不足以确认仍在披露期, 继续原缺失检查.
        days -= calendar[day]
        if days == 0:
            return [missing_day for missing_day in tail if missing_day >= day]
        day -= timedelta(days=1)
    return tail


def _calculated_adj_nav(previous, current, cash, splits):
    """以前一笔有效复权净值为基准, 按已确认的权益事件接续."""
    if not current or not current["unit_nav"] or current["unit_nav"] <= 0:
        raise ValueError("缺少有效单位净值, 无法计算复权净值")
    if not previous or not previous["adj_nav"] or previous["adj_nav"] <= 0 or not previous["unit_nav"] or previous["unit_nav"] <= 0:
        raise ValueError("缺少有效的前一笔单位或复权净值")
    day = current["nav_date"]
    start = previous["nav_date"]
    events = [(d, Decimal(str(value))) for d, value in cash.items() if start < d <= day]
    conversions = [(d, ratio) for d, ratio in splits.items() if start < d <= day]
    if len(events) + len(conversions) > 1 or any(d != day for d, _ in events + conversions):
        raise ValueError("净值区间有多笔权益事件或缺少事件日单位净值")
    amount = events[0][1] if events else Decimal(0)
    ratio = conversions[0][1] if conversions else Decimal(1)
    if not amount.is_finite() or not 0 <= amount < previous["unit_nav"]:
        raise ValueError("本地分红金额冲突或无效")
    if ratio is None or not ratio.is_finite() or ratio <= 0:
        raise ValueError("份额折算比例缺失或冲突")
    gain = current["unit_nav"] * ratio / (previous["unit_nav"] - amount)
    if not events and not conversions and abs(gain - 1) >= Decimal(".20"):
        raise ValueError("单位净值大幅涨跌且缺少可核实的权益事件")
    return (previous["adj_nav"] * gain).quantize(PRECISION)


def audit_update(connection, prepared, *, end, source, calendar_context):
    """本地审核在主线程执行, 需要 AKShare 时交出请求并等待结果后续审."""
    record, frames, details = prepared
    if "fund_nav" not in frames:
        return
    local_adjustment = record.get("local_adj_nav", False)
    online_splits = frames.pop("_split_ratios", {})
    if local_adjustment and record.get("details", {}).get("fund_dividend", {}).get("status") not in ("ok", "empty"):
        frames.pop("fund_nav")
        message = "分红数据本轮未通过复核, 暂缓计算复权净值"
        record.update(status="partial", nav_audit={"error": message})
        logging.warning("净值审核未完成 %s: %s", record["code"], message)
        return
    incoming = frames["fund_nav"].copy()
    code = record["code"]
    start = date.fromisoformat(record["start"])
    basic = connection.execute("""
        SELECT found_date, due_date, delist_date, fund_type, purc_startdate, redm_startdate
        FROM fund_basic WHERE ts_code=?
    """, [code]).fetchone()
    completed_through = calendar_context["completed_through"]
    cutoff = min(end, completed_through)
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
            old = local.get(row["nav_date"])
            if local_adjustment and old and row["unit_nav"] == old["unit_nav"]:
                row.update(accum_nav=old["accum_nav"], accum_div=old["accum_div"])
            rows[row["nav_date"]] = row
    required = set(pd.date_range(start, cutoff).date) if start <= cutoff else set()
    calendar = _calendar(connection, source, start, cutoff, calendar_context, required)
    expected = {day for day in required if calendar.get(day) == 1}
    latest_nav_day = max(rows, default=None)
    latest_stored = calendar_context["latest_stored_nav"].get(code)
    if latest_stored and (latest_nav_day is None or latest_stored > latest_nav_day):
        latest_nav_day = latest_stored
    pending = _pending_disclosure_dates(
        expected - rows.keys(), latest_nav_day, completed_through, calendar,
        _disclosure_rule(code, record.get("name"), basic[3] if basic else None, calendar_context),
    )
    if basic and basic[0]:
        # 首次开放前至少每周披露一次, 成立首周内不要求逐个开市日都有净值.
        first_daily = min([basic[0] + timedelta(days=7), *(d for d in basic[4:] if d is not None)])
        pending = sorted(set(pending) | {day for day in expected - rows.keys() if basic[0] <= day < first_daily})
    expected.difference_update(pending)
    summary = {"missing_open_dates": list(map(str, sorted(expected - rows.keys()))),
               "pending_disclosure_dates": list(map(str, pending)),
               "corrected_dates": [], "filled_dates": [], "unresolved": []}
    record["nav_audit"] = summary
    if calendar_context.get("error") or required - calendar.keys():
        summary["calendar_error"] = calendar_context.get("error") or "交易日历未覆盖审核区间"
    local_reference = None
    if local_adjustment:
        _, _, cash, _ = _local_reference(connection, code, rows, details,
                                         incremental_dividends="start" in record["details"]["fund_dividend"])
        splits = dict(connection.execute("SELECT event_date,split_ratio FROM fund_split WHERE ts_code=?", [code]).fetchall())
        for split_day, ratio in online_splits.items():
            stored_ratio = splits.get(split_day)
            if ratio is not None and stored_ratio is not None and abs(stored_ratio-ratio) > Decimal(".0001"):
                splits[split_day] = None
            elif stored_ratio is None:
                splits[split_day] = ratio
    reference = None
    gap_review_failed = False
    previous = None
    scale = Decimal(1)
    updates = {}
    unresolved_from = None
    for day in sorted(set(rows) | expected):
        current = rows.get(day)
        if day < start:
            previous = current
            continue
        if current is None and (local_adjustment or (gap_review_failed and reference is None)):
            continue
        bad = current is None or not current["unit_nav"] or current["unit_nav"] <= 0 or not current["adj_nav"] or current["adj_nav"] <= 0
        adjusted = None
        if local_adjustment:
            try:
                adjusted = _calculated_adj_nav(previous, current, cash, splits)
            except (ValueError, ArithmeticError) as exc:
                summary["unresolved"].append({"nav_date": str(day), "reason": str(exc)})
                unresolved_from = day
                break
            bad = False
        elif not bad:
            adjusted = (current["adj_nav"] * scale).quantize(PRECISION)
            if previous and previous["adj_nav"] and previous["adj_nav"] > 0 and previous["unit_nav"] and previous["unit_nav"] > 0:
                gap = abs(adjusted / previous["adj_nav"] - current["unit_nav"] / previous["unit_nav"])
                if gap >= GAP_TOLERANCE:
                    check = _interval(previous, {**current, "adj_nav": adjusted})
                    if local_reference is None:
                        local_reference = _local_reference(
                            connection, code, rows, details,
                            incremental_dividends="start" in record.get("details", {}).get("fund_dividend", {}),
                        )
                    bad = _check_interval(check, *local_reference)["review_status"] != "consistent_with_akshare"
        if bad:
            try:
                if current and (not current["unit_nav"] or current["unit_nav"] <= 0):
                    raise ValueError("当日单位净值无效, 需要核对后再写入")
                can_seed = previous is None and basic and day == basic[0]
                if not can_seed and (not previous or not previous["adj_nav"] or previous["adj_nav"] <= 0):
                    raise ValueError("缺少有效的前一笔复权净值")
                if reference is None:
                    if basic and uses_money_yield(code, basic[3]):
                        raise ValueError("货币基金异常需要单独核对")
                    reference, fetch_error = yield code, day
                    if fetch_error:
                        raise ValueError(fetch_error)
                unit, accum, _, _ = reference
                if day not in unit or day not in accum:
                    raise ValueError("AKShare 缺少当日单位或累计净值")
                candidate = current or {"ts_code": code, "nav_date": day, "ann_date": day,
                                        "unit_nav": Decimal(str(unit[day])), "accum_nav": Decimal(str(accum[day])),
                                        "adj_nav": None, "accum_div": None}
                if can_seed and unit[day] == accum[day] == 1:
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
                if current is None:
                    gap_review_failed = True
                    summary.setdefault("first_unfilled_gap", {"nav_date": str(day), "reason": str(exc)[:250]})
                    continue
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
        summary["blocked_from"] = str(unresolved_from)
        incoming = incoming.loc[incoming.nav_date.lt(unresolved_from)]
    # 已审核日期仅提交最终一条公告版本, 防止旧版本覆盖或绕开审核.
    incoming = incoming.loc[~incoming.nav_date.isin(updates)]
    incoming_days = set(frames["fund_nav"].nav_date)
    corrected_days = set(summary["corrected_dates"])
    approved = [r for day,r in updates.items() if day in incoming_days or day not in local or str(day) in corrected_days]
    frames["fund_nav"] = pd.concat([incoming, pd.DataFrame(approved, columns=columns)], ignore_index=True)
    if local_adjustment:
        new_splits = [(code, day, ratio) for day, ratio in online_splits.items()
                      if day in updates and ratio is not None and splits[day] == ratio]
        if new_splits:
            frames["fund_split"] = pd.DataFrame(new_splits, columns=list(TABLES["fund_split"]["columns"]))
    missing_count = len(summary["missing_open_dates"]) - len(summary["filled_dates"])
    if missing_count or summary["unresolved"] or summary.get("calendar_error"):
        record["status"] = "partial"
        logging.warning("净值审核未完成 %s: %s", code, summary["unresolved"] or summary.get("calendar_error")
                        or f"{missing_count} 个开市日缺口待核对")
    elif summary["filled_dates"] and record["status"] == "empty_nav":
        record["status"] = "ok"
