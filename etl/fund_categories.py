"""将天天基金类型按场外份额代码匹配, 保存独立分类快照."""

import json
from datetime import date
from pathlib import Path

import pandas as pd

from database.connection import DATABASE_PATH, connect
from database.repository import PEER_CATEGORY_SOURCE
from database.schema import initialize
from database.writer import existing_fund_codes, write_batch
from etl.add_funds import _normalize_code


def update_categories(fund_list: pd.DataFrame, folder: Path, database_path: Path = DATABASE_PATH, *,
                      codes: list[str] | None = None,
                      snapshot_date: date | None = None, snapshot_only: bool = False) -> dict:
    """整批校验名单后写入同一快照, 未匹配份额记录为空分类."""
    if folder.exists():
        raise FileExistsError("分类快照目录已存在, 请指定新目录")
    targets = None if codes is None else sorted({_normalize_code(code) for code in codes})
    if not snapshot_only or targets is None:
        if not database_path.is_file():
            raise FileNotFoundError("数据库不存在, 请先运行 scripts.init_database")
        with connect(database_path, read_only=True) as db:
            known = {code for code in existing_fund_codes(db) if code.endswith(".OF")}
        if targets is not None and set(targets) - known:
            raise ValueError("分类更新包含未入库基金, 请先添加或使用 --snapshot-only")
        targets = sorted(known) if targets is None else targets
    if not targets:
        raise ValueError("没有需要查询分类的基金")
    observed = snapshot_date or date.today()
    if observed > date.today():
        raise ValueError("快照日期不能晚于今天")
    if not {"code", "category"}.issubset(fund_list.columns):
        raise ValueError("天天基金名单必须包含 code 和 category 列")
    labels = fund_list[["code", "category"]].astype("string").apply(lambda column: column.str.strip())
    if not labels.code.str.fullmatch(r"[0-9]{6}", na=False).all():
        raise ValueError("天天基金名单包含无效基金代码")
    labels = labels.loc[labels.category.notna() & ~labels.category.isin(["", "-", "--"])].drop_duplicates()
    if labels.empty or labels.code.duplicated().any():
        raise ValueError("天天基金名单没有有效分类或同一基金分类冲突")
    frame = pd.DataFrame({"ts_code": targets, "source": PEER_CATEGORY_SOURCE, "snapshot_date": observed})
    frame["category"] = frame.ts_code.str.slice(0, 6).map(labels.set_index("code").category)
    frame[["class_level1", "class_level2", "class_level3"]] = None
    summary = {"source": PEER_CATEGORY_SOURCE, "snapshot_date": observed.isoformat(),
               "requested_funds": len(targets), "classified_funds": int(frame.category.notna().sum()),
               "missing_funds": int(frame.category.isna().sum()),
               "category_count": int(frame.category.nunique()), "snapshot_only": snapshot_only}
    folder.mkdir(parents=True, exist_ok=False)
    frame.to_csv(folder / "fund_categories.csv", index=False, encoding="utf-8-sig")
    if not snapshot_only:
        with connect(database_path) as db:
            initialize(db)
            summary["counts"] = write_batch(db, {"fund_category": frame})["fund_category"]
    (folder / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary
