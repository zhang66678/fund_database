"""分红异常按同份额的 AKShare 事件核对, 仅提交证据支持的记录."""

from datetime import date
from decimal import Decimal
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pandas as pd

from database.connection import ROOT
from database.schema import TABLES
from etl.import_snapshot import normalize


TABLE = "fund_dividend"
KEYS = list(TABLES[TABLE]["key"])
FIELDS = list(TABLES[TABLE]["columns"])


def review_dividends(code, _day=None):
    try:
        if importlib.util.find_spec("akshare") is None:
            raise ValueError("当前 Python 缺少 AKShare")
        result = subprocess.run([sys.executable, "-X", "utf8", "-m", "api.akshare_dividend", code],
                                cwd=ROOT, capture_output=True, encoding="utf-8", timeout=180)
        if result.returncode:
            error = result.stderr.strip().splitlines()
            raise ValueError("AKShare 分红请求失败: " + (error[-1][:200] if error else str(result.returncode)))
        return json.loads(result.stdout), None
    except Exception as exc:
        return None, str(exc)[:250] or type(exc).__name__


def _valid(row):
    amount = row.div_cash
    if amount is not None and (not amount.is_finite() or not 0 <= amount < 10**14):
        return False
    if row.div_proc not in ("实施", "implemented"):
        return True
    if amount is None or amount <= 0:
        return False
    return not ((pd.notna(row.record_date) and row.record_date > row.ex_date)
                or (pd.notna(row.pay_date) and row.pay_date < row.ex_date))


def audit_dividends(connection, prepared):
    record, _, details = prepared
    raw = details.pop("_dividend_raw", None)
    result = record.get("details", {}).get(TABLE)
    if result is None:
        return
    code = record["code"]
    stored = connection.execute("SELECT " + ",".join(FIELDS) + " FROM fund_dividend WHERE ts_code=?", [code]).fetchall()
    local = pd.DataFrame(stored, columns=FIELDS)
    frame = details.get(TABLE)
    reasons = []
    if result["status"] == "failed":
        reasons.append(result.get("error", "Tushare 分红失败"))
    if frame is not None and not all(_valid(row) for row in frame.itertuples()):
        reasons.append("分红金额或日期无效")
    if frame is not None and len(local):
        incoming = {tuple(getattr(row, key) for key in KEYS): row for row in frame.itertuples()}
        for row in local.itertuples():
            key = tuple(getattr(row, field) for field in KEYS)
            other = incoming.get(key)
            if other is None and row.div_proc in ("实施", "implemented"):
                reasons.append("Tushare 缺少库内已实施分红")
            elif other is not None and any(pd.notna(getattr(row, field)) and pd.notna(getattr(other, field))
                    and getattr(row, field) != getattr(other, field) for field in FIELDS if field not in KEYS):
                reasons.append("分红与库内记录不一致")
    if frame is not None and frame.empty and local.empty:
        evidence = connection.execute("""
            WITH n AS (SELECT nav_date,unit_nav,accum_nav FROM fund_nav WHERE ts_code=?
                QUALIFY row_number() OVER (PARTITION BY nav_date ORDER BY ann_date DESC)=1),
            changes AS (SELECT unit_nav,lag(unit_nav) OVER w AS prev_unit,
                accum_nav-unit_nav-lag(accum_nav-unit_nav) OVER w AS cash FROM n
                WINDOW w AS (ORDER BY nav_date))
            SELECT count(*) FROM changes WHERE unit_nav<prev_unit AND cash>0.0002
        """, [code]).fetchone()[0]
        if evidence:
            reasons.append("净值显示可能分红但接口返回空表")
    if not reasons:
        return
    details.pop(TABLE, None)
    audit = {"triggers": list(dict.fromkeys(reasons)), "source": "akshare_eastmoney", "unresolved": []}
    record["dividend_audit"] = audit
    result["status"] = "partial"
    result.setdefault("error", "; ".join(audit["triggers"]))
    if raw is not None and not raw.empty:
        audit_dir = Path(raw.attrs["audit_dir"])
        audit_dir.mkdir(parents=True, exist_ok=True)
        raw_file = audit_dir / f"dividend_{code}_tushare.csv"
        raw.to_csv(raw_file, index=False, encoding="utf-8-sig")
        audit["raw_file"] = str(raw_file)
    reference, error = yield code, None
    if error:
        audit["unresolved"].append(error)
        return
    reference_frame = pd.DataFrame(reference)
    if raw is None or raw.empty:
        audit["reference_events"] = len(reference)
        audit["unresolved"].append("缺少 Tushare 公告版本, 保留原库且不猜填公告日")
        return
    # 先隔离原始记录, 复核只选择源数据中与公开事件一致的版本.
    reference_frame.to_csv(audit_dir / f"dividend_{code}_akshare.csv", index=False, encoding="utf-8-sig")
    references = {}
    for event in reference:
        day = date.fromisoformat(event["ex_date"])
        amount = Decimal(event["div_cash"])
        if day in references or not amount.is_finite() or not 0 < amount < 10**14:
            audit["unresolved"].append("AKShare 分红事件重复或金额无效")
            return
        references[day] = event
    approved, reviewed = [], []
    for key, group in raw.groupby(KEYS, sort=False, dropna=False):
        try:
            normal, _ = normalize(TABLE, group)
            old = local.loc[local[KEYS].eq(normal.iloc[0][KEYS]).all(axis=1)]
            changed = any(pd.notna(old.iloc[0][field]) and pd.notna(normal.iloc[0][field])
                          and old.iloc[0][field] != normal.iloc[0][field]
                          for field in FIELDS if field not in KEYS) if len(old) else False
            if not changed and all(_valid(row) for row in normal.itertuples()):
                approved.append(normal)
                continue
        except (ValueError, ArithmeticError):
            pass
        candidates = []
        for index in group.index:
            try:
                single, _ = normalize(TABLE, group.loc[[index]])
                row = next(single.itertuples())
                event = references.get(row.ex_date)
                if row.ts_code != code or not _valid(row) or row.div_proc not in ("实施", "implemented"):
                    continue
                if event and row.div_cash == Decimal(event["div_cash"]) and all(
                        pd.isna(getattr(row, field)) or str(getattr(row, field)) == event[other]
                        for field, other in (("record_date", "record_date"), ("pay_date", "pay_date"), ("net_ex_date", "ex_date"))):
                    candidates.append(index)
            except (ValueError, ArithmeticError):
                continue
        try:
            if not candidates:
                # 未实施的正常方案仍保留, 不能用已实施事件改写其他进度.
                normal, _ = normalize(TABLE, group)
                if all(_valid(row) and row.div_proc not in ("实施", "implemented") for row in normal.itertuples()):
                    approved.append(normal)
                    continue
                raise ValueError("无匹配的 AKShare 分红证据")
            chosen, _ = normalize(TABLE, group.loc[candidates])
            approved.append(chosen)
            reviewed.append(chosen)
        except (ValueError, ArithmeticError) as exc:
            audit["unresolved"].append(f"{key}: {exc}")
    if len(local):
        source_keys = set(raw[KEYS].astype(str).itertuples(index=False, name=None))
        for row in local.itertuples():
            key = (row.ts_code, row.ann_date.strftime("%Y%m%d"), row.ex_date.strftime("%Y%m%d"), row.div_proc)
            if key not in source_keys and row.div_proc in ("实施", "implemented"):
                audit["unresolved"].append(f"库内分红未返回: {row.ex_date}")
    approved_frame = pd.concat(approved, ignore_index=True) if approved else pd.DataFrame(columns=FIELDS)
    review_file = audit_dir / f"dividend_{code}_approved.csv"
    approved_frame.to_csv(review_file, index=False, encoding="utf-8-sig")
    audit.update(review_file=str(review_file), confirmed_rows=sum(len(group) for group in reviewed))
    if len(approved_frame):
        details[TABLE] = approved_frame
    if not audit["unresolved"]:
        result.pop("error", None)
        result["status"] = "ok"
