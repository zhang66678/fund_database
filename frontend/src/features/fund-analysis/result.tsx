import { lazy, Suspense } from "react"
import { CalendarDays, ChartNoAxesCombined, ChevronDown, Gauge, Info } from "lucide-react"
import { Card, CardContent } from "@/components/ui/card"
import { MetricNotes } from "@/components/metric-notes"
import type { DateRange, Fund, FundAnalysis } from "@/lib/api"
import { direction, metricsFields, percent, ratio, signedPercent } from "@/lib/metrics"
import type { Curve } from "./curves"
import { FundDisclosures, FundOverview } from "./disclosures"
import { PeerPanel } from "./peer-panel"

const NavChart = lazy(() => import("./nav-chart"))
const MoneyYieldChart = lazy(() => import("./nav-chart").then(({ MoneyYieldChart }) => ({ default: MoneyYieldChart })))
const navNumber = new Intl.NumberFormat("zh-CN", { minimumFractionDigits: 4, maximumFractionDigits: 4 })
const moneyPercent = new Intl.NumberFormat("zh-CN", { style: "percent", minimumFractionDigits: 3, maximumFractionDigits: 4 })

function PerformanceCard({ metrics, error }: { metrics: FundAnalysis["metrics"]; error: string | null }) {
  return (
    <Card className="min-w-0 gap-0 py-0 shadow-none">
      <CardContent className="space-y-4 px-4 py-5 sm:px-5">
        <div>
          <h2 className="flex items-center gap-2 text-base font-semibold"><Gauge aria-hidden="true" className="size-4 text-primary" />绩效指标</h2>
          {metrics ? <p className="mt-1 text-xs text-muted-foreground">{metrics.start_date} 至 {metrics.end_date}</p> : null}
        </div>
        {error ? <p className="rounded-md bg-background px-3 py-2 text-sm leading-relaxed text-muted-foreground">{error}</p> : null}
        <dl className="divide-y">
          {metricsFields.map(([key, label, asPercent]) => {
            const value = metrics?.metrics[key]
            return (
              <div key={key} className="flex items-baseline justify-between gap-3 py-2.5 first:pt-0 last:pb-0">
                <dt className="text-sm text-muted-foreground">{label}</dt>
                <dd className={`text-right text-base font-semibold ${key === "annual_return" ? direction(value) : ""}`}>
                  {value == null ? "—" : (asPercent ? percent : ratio).format(value)}
                </dd>
              </div>
            )
          })}
        </dl>
        {metrics ? (
          <>
            {metrics.short_period || metrics.missing_count > 0 ? (
              <div className="flex flex-wrap gap-1.5 text-xs text-muted-foreground">
                {metrics.short_period ? <span className="rounded-md bg-muted px-2 py-1">区间不足一年</span> : null}
                {metrics.missing_count ? <span className="rounded-md bg-muted px-2 py-1">缺失 {metrics.missing_count}/{metrics.expected_nav_count} 个开市日</span> : null}
              </div>
            ) : null}
            <details className="group border-t pt-3">
              <summary className="flex cursor-pointer list-none items-center justify-between gap-2 text-xs font-medium text-muted-foreground hover:text-primary">
                指标计算口径<ChevronDown aria-hidden="true" className="size-3.5 group-open:rotate-180" />
              </summary>
              <div className="mt-2"><MetricNotes metrics={metrics} /></div>
            </details>
          </>
        ) : null}
      </CardContent>
    </Card>
  )
}

export function AnalysisResult({ result, requested, curves, catalog }: {
  result: FundAnalysis; requested: DateRange; curves: Curve[]; catalog: Fund[]
}) {
  const last = result.nav.at(-1)
  const money = result.money_yield
  const lastMoney = money?.at(-1)
  const change = result.performance.at(-1)?.cumulative_return
  const { metrics, fund, actual_range: range } = result
  const showRequested = !range || range.start_date !== requested.start_date || range.end_date !== requested.end_date
  const type = result.details.basic?.fund_type
  const values = money != null ? [
    ["每万份收益（元）", lastMoney?.income_per_10000 == null ? "—" : navNumber.format(lastMoney.income_per_10000), ""],
    ["七日年化收益率", lastMoney?.annualized_7d == null ? "—" : moneyPercent.format(lastMoney.annualized_7d), ""],
    ["收益日期", lastMoney?.yield_date ?? "—", ""],
  ] as const : [
    ["期末单位净值", last?.unit_nav == null ? "—" : navNumber.format(last.unit_nav), ""],
    ["区间累计收益", change == null ? "—" : signedPercent.format(change), direction(change)],
    ["期末累计净值", last?.accum_nav == null ? "—" : navNumber.format(last.accum_nav), ""],
  ] as const
  const warnings = [
    ...(result.performance_error && (curves.includes("cumulative_return") || curves.includes("drawdown")) ? [`收益及回撤暂不可用：${result.performance_error}`] : []),
    ...result.benchmarks.flatMap(({ name, points }) => {
      const end = points.reduce((last, point) => point.cumulative_return == null ? last : point.nav_date, "")
      return end && end !== points.at(-1)?.nav_date ? [`${name}行情截至 ${end}。`] : []
    }),
    ...Object.entries(result.benchmark_errors).map(([code, error]) => `${catalog.find((item) => item.code === code)?.name ?? code}：${error}`),
  ]

  return (
    <>
      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(15.5rem,0.32fr)]">
        <Card className="min-w-0 gap-0 overflow-hidden py-0 shadow-none">
          <CardContent className="px-4 pt-5 pb-4 sm:px-6 sm:pt-6">
            <div className="mb-4 flex flex-wrap items-end justify-between gap-2.5">
              <div className="min-w-0">
                <h2 className="break-words text-xl font-semibold tracking-tight sm:text-2xl">{fund.name}</h2>
                <p className="mt-1.5 flex flex-wrap items-center gap-2 text-xs font-medium text-muted-foreground">
                  <span>{fund.code}</span>
                  {type ? <span className="rounded-md bg-accent px-1.5 py-0.5 text-accent-foreground">{type}</span> : null}
                </p>
              </div>
              <div className="flex items-start gap-1.5 text-xs text-muted-foreground">
                <CalendarDays aria-hidden="true" className="size-3.5 shrink-0" />
                <div className="space-y-1">
                  {range ? <p>实际{money != null ? "收益" : "净值"}区间 {range.start_date} 至 {range.end_date}</p> : null}
                  {showRequested ? <p>已提交区间 {requested.start_date} 至 {requested.end_date}</p> : null}
                </div>
              </div>
            </div>
            {range ? (
              <>
                <dl className="grid grid-cols-3 divide-x rounded-lg border bg-background">
                  {values.map(([label, value, color]) => (
                    <div key={label} className="row-span-2 grid min-w-0 grid-rows-subgrid gap-1 px-2.5 py-3 sm:px-4">
                      <dt className="text-xs text-muted-foreground">{label}</dt>
                      <dd className={`break-words text-lg leading-tight font-semibold sm:text-2xl ${color}`}>{value}</dd>
                    </div>
                  ))}
                </dl>
                <h3 className="mt-5 flex items-center gap-2 text-sm font-semibold">
                  <ChartNoAxesCombined aria-hidden="true" className="size-4 text-primary" />{money != null ? "货币基金收益走势" : "净值与收益走势"}
                </h3>
                <Suspense fallback={<p className="py-8 text-sm text-muted-foreground" role="status">正在加载图表…</p>}>
                  {money != null ? <MoneyYieldChart points={money} range={range} /> : <NavChart result={result} range={range} curves={curves} />}
                </Suspense>
                {warnings.length ? (
                  <div className="mt-2 flex items-start gap-2 rounded-md bg-background px-3 py-2 text-xs leading-relaxed text-muted-foreground">
                    <Info aria-hidden="true" className="mt-0.5 size-3.5 shrink-0" />
                    <ul className="space-y-0.5">{warnings.map((message) => <li key={message}>{message}</li>)}</ul>
                  </div>
                ) : null}
              </>
            ) : (
              <p role="status" className="rounded-md border bg-background px-4 py-5 text-sm text-muted-foreground">
                所选区间暂无{money != null ? "货币基金收益" : "净值"}。可调整日期查看走势。
              </p>
            )}
          </CardContent>
        </Card>
        <aside aria-label="绩效与概览" className="grid min-w-0 gap-4 sm:grid-cols-2 lg:grid-cols-1">
          {range && money == null ? <PerformanceCard metrics={metrics} error={result.metrics_error} /> : null}
          <FundOverview details={result.details} />
        </aside>
      </div>
      {range && money == null ? <PeerPanel data={result.peer_returns} error={result.peer_error} /> : null}
      <FundDisclosures details={result.details} />
    </>
  )
}
