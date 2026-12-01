"""只读基金查询的 JSON 响应模型."""

from datetime import date

from pydantic import BaseModel


class Fund(BaseModel):
    code: str
    name: str


class SearchResult(BaseModel):
    funds: list[Fund]
    truncated: bool


class DateRange(BaseModel):
    start_date: date
    end_date: date


class NavPoint(BaseModel):
    nav_date: date
    unit_nav: float | None
    accum_nav: float | None
    adj_nav: float | None


class ReturnPoint(BaseModel):
    nav_date: date
    cumulative_return: float | None


class PerformancePoint(ReturnPoint):
    drawdown: float | None


class MetricValues(BaseModel):
    annual_return: float | None
    annual_volatility: float | None
    max_drawdown: float | None
    sharpe_ratio: float | None
    annual_downside_risk: float | None
    sortino_ratio: float | None
    calmar_ratio: float | None


class Metrics(DateRange):
    metrics: MetricValues
    nav_count: int
    return_count: int
    expected_nav_count: int
    missing_count: int
    missing_rate: float
    short_period: bool
    excluded_non_trading_rows: int
    periods_per_year: int
    risk_free_rate: float
    target_return: float


class FundBasic(BaseModel):
    found_date: date | None
    fund_type: str | None
    benchmark: str | None


class FundDividend(BaseModel):
    ann_date: date | None
    ex_date: date | None
    record_date: date | None
    pay_date: date | None
    div_cash: float | None
    div_proc: str | None
    split_date: date | None = None
    split_ratio: float | None = None


class FundManager(BaseModel):
    name: str | None
    begin_date: date | None
    end_date: date | None
    ann_date: date | None
    edu: str | None
    resume: str | None


class FundAsset(BaseModel):
    nav_date: date | None
    ann_date: date | None
    net_asset: float | None
    total_netasset: float | None


class FundDetails(BaseModel):
    basic: FundBasic | None
    dividends: list[FundDividend]
    managers: list[FundManager]
    asset: FundAsset | None
    errors: dict[str, str]


class PeerPeriod(BaseModel):
    label: str
    partial: bool
    start_date: date | None
    end_date: date | None
    fund_return: float | None
    peer_average: float | None
    rank: int | None
    sample_count: int
    quartile: int | None
    quartile_label: str | None
    reason: str | None


class PeerReturns(BaseModel):
    as_of: date
    category: str | None
    category_source: str | None
    category_snapshot_date: date | None
    groups: dict[str, list[PeerPeriod]]


class BenchmarkSeries(Fund):
    points: list[ReturnPoint]


class FundCoverage(DateRange):
    money_market: bool = False


class MoneyYieldPoint(BaseModel):
    yield_date: date
    income_per_10000: float | None
    annualized_7d: float | None


class FundAnalysis(BaseModel):
    fund: Fund
    actual_range: DateRange | None
    nav: list[NavPoint]
    money_yield: list[MoneyYieldPoint] | None = None
    performance: list[PerformancePoint]
    performance_error: str | None
    metrics: Metrics | None
    metrics_error: str | None
    benchmarks: list[BenchmarkSeries]
    benchmark_errors: dict[str, str]
    details: FundDetails
    peer_returns: PeerReturns | None
    peer_error: str | None


class FundComparison(BaseModel):
    funds: list[Fund]
    actual_range: DateRange
    dates: list[date]
    returns: dict[str, list[float | None]]
    metrics: dict[str, Metrics | None]
    errors: dict[str, str]
