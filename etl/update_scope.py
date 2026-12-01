"""数据库更新的范围, 默认值和并发取数, 空批次不能回退为全库."""

import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd


REFRESH_DAYS = 7
NAV_STATES = ("all", "existing", "missing")


def fetch_updates(prepare, targets, workers: int, *, thread_name_prefix="fund-fetch"):
    """只并发取数, 调用方迭代并写入; 限制在途数据避免全库结果堆积."""
    if workers == 1:
        yield from map(prepare, targets)
    else:
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix=thread_name_prefix) as pool:
            yield from pool.map(prepare, targets, buffersize=workers * 2)


def read_update_codes(codes=None, csv_path: Path | None = None) -> list[str] | None:
    if codes is not None and csv_path is not None:
        raise ValueError("--codes 与 --file 不能同时使用")
    if csv_path is not None:
        batch = pd.read_csv(csv_path, dtype=str, encoding="utf-8-sig", keep_default_na=False)
        if "ts_code" not in batch.columns:
            raise ValueError("批次 CSV 必须包含 ts_code 列")
        codes = batch.ts_code.tolist()
    if codes is None:
        return None
    if not codes or any(not code.strip() for code in codes):
        raise ValueError("更新范围不能为空, 请检查基金代码或批次 CSV")
    return list(codes)


def read_disclosure_overrides(path: Path) -> dict[str, tuple[int, str]]:
    frame = pd.read_csv(path, dtype=str, encoding="utf-8-sig", keep_default_na=False)
    columns = ["ts_code", "days", "day_type"]
    if not set(columns).issubset(frame):
        raise ValueError("披露宽限 CSV 必须包含 ts_code,days,day_type")
    rules = {}
    for raw_code, raw_days, raw_kind in frame[columns].itertuples(index=False, name=None):
        code = raw_code.strip().upper().removesuffix(".OF") + ".OF"
        if not re.fullmatch(r"[0-9]{6}\.OF", code) or code in rules:
            raise ValueError("披露宽限 CSV 含有无效或重复的基金代码")
        day_type = raw_kind.strip().lower()
        if not re.fullmatch(r"[0-9]+", raw_days.strip()) or day_type not in {"calendar", "trading"}:
            raise ValueError("披露宽限天数必须为非负整数, day_type 必须为 calendar 或 trading")
        rules[code] = int(raw_days), day_type
    return rules
