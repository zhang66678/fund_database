from datetime import date
import os

from database.connection import connect
from database.schema import initialize
from etl.nav_quality import audit_nav


def test_audit_excludes_only_changes_explained_by_verified_events(tmp_path):
    database = tmp_path / "audit.duckdb"
    previous, current = date(2026, 6, 1), date(2026, 6, 2)
    rows = {
        "000001.OF": (0.7, 1, 1),        # 已实施分红与净值一致.
        "000002.OF": (0.7, 1, 1.1),      # 分红无法解释复权变化.
        "000003.OF": (0.7, 1, 1),        # 分红仍处于预案.
        "000004.OF": (0.98, 1.28, 1.4),  # 除息后仍有大幅涨幅.
        "000005.OF": (0.7, 1, None),     # 复权净值缺失.
        "000006.OF": (0.5, 1, 1),        # 复权收益与已核实折算一致.
        "000007.OF": (0.5, 1, 1.1),      # 复权收益与折算不一致.
        "000008.OF": (0.7, 1, 1),        # 分红记录金额冲突.
        "000009.OF": (0.8, 1.1, 1.1),    # 仅符合现金加回口径.
    }
    with connect(database) as db:
        initialize(db)
        for code, values in rows.items():
            db.execute("INSERT INTO fund_basic (ts_code) VALUES (?)", [code])
            db.executemany("""INSERT INTO fund_nav (ts_code, ann_date, nav_date, unit_nav, accum_nav, adj_nav)
                              VALUES (?, ?, ?, ?, ?, ?)""",
                           [(code, previous, previous, 1, 1, 1), (code, current, current, *values)])
            if code not in {"000006.OF", "000007.OF"}:
                db.execute("""INSERT INTO fund_dividend (ts_code, ann_date, ex_date, net_ex_date, div_cash, div_proc)
                              VALUES (?, ?, ?, ?, 0.3, ?)""",
                           [code, previous, previous, current, "预案" if code == "000003.OF" else "实施"])
        db.executemany("""INSERT INTO fund_dividend (ts_code, ann_date, ex_date, net_ex_date, div_cash, div_proc)
                          VALUES (?, ?, ?, ?, ?, '实施')""",
                       [("000001.OF", current, previous, current, 0.3), ("000008.OF", current, previous, current, 0.25)])

    local, _ = audit_nav(database, start=current, end=current)
    assert set(local.ts_code) == set(rows) - {"000001.OF"}
    assert local.set_index("ts_code").at["000005.OF", "reason"] == "invalid_adj_nav"

    splits = tmp_path / "splits.csv"
    splits.write_text("ts_code,event_date,split_ratio\n000006,2026-06-02,2\n000007.OF,2026-06-02,2\n", encoding="utf-8")
    reviewed, _ = audit_nav(database, start=current, end=current, split_events=splits)
    assert set(reviewed.ts_code) == set(local.ts_code) - {"000006.OF"}


def test_confirmed_reset_requires_both_original_announcement_versions(tmp_path):
    database = tmp_path / "reset.duckdb"
    with connect(database) as db:
        initialize(db)
        db.execute("INSERT INTO fund_basic(ts_code) VALUES ('000104.OF')")
        db.execute("""INSERT INTO fund_nav(ts_code,ann_date,nav_date,unit_nav,accum_nav,adj_nav) VALUES
                   ('000104.OF','2026-03-21','2026-03-20',1.1933,1.4593,1.5270728),
                   ('000104.OF','2026-03-24','2026-03-23',1.1933,1.1933,1.1933)""")
    original, _ = audit_nav(database)
    assert len(original) == 1
    folder = tmp_path / "nav_audit/reviews"
    folder.mkdir(parents=True)
    original.assign(review_status="verified_nav_reset").to_csv(folder / "reset.csv", index=False)
    assert audit_nav(database)[0].empty
    with connect(database) as db:
        db.execute("UPDATE fund_nav SET ann_date='2026-03-22' WHERE nav_date='2026-03-20'")
    assert len(audit_nav(database)[0]) == 1


def test_verified_rows_are_excluded_until_values_or_versions_change(tmp_path):
    database = tmp_path / "audit.duckdb"
    code = "000001.OF"
    previous, current = date(2026, 6, 1), date(2026, 6, 2)
    with connect(database) as db:
        initialize(db)
        db.execute("INSERT INTO fund_basic(ts_code) VALUES (?)", [code])
        db.executemany("""INSERT INTO fund_nav(ts_code,ann_date,nav_date,unit_nav,accum_nav,adj_nav)
                          VALUES (?, ?, ?, ?, ?, ?)""",
                       [(code,previous,previous,1,1,1),(code,current,current,0.7,1,1)])
    original, _ = audit_nav(database)
    assert len(original) == 1
    folder = tmp_path / "nav_audit/reviews"
    folder.mkdir(parents=True)
    report = original.assign(review_status="consistent_with_akshare", reference_move_pct=0)
    legacy = report.assign(reference_move_pct=1, reinvestment_move_pct=0)
    legacy.to_csv(folder / "first.csv", index=False)
    assert len(audit_nav(database)[0]) == 1

    report.to_csv(folder / "first.csv", index=False)
    excluded, _ = audit_nav(database)
    assert excluded.empty and excluded.attrs["verified_excluded"] == 1

    failed = report.assign(review_status="akshare_failed")
    failed.to_csv(folder / "retry.csv", index=False)
    assert audit_nav(database)[0].empty
    with connect(database) as db:
        db.execute("UPDATE fund_nav SET adj_nav=1.1 WHERE ts_code=? AND nav_date=?", [code,current])
    assert len(audit_nav(database)[0]) == 1
    with connect(database) as db:
        db.execute("UPDATE fund_nav SET adj_nav=1 WHERE ts_code=? AND nav_date=?", [code,current])
        db.execute("UPDATE fund_nav SET ann_date='2026-06-03' WHERE ts_code=? AND nav_date=?", [code,previous])
    assert len(audit_nav(database)[0]) == 1
    with connect(database) as db:
        db.execute("UPDATE fund_nav SET ann_date=? WHERE ts_code=? AND nav_date=?", [previous,code,previous])
    assert audit_nav(database)[0].empty

    report.assign(review_status="dividend_data_conflict").to_csv(folder / "conflict.csv", index=False)
    # 明确设置先后次序, 避免文件系统时间戳精度影响最新结论的判定.
    for index, name in enumerate(("first.csv", "retry.csv", "conflict.csv")):
        os.utime(folder / name, ns=((index + 1) * 1_000_000_000, (index + 1) * 1_000_000_000))
    assert len(audit_nav(database)[0]) == 1
