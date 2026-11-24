"""通过 AKShare 更新天天基金分类: python -m scripts.update_fund_categories."""

import argparse
from importlib.util import find_spec
from io import StringIO
import json
from datetime import date, datetime
from pathlib import Path
import subprocess
import sys

import duckdb
import pandas as pd

from database.connection import DATABASE_PATH, ROOT
from etl.fund_categories import update_categories


def _fetch_list():
    python = Path(sys.executable) if find_spec("akshare") else ROOT.parent / "akshare/.venv/Scripts/python.exe"
    if not python.is_file():
        raise ValueError("请安装 AKShare 或保留相邻 akshare 项目的虚拟环境")
    command = """
import akshare as ak
ak.set_timeout((10, 30))
frame = ak.fund_name_em()[['基金代码', '基金类型']]
print(frame.set_axis(['code', 'category'], axis=1).to_csv(index=False), end='')
"""
    result = subprocess.run([str(python), "-X", "utf8", "-c", command], capture_output=True,
                            encoding="utf-8", timeout=90)
    if result.returncode:
        raise ValueError("无法通过 AKShare 读取天天基金名单")
    return pd.read_csv(StringIO(result.stdout), dtype="string")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE_PATH)
    parser.add_argument("--run-dir", type=Path, help="快照目录, 已存在时不覆盖")
    parser.add_argument("--snapshot-only", action="store_true", help="只保存快照, 不修改数据库")
    parser.add_argument("--codes", nargs="+", help="只查询指定基金, 默认查询全部本地基金")
    parser.add_argument("--from-list", type=Path, help="从已有天天基金名单导入, CSV 列为 code,category")
    parser.add_argument("--snapshot-date", type=date.fromisoformat, help="名单采集日期, YYYY-MM-DD")
    args = parser.parse_args()
    folder = args.run_dir or ROOT / "data/fund_categories" / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    try:
        fund_list = pd.read_csv(args.from_list, dtype="string") if args.from_list else _fetch_list()
        summary = update_categories(fund_list, folder, args.database, codes=args.codes,
                                    snapshot_date=args.snapshot_date, snapshot_only=args.snapshot_only)
    except (ValueError, OSError, duckdb.Error, subprocess.TimeoutExpired) as exc:
        print(f"分类更新失败: {exc}")
        return 1
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
