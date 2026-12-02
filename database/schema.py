"""基金数据库表结构, 仅使用常规关系型字段和主键."""


TABLES = {
    "index_daily": {
        "columns": {"ts_code": "VARCHAR", "trade_date": "DATE", "close": "DECIMAL(24,10)"},
        "key": ("ts_code", "trade_date"),
    },
    "fund_category": {
        "columns": {"ts_code": "VARCHAR", "source": "VARCHAR", "snapshot_date": "DATE",
                    "category": "VARCHAR", "class_level1": "VARCHAR",
                    "class_level2": "VARCHAR", "class_level3": "VARCHAR"},
        "key": ("ts_code", "source", "snapshot_date"),
    },
    "fund_basic": {
        "columns": {
            **dict.fromkeys("ts_code name management custodian fund_type".split(), "VARCHAR"),
            **dict.fromkeys("found_date due_date list_date issue_date delist_date".split(), "DATE"),
            **dict.fromkeys("issue_amount m_fee c_fee duration_year p_value min_amount exp_return".split(), "DECIMAL(24,10)"),
            **dict.fromkeys("benchmark status invest_type type trustee".split(), "VARCHAR"),
            "purc_startdate": "DATE", "redm_startdate": "DATE", "market": "VARCHAR",
        },
        "key": ("ts_code",),
    },
    "fund_nav": {
        "columns": {"ts_code": "VARCHAR", "ann_date": "DATE", "nav_date": "DATE",
                    **dict.fromkeys("unit_nav accum_nav adj_nav accum_div".split(), "DECIMAL(24,10)")},
        "key": ("ts_code", "nav_date", "ann_date"),
    },
    "fund_money_yield": {
        "columns": {"ts_code": "VARCHAR", "yield_date": "DATE", "income_per_10000": "DECIMAL(24,10)",
                    "annualized_7d": "DECIMAL(24,10)"},
        "key": ("ts_code", "yield_date"),
    },
    "fund_nav_local_adjustment": {
        "columns": {"ts_code": "VARCHAR", "anchor_date": "DATE"},
        "key": ("ts_code",),
    },
    "fund_dividend": {
        "columns": {"ts_code": "VARCHAR", "ann_date": "DATE", "div_proc": "VARCHAR",
                    "record_date": "DATE", "ex_date": "DATE", "pay_date": "DATE",
                    "div_cash": "DECIMAL(24,10)", "net_ex_date": "DATE", "account_date": "DATE"},
        "key": ("ts_code", "ann_date", "ex_date", "div_proc"),
    },
    "fund_dividend_sync": {
        "columns": {"ts_code": "VARCHAR", "checked_through": "DATE"},
        "key": ("ts_code",),
    },
    "fund_split": {
        "columns": {"ts_code": "VARCHAR", "event_date": "DATE", "split_ratio": "DECIMAL(24,10)"},
        "key": ("ts_code", "event_date"),
    },
    "trade_calendar": {
        "columns": {"exchange": "VARCHAR", "cal_date": "DATE", "is_open": "INTEGER"},
        "key": ("exchange", "cal_date"),
    },
    "fund_manager": {
        "columns": {"ts_code": "VARCHAR", "ann_date": "DATE", "name": "VARCHAR",
                    "begin_date": "DATE", "end_date": "DATE", "edu": "VARCHAR", "resume": "VARCHAR"},
        # 姓名不是永久人员 ID, 保留不同公告及重复任职的记录.
        "key": ("ts_code", "name", "begin_date", "ann_date"),
    },
    "fund_asset": {
        "columns": {"ts_code": "VARCHAR", "ann_date": "DATE", "nav_date": "DATE",
                    "net_asset": "DECIMAL(24,10)", "total_netasset": "DECIMAL(24,10)"},
        "key": ("ts_code", "nav_date", "ann_date"),
    },
}


def initialize(connection) -> None:
    """创建缺失的表, 不删除或自动重建已有数据. 标识符仅来自本模块常量."""
    for table, spec in TABLES.items():
        columns = ", ".join(f'"{name}" {kind}' for name, kind in spec["columns"].items())
        key = ", ".join(f'"{name}"' for name in spec["key"])
        check = {"trade_calendar": ", CHECK (is_open IN (0, 1))",
                 "fund_nav_local_adjustment": ", CHECK (anchor_date IS NOT NULL)",
                 "fund_split": ", CHECK (split_ratio IS NOT NULL AND split_ratio > 0)"}.get(table, "")
        connection.execute(f'CREATE TABLE IF NOT EXISTS "{table}" ({columns}, PRIMARY KEY ({key}){check})')
