import { lazy, Suspense, useState, type FormEvent } from "react"
import { ArrowRight, CalendarDays, ChartNoAxesCombined, Layers, Table2, X } from "lucide-react"
import { MetricNotes } from "@/components/metric-notes"
import { defaultPreset, emptyRange, FundSearch, presetRange, QueryFeedback, RangeFields, type Preset, type Selection } from "@/components/query-controls"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { WorkspaceEmpty } from "@/components/workspace-empty"
import { errorMessage, readComparison, readCoverage, type DateRange, type Fund, type FundComparison } from "@/lib/api"
import { metricsFields, percent, ratio } from "@/lib/metrics"

const ComparisonChart = lazy(() => import("../fund-analysis/nav-chart").then((module) => ({ default: module.ComparisonChart })))

function commonCoverage(funds: Selection[]): DateRange | null {
  if (funds.length < 2) return null
  const start = funds.reduce((latest, fund) => latest > fund.coverage.start_date ? latest : fund.coverage.start_date, "")
  const end = funds.reduce((earliest, fund) => earliest < fund.coverage.end_date ? earliest : fund.coverage.end_date, funds[0].coverage.end_date)
  return start <= end ? { start_date: start, end_date: end } : null
}

function ComparisonResult({ result, requested }: { result: FundComparison; requested: DateRange }) {
  const range = result.actual_range
  const aligned = requested.start_date !== range.start_date || requested.end_date !== range.end_date
  return (
    <>
      <Card className="min-w-0 gap-0 py-0 shadow-none">
        <CardContent className="px-4 py-5 sm:px-6">
          <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="flex items-center gap-2 text-lg font-semibold tracking-tight">
                <ChartNoAxesCombined aria-hidden="true" className="size-4 text-primary" />累计收益对比
              </h2>
              <p className="mt-1.5 flex items-center gap-1.5 text-xs text-muted-foreground">
                <CalendarDays aria-hidden="true" className="size-3.5 shrink-0" />共同开市日 {range.start_date} 至 {range.end_date}
              </p>
            </div>
            <dl className="flex divide-x rounded-lg border bg-background">
              <div className="px-3 py-2"><dt className="text-xs text-muted-foreground">对比基金</dt><dd className="font-semibold">{result.funds.length} <span className="text-xs font-normal text-muted-foreground">只</span></dd></div>
              <div className="px-3 py-2"><dt className="text-xs text-muted-foreground">开市日</dt><dd className="font-semibold">{result.dates.length} <span className="text-xs font-normal text-muted-foreground">天</span></dd></div>
            </dl>
          </div>
          {aligned ? <p className="mt-1 text-xs text-muted-foreground">已提交区间 {requested.start_date} 至 {requested.end_date}。</p> : null}
          <Suspense fallback={<p className="py-8 text-sm text-muted-foreground" role="status">正在加载图表…</p>}>
            <ComparisonChart result={result} />
          </Suspense>
          {Object.values(result.returns).some((values) => values.includes(null)) ? (
            <p className="mt-2 text-xs text-muted-foreground">部分基金存在数据缺口，曲线保留断点。</p>
          ) : null}
        </CardContent>
      </Card>
      <Card className="min-w-0 gap-0 py-0 shadow-none">
        <CardContent className="px-4 py-5 sm:px-6">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h2 className="flex items-center gap-2 text-base font-semibold"><Table2 aria-hidden="true" className="size-4 text-primary" />绩效对照</h2>
            <div className="flex gap-1.5 text-xs"><span className="rounded-md bg-gain/8 px-2 py-1 text-gain">最优</span><span className="rounded-md bg-loss/8 px-2 py-1 text-loss">最差</span></div>
          </div>
          <div role="region" aria-label="绩效对照表" tabIndex={0} className="max-w-full overflow-auto rounded-md border">
            <table className="w-full border-collapse text-right text-sm whitespace-nowrap">
              <thead className="bg-muted">
                <tr>
                  <th scope="col" className="sticky left-0 bg-muted px-3 py-2 text-left font-medium">指标</th>
                  {result.funds.map(({ code, name }) => (
                    <th key={code} scope="col" className="px-3 py-2 font-medium">
                      {name}<span className="block text-xs text-muted-foreground">{code}</span>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {metricsFields.map(([key, label, asPercent, higherIsBetter]) => {
                  const values = result.funds.map(({ code }) => result.metrics[code]?.metrics[key] ?? null)
                  const rounded = values.map((value) => value == null ? null : Number((value * (asPercent ? 100 : 1)).toFixed(2)))
                  const distinct = rounded.filter((value) => value != null)
                  const low = Math.min(...distinct)
                  const high = Math.max(...distinct)
                  const best = higherIsBetter ? high : low
                  const worst = higherIsBetter ? low : high
                  return (
                    <tr key={key} className="border-t even:bg-background/65">
                      <th scope="row" className="sticky left-0 z-1 bg-card px-3 py-2.5 text-left font-medium">{label}</th>
                      {result.funds.map(({ code }, index) => {
                        const value = values[index]
                        const rank = low < high && rounded[index] === best ? "最优" : low < high && rounded[index] === worst ? "最差" : undefined
                        const color = rank === "最优" ? "bg-gain/8 text-gain font-semibold" : rank === "最差" ? "bg-loss/8 text-loss font-semibold" : ""
                        return <td key={code} title={rank} className={`px-3 py-2.5 ${color}`}>
                          {value == null ? "无法计算" : (asPercent ? percent : ratio).format(value)}{rank ? <span className="sr-only">（{rank}）</span> : null}
                        </td>
                      })}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <p className="mt-3 text-xs leading-relaxed text-muted-foreground">同一行最优值标红、最差值标绿。波动、下行风险和最大回撤越低越优，同值不着色。</p>
          {result.funds.map(({ code, name }) => result.errors[code] ? (
            <p key={code} className="mt-2 text-xs text-muted-foreground">{name}（{code}）：{result.errors[code]}</p>
          ) : null)}
          {Object.values(result.metrics).some((metrics) => metrics?.short_period) ? <p className="mt-2 text-xs text-muted-foreground">统计区间不足一年。</p> : null}
          {Object.values(result.metrics).some(Boolean) ? (
            <details className="mt-3">
              <summary className="cursor-pointer text-sm font-medium">指标计算口径</summary>
              {result.funds.map(({ code, name }) => {
                const metrics = result.metrics[code]
                return metrics ? <div key={code} className="mt-2"><h3 className="text-xs font-medium">{name}（{code}）</h3><MetricNotes metrics={metrics} /></div> : null
              })}
            </details>
          ) : null}
        </CardContent>
      </Card>
    </>
  )
}

export function FundComparisonPage() {
  const [funds, setFunds] = useState<Selection[]>([])
  const [range, setRange] = useState<DateRange>(emptyRange)
  const [preset, setPreset] = useState<Preset>(defaultPreset)
  const [adding, setAdding] = useState(false)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState("")
  const [submitted, setSubmitted] = useState<{ range: DateRange; result: FundComparison } | null>(null)
  const coverage = commonCoverage(funds)
  const modified = !!submitted && (
    range.start_date !== submitted.range.start_date || range.end_date !== submitted.range.end_date ||
    funds.length !== submitted.result.funds.length || funds.some(({ code }, index) => code !== submitted.result.funds[index]?.code)
  )

  function changeFunds(next: Selection[]) {
    setFunds(next)
    const nextCoverage = commonCoverage(next)
    if (!nextCoverage) {
      setRange(emptyRange)
    } else if (preset === "自定义" && range.start_date >= nextCoverage.start_date && range.end_date <= nextCoverage.end_date) {
      setRange(range)
    } else {
      setRange(presetRange(preset, nextCoverage))
    }
  }

  async function add(fund: Fund) {
    setAdding(true)
    try {
      const bounds = await readCoverage(fund.code)
      if (!bounds) throw new Error("这只基金暂无本地数据。")
      if (bounds.money_market) throw new Error("请在基金分析页查看货币基金的每万份收益和七日年化收益率。")
      changeFunds([...funds, { ...fund, coverage: bounds }])
    } finally {
      setAdding(false)
    }
  }

  async function compare(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (running || adding || !coverage) return
    if (range.start_date > range.end_date) {
      setError("开始日期不能晚于结束日期。")
      return
    }
    setError("")
    setRunning(true)
    try {
      const result = await readComparison(funds.map((fund) => fund.code), range)
      setSubmitted({ result, range })
    } catch (error) {
      setSubmitted(null)
      setError(errorMessage(error))
    } finally {
      setRunning(false)
    }
  }

  return (
    <>
      <h1 className="text-[1.75rem] leading-tight font-semibold tracking-tight sm:text-[2rem]">基金对比</h1>
      <Card className="gap-0 py-0 shadow-none">
        <CardContent className="px-4 py-4 sm:px-5">
          <div className="grid items-start gap-4 lg:grid-cols-[minmax(16rem,1fr)_auto]">
            <FundSearch onPick={add} selected={funds.map(({ code }) => code)} multiple />
            <form onSubmit={compare} className="flex flex-wrap items-end gap-2">
              <div className="w-full sm:w-auto">
                <RangeFields coverage={adding ? null : coverage} range={range} preset={preset}
                  onChange={(next, label) => { setRange(next); setPreset(label) }} />
              </div>
              <Button type="submit" className="w-full sm:w-auto" disabled={!coverage || adding || running || !range.start_date || !range.end_date}>
                {running ? "对比中…" : "开始对比"}
                <ArrowRight aria-hidden="true" />
              </Button>
            </form>
          </div>
          {funds.length ? (
            <ul className="mt-3 flex flex-wrap gap-2" aria-label="已选基金">
              {funds.map(({ code, name }) => (
                <li key={code} className="inline-flex max-w-full items-center gap-1 rounded-md border border-primary/15 bg-accent py-1 pl-2 text-xs text-accent-foreground">
                  <Layers className="size-3 shrink-0" aria-hidden="true" />
                  <span className="min-w-0 break-words">{name === code ? code : `${code} ${name}`}</span>
                  <Button type="button" variant="ghost" size="xs" aria-label={`移除 ${code}`} disabled={adding}
                    onClick={() => changeFunds(funds.filter((item) => item.code !== code))}><X aria-hidden="true" /></Button>
                </li>
              ))}
            </ul>
          ) : null}
          {coverage ? <p className="mt-3 flex items-center gap-1.5 text-xs text-muted-foreground"><CalendarDays aria-hidden="true" className="size-3.5 shrink-0" />共同覆盖 {coverage.start_date} 至 {coverage.end_date}</p> :
            funds.length >= 2 ? <p className="mt-3 text-sm text-destructive" role="status">所选基金没有共同净值区间，请调整基金选择。</p> : null}
        </CardContent>
      </Card>
      <QueryFeedback modified={modified && !running} error={error} />
      {submitted ? <ComparisonResult result={submitted.result} requested={submitted.range} /> : (
        <WorkspaceEmpty mode="comparison" picked={funds.length} busy={running} ready={!!coverage} />
      )}
    </>
  )
}
