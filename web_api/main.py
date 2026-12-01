"""本地基金研究页面的只读 HTTP 入口."""

import logging
import os
from datetime import date
from itertools import islice
from math import isfinite
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pandas import DataFrame, isna

from database.connection import DATABASE_PATH, ROOT
from database.duckdb_repository import DuckDBFundRepository
from database.repository import INDEX_NAMES
from services.fund_service import FundService
from web_api.schemas import BenchmarkSeries, DateRange, Fund, FundAnalysis, FundComparison, FundCoverage, SearchResult


logger = logging.getLogger(__name__)
DATA_ERROR = "暂时无法读取本地数据库，请检查数据库状态并确认更新任务已结束。"
SEARCH_LIMIT = 50


def _records(frame: DataFrame) -> list[dict]:
    return frame.replace([float("nan"), float("inf"), -float("inf")], None).to_dict("records")


def _details(service: FundService, code: str) -> dict:
    def clean(record):
        return {key: None if isna(value) or (isinstance(value, float) and not isfinite(value)) else value
                for key, value in record.items()}

    details = service.get_details(code)
    for key in ("basic", "asset"):
        if details[key] is not None:
            details[key] = clean(details[key])
    for key in ("dividends", "managers"):
        details[key] = [clean(record) for record in details[key]]
    return details


def _benchmarks(service: FundService, codes: list[str], performance: list[dict]) -> tuple[list[BenchmarkSeries], dict]:
    if not codes:
        return [], {}
    if not performance:
        return [], {code: "基金收益基期不可用。" for code in codes}
    try:
        result = service.get_index_series(codes, [point["nav_date"] for point in performance])
    except ValueError as exc:
        return [], dict.fromkeys(codes, str(exc))
    except OSError:
        return [], dict.fromkeys(codes, DATA_ERROR)
    return [
        BenchmarkSeries(code=code, name=INDEX_NAMES[code], points=_records(points))
        for code, points in result["series"].items()
    ], result["errors"]


def create_app(database_path: Path | None = None) -> FastAPI:
    app = FastAPI(title="公募基金研究 API", version="0.1.0")
    path = database_path or Path(os.environ.get("DATABASE_PATH") or DATABASE_PATH)
    path = ROOT / path

    def fund_service() -> FundService:
        # 缓存仅在单次查询内复用, 避免 HTTP 请求线程共享可变缓存.
        return FundService(DuckDBFundRepository(path))

    service_dependency = Depends(fund_service)

    @app.exception_handler(OSError)
    async def handle_storage_error(request: Request, exc: OSError) -> JSONResponse:
        logger.warning("Fund data unavailable on %s", request.url.path)
        return JSONResponse({"detail": DATA_ERROR}, status_code=503)

    @app.get("/api/v1/funds", response_model=SearchResult)
    def search_funds(
        keyword: Annotated[str, Query(max_length=64)] = "",
        service: FundService = service_dependency,
    ) -> SearchResult:
        needle = keyword.strip().casefold()
        if not needle:
            return SearchResult(funds=[], truncated=False)
        matches = list(islice(
            (Fund(code=code, name=name) for code, name in service.list_available_funds().items()
             if needle in f"{code} {name}".casefold()),
            SEARCH_LIMIT + 1,
        ))
        return SearchResult(funds=matches[:SEARCH_LIMIT], truncated=len(matches) > SEARCH_LIMIT)

    @app.get("/api/v1/funds/{code}/coverage", response_model=FundCoverage | None, response_model_exclude_defaults=True)
    def get_coverage(code: str, service: FundService = service_dependency) -> FundCoverage | None:
        try:
            if service.uses_money_yield(code):
                money = service.get_money_yields(code, None, date.today())
                if money.empty:
                    return None
                return FundCoverage(start_date=money.yield_date.min().date(),
                                    end_date=money.yield_date.max().date(), money_market=True)
            nav = service.get_nav(code, end_date=date.today(), nav_types=["unit_nav"])
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if nav.empty:
            raise HTTPException(404, "暂无该基金的本地净值数据。")
        return FundCoverage(start_date=nav.nav_date.min().date(), end_date=nav.nav_date.max().date())

    @app.get("/api/v1/funds/{code}/analysis", response_model=FundAnalysis)
    def get_analysis(
        code: str, start_date: date, end_date: date,
        benchmarks: Annotated[list[str] | None, Query()] = None,
        service: FundService = service_dependency,
    ) -> FundAnalysis:
        if end_date > date.today():
            raise HTTPException(422, "结束日期不能晚于今天。")
        benchmark_codes = list(dict.fromkeys(benchmarks or []))
        if set(benchmark_codes) - INDEX_NAMES.keys():
            raise HTTPException(422, "包含不支持的宽基指数。")
        try:
            if service.uses_money_yield(code):
                money = service.get_money_yields(code, start_date, end_date)
                code = code.strip().upper().removesuffix(".OF") + ".OF"
                fund = Fund(code=code, name=service.list_available_funds().get(code, "名称未提供"))
                actual = None if money.empty else DateRange(start_date=money.yield_date.min().date(),
                                                            end_date=money.yield_date.max().date())
                return FundAnalysis(
                    fund=fund, actual_range=actual, nav=[], money_yield=_records(money),
                    performance=[], performance_error=None, metrics=None, metrics_error=None,
                    benchmarks=[], benchmark_errors={}, details=_details(service, code), peer_returns=None, peer_error=None,
                )
            nav = service.get_nav(code, start_date, end_date)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        # 代码已由 get_nav 验证, 此处仅匹配返回的基金名称.
        code = code.strip().upper().removesuffix(".OF") + ".OF"
        funds = service.list_available_funds()
        fund = Fund(code=code, name=funds.get(code, "名称未提供"))
        if nav.empty:
            if code not in funds:
                raise HTTPException(404, "暂无该基金的本地净值数据。")
            return FundAnalysis(
                fund=fund, actual_range=None, nav=[], performance=[], performance_error=None,
                metrics=None, metrics_error=None, benchmarks=[], benchmark_errors={},
                details=_details(service, code), peer_returns=None, peer_error=None,
            )

        performance, performance_error = [], None
        try:
            series = service.get_performance_series(code, start_date, end_date)
            performance = _records(series)
        except ValueError as exc:
            performance_error = str(exc)
        except OSError:
            performance_error = DATA_ERROR

        metrics, metrics_error = None, None
        try:
            metrics = service.get_metrics(code, start_date, end_date)
        except ValueError as exc:
            metrics_error = str(exc)
        except OSError:
            metrics_error = DATA_ERROR

        benchmark_series, benchmark_errors = _benchmarks(service, benchmark_codes, performance)
        peer_returns, peer_error = None, None
        try:
            peer_returns = service.get_peer_returns(code)
        except ValueError as exc:
            peer_error = str(exc)
        except OSError:
            peer_error = DATA_ERROR

        return FundAnalysis(
            fund=fund,
            actual_range=DateRange(start_date=nav.nav_date.min().date(), end_date=nav.nav_date.max().date()),
            nav=_records(nav),
            performance=performance,
            performance_error=performance_error,
            metrics=metrics,
            metrics_error=metrics_error,
            benchmarks=benchmark_series,
            benchmark_errors=benchmark_errors,
            details=_details(service, code),
            peer_returns=peer_returns,
            peer_error=peer_error,
        )

    @app.get("/api/v1/benchmarks", response_model=list[Fund])
    def list_benchmarks() -> list[Fund]:
        return [Fund(code=code, name=name) for code, name in INDEX_NAMES.items()]

    @app.get("/api/v1/comparison", response_model=FundComparison)
    def get_comparison(
        codes: Annotated[list[str], Query(min_length=2)], start_date: date, end_date: date,
        service: FundService = service_dependency,
    ) -> FundComparison:
        if end_date > date.today():
            raise HTTPException(422, "结束日期不能晚于今天。")
        try:
            result = service.get_comparison(codes, start_date, end_date)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        frame = result["cumulative_returns"]
        funds = [Fund(code=code, name=name) for code, name in result["funds"].items()]
        return FundComparison(
            funds=funds,
            actual_range=DateRange(start_date=result["start_date"], end_date=result["end_date"]),
            dates=frame.nav_date.dt.date.tolist(),
            returns={fund.code: [value if isfinite(value) else None for value in frame[fund.code]] for fund in funds},
            metrics=result["metrics"],
            errors=result["errors"],
        )

    dist = ROOT / "frontend" / "dist"
    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        page = dist / "index.html"
        if not page.is_file():
            raise HTTPException(503, "前端尚未构建，请启动 Vite 开发服务或执行 npm run build。")
        return FileResponse(page, headers={"Cache-Control": "no-cache"})

    return app


app = create_app()
