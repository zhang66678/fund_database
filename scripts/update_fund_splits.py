"""采集 AKShare 份额折算, 或导入已核实的折算清单."""

import argparse
from decimal import InvalidOperation
from pathlib import Path

import duckdb
import pandas as pd

from api.akshare_nav import split_records
from database.connection import DATABASE_PATH, connect
from database.schema import TABLES, initialize
from database.writer import existing_fund_codes, write_batch
from etl.add_funds import _normalize_code
from etl.import_snapshot import normalize
from etl.update_scope import read_update_codes


TABLE = "fund_split"
COLUMNS = list(TABLES[TABLE]["columns"])


def save_splits(database, frame):
    """校验折算日期、比例及基金代码, 整批幂等入库."""
    frame = frame.loc[:, COLUMNS].copy()
    frame["ts_code"] = frame.ts_code.map(_normalize_code)
    if not frame.event_date.str.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", na=False).all():
        raise ValueError("折算日期必须为 YYYY-MM-DD")
    if not frame.split_ratio.str.fullmatch(r"[0-9]{1,14}(?:\.[0-9]{1,10})?", na=False).all():
        raise ValueError("折算比例格式或精度无效")
    frame["event_date"] = frame.event_date.str.replace("-", "", regex=False)
    frame, _ = normalize(TABLE, frame)
    if any(ratio <= 0 for ratio in frame.split_ratio):
        raise ValueError("折算比例必须大于 0")
    with connect(database) as db:
        if missing := set(frame.ts_code) - existing_fund_codes(db):
            raise ValueError(f"基金尚未入库: {', '.join(sorted(missing))}")
        initialize(db)
        return write_batch(db, {TABLE: frame})[TABLE]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE_PATH)
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--codes", nargs="+", help="采集指定的已入库基金")
    scope.add_argument("--file", type=Path, help="采集批次 CSV 中的基金 (ts_code 列)")
    scope.add_argument("--from-csv", type=Path, help="导入已核实清单 (ts_code,event_date,split_ratio)")
    args = parser.parse_args()
    failed = []
    try:
        if args.from_csv is not None:
            frame = pd.read_csv(args.from_csv, dtype=str, encoding="utf-8-sig", keep_default_na=False)
        else:
            import akshare

            akshare.set_timeout((10, 30))
            codes = sorted({_normalize_code(code) for code in read_update_codes(args.codes, args.file)})
            with connect(args.database, read_only=True) as db:
                if missing := set(codes) - existing_fund_codes(db):
                    raise ValueError(f"基金尚未入库: {', '.join(sorted(missing))}")
            rows = []
            for code in codes:
                try:
                    raw = akshare.fund_open_fund_info_em(symbol=code.removesuffix(".OF"), indicator="拆分详情")
                    rows.extend((code, day, ratio) for day, ratio in split_records(raw))
                except Exception as exc:
                    print(f"{code} 折算采集失败: {type(exc).__name__}: {exc}")
                    failed.append(code)
            frame = pd.DataFrame(rows, columns=COLUMNS, dtype=str)
        result = save_splits(args.database, frame)
        print(f"折算记录新增 {result['inserted']} 条, 更新 {result['updated']} 条, 未变化 {result['unchanged']} 条")
    except (ValueError, KeyError, OSError, ImportError, InvalidOperation, duckdb.Error) as exc:
        print(f"折算更新失败: {exc}")
        return 1
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
