"""读取数据库基金清单逐只更新"""

import logging
from collections.abc import Sequence
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import date, datetime, timedelta
from functools import partial
from pathlib import Path

import pandas as pd
from duckdb import InterruptException

from database.connection import DATABASE_PATH, connect
from database.repository import PEER_CATEGORY_SOURCE
from database.schema import initialize
from database.writer import calendar_last_date, update_targets, write_batch
from etl.import_snapshot import normalize
from etl.nav_update_audit import audit_update, review_reference
from etl.dividend_update_audit import audit_dividends, review_dividends
from etl.update_fund_data import fetch_dividend_windows, fetch_fund_update, fetch_manager_batches, save_fund_update
from etl.update_scope import NAV_STATES, REFRESH_DAYS, fetch_updates


DATASETS = ("basic", "nav", "money", "dividend", "manager", "asset", "calendar")
MAX_AKSHARE_WORKERS = 4
DIVIDEND_CHECKPOINT_BATCH = 100


def _advance_audit(prepared, advance):
    try:
        return advance()
    except StopIteration:
        return None
    except InterruptException as exc:
        logging.warning("审核中断 %s: %s", prepared[0]["code"], exc)
        raise KeyboardInterrupt from exc
    except Exception as exc:
        logging.warning("净值审核未完成 %s: %s", prepared[0]["code"], str(exc)[:250])
        prepared[1].pop("fund_nav", None)
        prepared[1].pop("_split_ratios", None)
        prepared[0].update(status="partial", nav_audit={"error": str(exc)[:250]})
        return None


def _save_results(connection, results, *, end, source, calendar_context, akshare_workers, total, dividend_end):
    """后台取 AKShare 证据, 本地审核和写库仍在主线程."""
    saved, pending = {}, {}
    checked = []

    def save_dividend_checkpoints():
        if checked:
            connection.execute("""
                INSERT INTO fund_dividend_sync
                SELECT unnest(?), ?
                ON CONFLICT (ts_code) DO UPDATE SET checked_through =
                    greatest(fund_dividend_sync.checked_through, excluded.checked_through)
            """, [checked, dividend_end])
            checked.clear()

    def save(index, prepared):
        record = save_fund_update(connection, prepared)
        saved[index] = record
        if dividend_end is not None:
            dividend = record.get("details", {}).get("fund_dividend", {})
            if dividend.get("status") in ("ok", "empty") and "counts" in dividend and not record.get("nav_audit", {}).get("error"):
                checked.append(record["code"])
                if len(checked) >= DIVIDEND_CHECKPOINT_BATCH:
                    save_dividend_checkpoints()
        logging.info("更新进度 %s/%s code=%s status=%s", len(saved), total, record["code"], record["status"])

    def save_ready(*, block=False):
        done = wait(pending, return_when=FIRST_COMPLETED).done if block else [task for task in pending if task.done()]
        for task in done:
            index, prepared, audit = pending.pop(task)
            request = _advance_audit(prepared, lambda: audit.send(task.result()))
            schedule(index, prepared, audit, request)

    def audit_all(prepared):
        yield from audit_dividends(connection, prepared)
        yield from audit_update(connection, prepared, end=end, source=source, calendar_context=calendar_context)

    def schedule(index, prepared, audit, request):
        while request is not None and not akshare_workers:
            kind = "dividend_audit" if request[1] is None else "nav_audit"
            prepared[0][kind]["akshare_deferred"] = True
            request = _advance_audit(prepared, lambda: audit.send((None, "已暂缓 AKShare 复核")))
        if request is None:
            save(index, prepared)
        else:
            review = review_dividends if request[1] is None else review_reference
            pending[pool.submit(review, *request)] = (index, prepared, audit)

    with ThreadPoolExecutor(max_workers=max(1, akshare_workers), thread_name_prefix="akshare-review") as pool:
        for index, prepared in enumerate(results):
            save_ready()
            audit = audit_all(prepared)
            request = _advance_audit(prepared, lambda: next(audit))
            if request is not None and akshare_workers and len(pending) >= akshare_workers * 2:
                save_ready(block=True)
            schedule(index, prepared, audit, request)
        if pending:
            logging.info("Tushare 取数结束, 等待 %s 只基金完成 AKShare 复核", len(pending))
        while pending:
            save_ready(block=True)
    save_dividend_checkpoints()
    return [saved[index] for index in range(len(saved))]


def update_funds(source, database_path: Path = DATABASE_PATH, *,
                 end: date | None = None, refresh_days: int = REFRESH_DAYS,
                 full_history: bool = False, datasets: Sequence[str] | None = None,
                 codes: Sequence[str] | None = None, workers: int = 1,
                 nav_state: str = "all", akshare_workers: int = 1, disclosure_overrides=None) -> dict:
    """默认从每只基金最后净值日前回看 7 天, 补上停更期间的数据.

    净值和资产按各自最新日期补更, 分红按已检查日期补更, 经理批量取完整任职记录.
    基础资料与净值共同提交, 分红, 经理和资产各自提交并记录失败.
    净值和资产缺少公告日期时隔离原始行, 合格记录继续入库, 本轮标记 partial.
    datasets 不传时更新全部, 指定时只请求和写入选中的数据.
    codes 不传时更新全库, 指定时仅处理库内匹配的基金, 未入库代码报错.
    full_history 对选中的净值, 分红, 资产和日历复查全部历史.
    workers 控制并发取数数量, 有界预取, 数据库仍在主线程串行写入.
    akshare_workers 单独控制复核并发, 为 0 时暂缓异常日期起的写入.
    nav_state 可选 all/existing/missing, 按任务开始时是否有净值筛选基金.
    本机 DuckDB 更新期间需停止网站, 不在网络请求期间开启数据库事务.
    """
    today = date.today()
    end = end or today
    if not 1 <= workers <= 16:
        raise ValueError("workers must be between 1 and 16")
    if not 0 <= akshare_workers <= MAX_AKSHARE_WORKERS:
        raise ValueError(f"akshare_workers must be between 0 and {MAX_AKSHARE_WORKERS}")
    if nav_state not in NAV_STATES:
        raise ValueError("nav_state must be all, existing or missing")
    if refresh_days < 1:
        raise ValueError("refresh_days must be positive")
    selected = set(DATASETS if datasets is None else datasets)
    if not selected or selected - set(DATASETS):
        raise ValueError(f"datasets must contain one or more of: {', '.join(DATASETS)}")
    requested_codes = None
    if codes is not None:
        normalized = {code.strip().upper() for code in codes}
        requested_codes = {code + ".OF" if len(code) == 6 and code.isdigit() else code for code in normalized}
        if not requested_codes or "" in requested_codes:
            raise ValueError("指定的基金代码不能为空")
    if not database_path.is_file():
        raise FileNotFoundError("Database missing; run scripts.init_database first")
    summary = {"funds": [], "calendar": {}, "status": "completed",
               "datasets": [item for item in DATASETS if item in selected],
               "workers": workers, "nav_state": nav_state, "akshare_workers": akshare_workers}
    if requested_codes is not None:
        summary["requested_codes"] = sorted(requested_codes)
    rejected_dir = database_path.parent / "rejected_rows" / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    with connect(database_path) as connection:
        # 为旧数据库补建新增的表, 不清空已有数据.
        connection.execute("BEGIN TRANSACTION")
        initialize(connection)
        connection.execute("COMMIT")
        targets = update_targets(connection)
        if requested_codes is not None:
            missing = requested_codes - {target[0] for target in targets}
            if missing:
                raise ValueError(f"以下基金不在数据库中, 请先添加: {', '.join(sorted(missing))}")
            # 只筛选本轮任务, 不改变原有基金清单和各表的数据更新规则.
            targets = [target for target in targets if target[0] in requested_codes]
        if nav_state != "all":
            targets = [target for target in targets if (target[4] is not None) == (nav_state == "existing")]
        if selected - {"calendar"} == {"money"}:
            targets = [target for target in targets if target[5]]
        summary["target_count"] = len(targets)
        logging.info("Update started: funds=%s datasets=%s end=%s refresh_days=%s full_history=%s workers=%s nav_state=%s akshare_workers=%s",
                     len(targets), summary["datasets"], end, refresh_days, full_history, workers, nav_state, akshare_workers)
        if not targets:
            logging.info("No funds in database, nothing to update")
            return summary
        # SSE 日历是共享数据, 每次任务只更新一次, 按年分段防止截断.
        if "calendar" in selected:
            try:
                last = calendar_last_date(connection)
                start = min(last, end) - timedelta(days=refresh_days - 1) if last and not full_history else min(t[3] for t in targets if t[3])
                parts = []
                for year in range(start.year, end.year + 1):
                    left, right = max(start, date(year, 1, 1)), min(end, date(year, 12, 31))
                    part = source.query("trade_cal", "exchange,cal_date,is_open", exchange="SSE",
                                        start_date=left.strftime("%Y%m%d"), end_date=right.strftime("%Y%m%d"))
                    if part.cal_date.duplicated().any() or set(part.cal_date) != set(pd.date_range(left, right).strftime("%Y%m%d")) or not part.exchange.eq("SSE").all():
                        raise ValueError("Incomplete or unexpected SSE calendar")
                    parts.append(part)
                calendar, _ = normalize("trade_calendar", pd.concat(parts, ignore_index=True))
                summary["calendar"] = write_batch(connection, {"trade_calendar": calendar})["trade_calendar"]
                logging.info("trade_calendar: %s", summary["calendar"])
            except InterruptException as exc:
                raise KeyboardInterrupt from exc
            except Exception as exc:
                summary["calendar"] = {"error": str(exc)}
                summary["status"] = "partial"
                logging.error("Calendar update failed: %s", exc)

        if selected == {"calendar"}:
            return summary
        # 一次聚合资产末日, 避免每只基金重复查询大表; 工作线程不持有连接.
        asset_dates = dict(connection.execute(
            "SELECT ts_code, max(nav_date) FROM fund_asset GROUP BY ts_code"
        ).fetchall()) if "asset" in selected else {}
        codes_to_fetch = [target[0] for target in targets]
        dividend_end = min(end, today)
        local_anchors = dict(connection.execute("SELECT ts_code,anchor_date FROM fund_nav_local_adjustment").fetchall()) if "nav" in selected else {}
        nav_ends = dict(connection.execute("""
            SELECT ts_code, least(due_date, delist_date) FROM fund_basic
            WHERE due_date IS NOT NULL OR delist_date IS NOT NULL
        """).fetchall()) if {"nav", "money"} & selected else {}
        dividends = {}
        if ("dividend" in selected or local_anchors) and not full_history:
            checked = dict(connection.execute("SELECT ts_code, checked_through FROM fund_dividend_sync").fetchall())
            starts = {code: min(checked[code], dividend_end) - timedelta(days=refresh_days - 1)
                      for code in codes_to_fetch if code in checked and ("dividend" in selected or code in local_anchors)}
            dividends = fetch_dividend_windows(source, starts, dividend_end, workers)
        managers = fetch_manager_batches(source, codes_to_fetch, workers) if "manager" in selected else {}
        fetch = partial(fetch_fund_update, source, end=end, refresh_days=refresh_days,
                        full_history=full_history, datasets=selected, rejected_dir=rejected_dir)

        def prepare(target):
            code = target[0]
            return fetch(target, asset_dates.get(code), dividends=dividends.get(code), manager=managers.get(code),
                         local_nav_anchor=local_anchors.get(code), nav_end=nav_ends.get(code))

        calendar_context = {}
        if "nav" in selected:
            calendar_context = {
                "rows": dict(connection.execute("SELECT cal_date,is_open FROM trade_calendar WHERE exchange='SSE'").fetchall()),
                "completed_through": today - timedelta(days=1),
                "disclosure_overrides": disclosure_overrides or {},
                "latest_stored_nav": {target[0]: target[4] for target in targets},
                "categories": dict(connection.execute("""
                    SELECT ts_code, category FROM fund_category WHERE source=?
                    QUALIFY row_number() OVER (PARTITION BY ts_code ORDER BY snapshot_date DESC) = 1
                """, [PEER_CATEGORY_SOURCE]).fetchall()),
            }

        summary["funds"] = _save_results(connection, fetch_updates(prepare, targets, workers), end=end,
                                         source=source, calendar_context=calendar_context,
                                         akshare_workers=akshare_workers, total=len(targets),
                                         dividend_end=dividend_end if "dividend" in selected or local_anchors else None)
        if any(record["status"] in ("failed", "partial") for record in summary["funds"]):
            summary["status"] = "partial"
        if "nav" in selected:
            pending = sum(bool(record.get("nav_audit", {}).get("pending_disclosure_dates"))
                          for record in summary["funds"])
            summary["pending_disclosure_funds"] = pending
            if pending:
                logging.info("待披露净值: %s 只基金, 下次更新继续检查", pending)
    logging.info("Update finished: status=%s funds=%s failed=%s", summary["status"], len(summary["funds"]),
                 sum(r["status"] in ("failed", "partial") for r in summary["funds"]))
    return summary
