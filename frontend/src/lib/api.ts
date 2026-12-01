export interface Fund {
  code: string
  name: string
}

export interface DateRange {
  start_date: string
  end_date: string
}

export interface FundCoverage extends DateRange {
  money_market?: boolean
}

export interface MoneyYieldPoint {
  yield_date: string
  income_per_10000: number | null
  annualized_7d: number | null
}

export interface SearchResult {
  funds: Fund[]
  truncated: boolean
}

export interface ReturnPoint {
  nav_date: string
  cumulative_return: number | null
}

export interface Metrics extends DateRange {
  metrics: {
    annual_return: number | null
    annual_volatility: number | null
    max_drawdown: number | null
    sharpe_ratio: number | null
    annual_downside_risk: number | null
    sortino_ratio: number | null
    calmar_ratio: number | null
  }
  nav_count: number
  return_count: number
  expected_nav_count: number
  missing_count: number
  missing_rate: number
  short_period: boolean
  excluded_non_trading_rows: number
  periods_per_year: number
  risk_free_rate: number
  target_return: number
}

export interface FundDetails {
  basic: { found_date: string | null; fund_type: string | null; benchmark: string | null } | null
  asset: { nav_date: string | null; ann_date: string | null; net_asset: number | null; total_netasset: number | null } | null
  dividends: Array<{
    ann_date: string | null
    ex_date: string | null
    record_date: string | null
    pay_date: string | null
    div_cash: number | null
    div_proc: string | null
    split_date: string | null
    split_ratio: number | null
  }>
  managers: Array<{
    name: string | null
    begin_date: string | null
    end_date: string | null
    ann_date: string | null
    edu: string | null
    resume: string | null
  }>
  errors: Partial<Record<"basic" | "asset" | "dividends" | "managers", string>>
}

export type PeerGroup = "stages" | "quarters" | "years"

export interface PeerPeriod {
  label: string
  partial: boolean
  start_date: string | null
  end_date: string | null
  fund_return: number | null
  peer_average: number | null
  rank: number | null
  sample_count: number
  quartile: number | null
  quartile_label: string | null
  reason: string | null
}

export interface PeerReturns {
  as_of: string
  category: string | null
  category_source: string | null
  category_snapshot_date: string | null
  groups: Record<PeerGroup, PeerPeriod[]>
}

export interface FundAnalysis {
  fund: Fund
  actual_range: DateRange | null
  money_yield?: MoneyYieldPoint[] | null
  nav: Array<{
    nav_date: string
    unit_nav: number | null
    accum_nav: number | null
    adj_nav: number | null
  }>
  performance: Array<ReturnPoint & { drawdown: number | null }>
  performance_error: string | null
  metrics: Metrics | null
  metrics_error: string | null
  benchmarks: Array<Fund & { points: ReturnPoint[] }>
  benchmark_errors: Record<string, string>
  details: FundDetails
  peer_returns: PeerReturns | null
  peer_error: string | null
}

export interface FundComparison {
  funds: Fund[]
  actual_range: DateRange
  dates: string[]
  returns: Record<string, Array<number | null>>
  metrics: Record<string, Metrics | null>
  errors: Record<string, string>
}

async function get<T>(path: string): Promise<T> {
  const response = await fetch(`/api/v1${path}`, { cache: "no-store" })
  if (!response.ok) {
    const error = await response.json().catch(() => null)
    throw new Error(typeof error?.detail === "string" ? error.detail : "查询失败，请检查本地查询服务。")
  }
  return response.json() as Promise<T>
}

export function searchFunds(keyword: string) {
  return get<SearchResult>(`/funds?${new URLSearchParams({ keyword })}`)
}

export function readCoverage(code: string) {
  return get<FundCoverage | null>(`/funds/${encodeURIComponent(code)}/coverage`)
}

export function listBenchmarks() {
  return get<Fund[]>("/benchmarks")
}

export function readAnalysis(code: string, range: DateRange, benchmarks: string[]) {
  const params = new URLSearchParams({ start_date: range.start_date, end_date: range.end_date })
  for (const benchmark of benchmarks) params.append("benchmarks", benchmark)
  return get<FundAnalysis>(`/funds/${encodeURIComponent(code)}/analysis?${params}`)
}

export function readComparison(codes: string[], range: DateRange) {
  const params = new URLSearchParams({ ...range })
  for (const code of codes) params.append("codes", code)
  return get<FundComparison>(`/comparison?${params}`)
}

export function errorMessage(error: unknown) {
  return error instanceof Error && !(error instanceof TypeError) ? error.message : "连接失败，请检查本地查询服务。"
}
