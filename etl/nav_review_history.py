"""复用已有的净值核对结论, 原值发生变化时重新筛查."""

import csv
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pandas as pd

from etl.nav_reconcile import RETURN_TOLERANCE_PP


DATES = ("ann_date", "nav_date", "prev_date")
PRICES = ("unit_nav", "prev_unit_nav", "accum_nav", "prev_accum_nav", "adj_nav", "prev_adj_nav")
REQUIRED = {"ts_code", "review_status", *DATES, *PRICES}


def matches_reference_return(row):
    """旧复核曾接受两种公式, 一致状态仍须通过除息基准复算."""
    try:
        previous, current, reference = (Decimal(row[field]) for field in
                                        ("prev_adj_nav", "adj_nav", "reference_move_pct"))
        return (all(number.is_finite() for number in (previous, current, reference))
                and min(previous, current) > 0
                and abs((current / previous - 1) * 100 - reference) <= Decimal(str(RETURN_TOLERANCE_PP)))
    except (ArithmeticError, KeyError, TypeError):
        return False


def _date(value):
    return pd.Timestamp(value).date().isoformat() if value is not None and str(value).strip() and not pd.isna(value) else ""


def _snapshot(row):
    dates = tuple(_date(row[field]) for field in DATES)
    prices = []
    for field in PRICES:
        value = row[field]
        prices.append(None if value is None or not str(value).strip() or pd.isna(value) else Decimal(str(value)))
    if any(value is not None and not value.is_finite() for value in prices):
        raise ValueError("净值包含非有限数值")
    return dates, tuple(prices)


def exclude_verified(frame, directory):
    """按原值匹配一致结论, 查询失败不会撤销已核实的正常记录."""
    verified = {}
    paths = sorted(Path(directory).glob("*.csv"), key=lambda p: (p.stat().st_mtime_ns, p.name))
    for path in paths:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if not REQUIRED.issubset(reader.fieldnames or []):
                continue
            for row in reader:
                key = (row["ts_code"], row["nav_date"])
                status = row["review_status"]
                if status == "akshare_failed":
                    continue
                # 合同变更重置基准时, 原复权涨幅不代表收益. 仅复用人工核实的完整快照.
                reset = (status == "verified_nav_reset" and row.get("prev_ann_date")
                         and all(row.get(k) for k in (*DATES, *PRICES))
                         and row["prev_unit_nav"] == row["unit_nav"] == row["adj_nav"])
                if not reset and (status != "consistent_with_akshare" or not matches_reference_return(row)):
                    verified.pop(key, None)
                    continue
                try:
                    verified[key] = (_snapshot(row), _date(row.get("prev_ann_date")))
                except (ValueError, InvalidOperation, TypeError):
                    verified.pop(key, None)
    keep = []
    for row in frame.to_dict("records"):
        record = verified.get((row["ts_code"], _date(row["nav_date"])))
        matched = (record is not None and row["reason"] in ("return_gap", "large_return_gap", "large_move")
                   and record[0] == _snapshot(row)
                   and (not record[1] or record[1] == _date(row.get("prev_ann_date"))))
        keep.append(not matched)
    result = frame.loc[keep].copy()
    return result, len(frame) - len(result)
