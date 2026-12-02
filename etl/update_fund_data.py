"""单只基金取数与写入分开, 网络任务可并发, 数据库仍由主线程提交."""

import logging
from datetime import date, timedelta
from itertools import batched
from pathlib import Path

import pandas as pd
from duckdb import InterruptException

from api.akshare_money import HISTORICAL_MONEY_YIELD, fetch_money_yield
from api.akshare_nav import fetch_split_ratios
from api.fund_fields import ASSET_FIELDS, BASIC, DIV_FIELDS, MANAGER_FIELDS, NAV_FIELDS, UNIT_NAV_FIELDS
from api.tushare_client import FetchError
from database.repository import uses_money_yield
from database.schema import TABLES
from database.writer import write_batch
from etl.extract import fetch_series, paged
from etl.import_snapshot import normalize
from etl.update_scope import fetch_updates


MANAGER_BATCH_SIZE = 100
# 长城基金 000255 官网分红明细确认这五次 C 类未分红. 依次为公告日、除息日、发放日.
# https://www.ccfund.com.cn/main/jjcp/cache/000255.shtml
VERIFIED_NO_DIVIDEND = {
    "000255.OF": {
        ("20190117", "20190121", "20190122"),
        ("20190710", "20190715", "20190716"),
        ("20200108", "20200110", "20200113"),
        ("20220715", "20220718", "20220719"),
        ("20251017", "20251020", "20251021"),
    },
}


def fetch_manager_batches(source, codes, workers):
    """批量取完整任职记录, 旧公告也可能补写离任日."""
    if len(codes) < 2:
        return {}

    def fetch_batch(batch):
        try:
            frame = paged(source, "fund_manager", MANAGER_FIELDS, ts_code=",".join(batch))
            if not frame.ts_code.isin(batch).all():
                raise FetchError("fund_manager: unexpected fund code in batch")
            groups = dict(tuple(frame.groupby("ts_code", sort=False)))
            return {code: groups.get(code, frame.iloc[:0]) for code in batch}
        except FetchError as exc:
            logging.warning("基金经理批量查询失败, 改为逐只查询: %s", exc)
            return {}

    return {code: raw for batch in fetch_updates(fetch_batch, batched(codes, MANAGER_BATCH_SIZE), workers)
            for code, raw in batch.items()}


def fetch_dividend_windows(source, starts, end, workers):
    """按公告日共享查询, 每只基金只审核自己的区间."""
    if not starts:
        return {}
    first = min(starts.values())
    days = (end - first).days + 1
    if days >= len(starts):
        return {}  # 日期请求更多时, 逐只取数更快.

    def fetch_day(day):
        stamp = day.strftime("%Y%m%d")
        frame = paged(source, "fund_div", DIV_FIELDS, ann_date=stamp)
        if not frame.ann_date.eq(stamp).all():
            raise FetchError("fund_div: unexpected announcement date")
        return frame.loc[frame.ts_code.isin(starts)]

    try:
        dates = (first + timedelta(days=offset) for offset in range(days))
        raw = pd.concat(fetch_updates(fetch_day, dates, workers), ignore_index=True)
    except FetchError as exc:
        logging.warning("分红公告日查询失败, 改为逐只查询: %s", exc)
        return {}
    groups = dict(tuple(raw.groupby("ts_code", sort=False)))
    empty = raw.iloc[:0]
    windows = {}
    for code, start in starts.items():
        frame = groups.get(code, empty)
        windows[code] = start, end, frame.loc[frame.ann_date.ge(start.strftime("%Y%m%d"))].copy()
    return windows


def _normalize_series(table: str, raw: pd.DataFrame, code: str,
                      rejected_dir: Path) -> tuple[pd.DataFrame, int, dict]:
    """隔离缺少公告日期的原始行, 其余记录仍需通过严格校验."""
    missing = raw.ann_date.astype("string").str.strip().fillna("").eq("")
    quality = {}
    if missing.any():
        rejected_dir.mkdir(parents=True, exist_ok=True)
        path = rejected_dir / f"{table}_{code}.csv"
        raw.loc[missing].to_csv(path, index=False, encoding="utf-8-sig")
        quality = {"rejected_rows": int(missing.sum()), "reason": "missing ann_date",
                   "rejected_file": str(path)}
        logging.warning("%s %s: %s", table, code, quality)
    frame, duplicates = normalize(table, raw.loc[~missing])
    return frame, duplicates, quality


def _series_start(found, last, end, refresh_days, full_history):
    if pd.isna(found):
        raise ValueError("fund inception date is missing")
    return max(found, min(last, end) - timedelta(days=refresh_days - 1)) if last and not full_history else found


def _fetch_details(source, code, found, last_asset, end, refresh_days,
                   full_history, datasets, rejected_dir, dividends, manager):
    results, frames = {}, {}
    for dataset, table in (("dividend", "fund_dividend"), ("manager", "fund_manager"), ("asset", "fund_asset")):
        if dataset not in datasets:
            continue
        window = {}
        try:
            if table == "fund_dividend":
                if dividends is None:
                    stop = min(end, date.today())
                    window = {"end": str(stop)}
                    raw = paged(source, "fund_div", DIV_FIELDS, ts_code=code)
                    ann_dates = pd.to_datetime(raw.ann_date.astype("string").str.strip(), format="%Y%m%d", errors="coerce")
                    raw = raw.loc[~ann_dates.gt(pd.Timestamp(stop))]
                else:
                    start, stop, raw = dividends
                    window = {"start": str(start), "end": str(stop)}
                raw.attrs["audit_dir"] = str(rejected_dir)
                frames["_dividend_raw"] = raw
            elif table == "fund_manager":
                raw = manager if manager is not None else paged(source, "fund_manager", MANAGER_FIELDS, ts_code=code)
            else:
                start = _series_start(found, last_asset, end, refresh_days, full_history)
                if start > end:
                    results[table] = {"status": "skipped", "reason": "Fund starts after end date"}
                    continue
                raw = fetch_series(source, "fund_nav", ASSET_FIELDS, code, start, end)
            if not raw.ts_code.eq(code).all():
                raise ValueError(f"{table}: unexpected fund code")
            if table == "fund_dividend" and code in VERIFIED_NO_DIVIDEND and not raw.empty:
                keys = raw[["ann_date", "ex_date", "pay_date"]].itertuples(index=False, name=None)
                verified = (pd.Series([key in VERIFIED_NO_DIVIDEND[code] for key in keys], index=raw.index)
                            & raw.record_date.eq(raw.ex_date)
                            & raw.div_proc.isin(("实施", "implemented"))
                            & raw.div_cash.astype("string").str.fullmatch(r"0(?:\.0+)?", na=False))
                if verified.any():
                    window["verified_no_dividend_rows"] = int(verified.sum())
                    raw = raw.loc[~verified.fillna(False)]
                    frames["_dividend_raw"] = raw
            quality = {}
            if table == "fund_asset":
                frame, duplicates, quality = _normalize_series(table, raw, code, rejected_dir)
            else:
                frame, duplicates = normalize(table, raw)
            ignored = 0
            if table == "fund_asset":
                useful = frame[["net_asset", "total_netasset"]].notna().any(axis=1)
                ignored = int((~useful).sum())
                frame = frame.loc[useful]
                if (frame[["net_asset", "total_netasset"]] < 0).any().any():
                    raise ValueError("fund_asset: negative asset value")
            frames[table] = frame
            results[table] = {**window, "status": "partial" if quality else "empty" if frame.empty else "ok",
                              "source_duplicates": duplicates, "ignored_empty_rows": ignored}
            if quality:
                results[table]["quality"] = quality
            if table == "fund_asset":
                results[table].update(start=str(start), end=str(end))
        except Exception as exc:
            results[table] = {**window, "status": "failed", "error": str(exc)}
    return results, frames


def fetch_fund_update(source, target, last_asset, *, end, refresh_days,
                      full_history, datasets, rejected_dir, dividends=None, manager=None,
                      local_nav_anchor=None, nav_end=None):
    """只请求和清洗数据, 不接触数据库连接. 单项失败仍尝试其他资料."""
    code, name, market, found, last, is_money = target
    record = {"code": code, "name": name, "status": "ok"}
    frames = {}
    try:
        if "basic" in datasets:
            basic = source.query("fund_basic", BASIC, ts_code=code, market=market or "O")
            if len(basic) != 1 or not basic.ts_code.eq(code).all():
                raise ValueError("Expected exactly one matching fund basic record")
            frames["fund_basic"], _ = normalize("fund_basic", basic)
            found = frames["fund_basic"].found_date.iloc[0]
            new_money = uses_money_yield(code, frames["fund_basic"].fund_type.iloc[0])
            if new_money != is_money:
                is_money, last = new_money, None
            meta = frames["fund_basic"].iloc[0]
            nav_end = min((d for d in (meta.due_date, meta.delist_date) if pd.notna(d)), default=None)
        stop = min(end, nav_end) if nav_end else end
        if is_money and ("nav" in datasets or "money" in datasets):
            start = _series_start(found, last, stop, refresh_days, full_history)
            history = HISTORICAL_MONEY_YIELD.get(code)
            history_complete = history is not None and last is not None and last >= history[0]
            if start <= stop and (full_history or not history_complete):
                frame, failures = fetch_money_yield(code, start, stop)
                if not frame.empty:
                    frames["fund_money_yield"] = frame
                status = "partial" if failures or (frame.empty and last is None) else "ok"
                record.update(status=status, money_yield={"source": "akshare_eastmoney", "start": str(start),
                              "rows": len(frame), "errors": failures})
                if status == "partial":
                    logging.warning("货币基金收益未完整获取 %s: %s", code, failures or "没有可用收益")
            else:
                record["status"] = "skipped"
        elif "nav" in datasets:
            start = _series_start(found, last, stop, refresh_days, full_history)
            if local_nav_anchor is not None:
                start = max(start, local_nav_anchor + timedelta(days=1))
            if start <= stop:
                logging.info("Updating %s %s: %s to %s", code, name, start, stop)
                fields = UNIT_NAV_FIELDS if local_nav_anchor else NAV_FIELDS
                nav = fetch_series(source, "fund_nav", fields, code, start, stop)
                if local_nav_anchor:
                    ratios = fetch_split_ratios(code)
                    record["local_adj_nav"] = True
                    frames["_split_ratios"] = ratios
                    datasets = datasets | {"dividend"}
                    nav = nav.reindex(columns=list(TABLES["fund_nav"]["columns"]))
                frames["fund_nav"], _, quality = _normalize_series("fund_nav", nav, code, rejected_dir)
                record["status"] = "partial" if quality else "empty_nav" if nav.empty else "ok"
                if quality:
                    record["quality"] = {"fund_nav": quality}
                record["start"] = str(start)
                if nav.empty:
                    logging.warning("No NAV returned for %s %s; existing data preserved", code, name)
            else:
                record["status"] = "skipped"
    except Exception as exc:
        # 基础资料与净值共同提交, 任一失败时都不提交这两项.
        frames = {}
        record.update(status="failed", error=str(exc))
    details, detail_frames = _fetch_details(source, code, found, last_asset, end, refresh_days,
                                          full_history, datasets, rejected_dir, dividends, manager)
    if details:
        record["details"] = details
    return record, frames, detail_frames


def save_fund_update(connection, prepared):
    """仅由主线程调用, 基础/净值共同提交, 其余表逐项提交并隔离失败."""
    record, frames, detail_frames = prepared
    calculated_with_dividends = record.get("local_adj_nav") and "fund_nav" in frames and "fund_dividend" in detail_frames
    if calculated_with_dividends:
        frames["fund_dividend"] = detail_frames.pop("fund_dividend")
    if frames:
        try:
            record["counts"] = write_batch(connection, frames)
            if calculated_with_dividends:
                record["details"]["fund_dividend"]["counts"] = record["counts"]["fund_dividend"]
            logging.info("Updated %s %s: %s", record["code"], record["name"], record["counts"])
        except InterruptException as exc:
            logging.warning("写库中断 %s: %s", record["code"], exc)
            raise KeyboardInterrupt from exc
        except Exception as exc:
            record.update(status="failed", error=str(exc))
    if record["status"] == "failed":
        logging.error("Fund failed: %s %s: %s", record["code"], record["name"], record["error"])
    for table, result in record.get("details", {}).items():
        if table in detail_frames:
            try:
                result["counts"] = write_batch(connection, {table: detail_frames[table]})[table]
                record.setdefault("counts", {})[table] = result["counts"]
            except InterruptException as exc:
                logging.warning("写库中断 %s %s: %s", table, record["code"], exc)
                raise KeyboardInterrupt from exc
            except Exception as exc:
                result.update(status="failed", error=str(exc))
        if result["status"] in ("failed", "partial") and record["status"] != "failed":
            record["status"] = "partial"
        logging.info("%s %s: %s", table, record["code"], result)
    return record
