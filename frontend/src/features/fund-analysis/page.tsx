import { useEffect, useState, type FormEvent } from "react"
import { ArrowRight, CalendarDays, ChevronDown, SlidersHorizontal } from "lucide-react"
import { defaultPreset, emptyRange, FundSearch, presetRange, QueryFeedback, RangeFields, type Preset } from "@/components/query-controls"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { WorkspaceEmpty } from "@/components/workspace-empty"
import { errorMessage, listBenchmarks, readAnalysis, readCoverage, type DateRange, type Fund, type FundAnalysis, type FundCoverage } from "@/lib/api"
import { curveOptions, defaultCurves, type Curve } from "./curves"
import { AnalysisResult } from "./result"

function toggle<T>(values: T[], item: T) {
  return values.includes(item) ? values.filter((value) => value !== item) : [...values, item]
}

function sameOptions<T>(left: T[], right: T[]) {
  return left.length === right.length && left.every((value) => right.includes(value))
}

function Choice({ label, checked, onChange }: { label: string; checked: boolean; onChange: () => void }) {
  return (
    <label className={`inline-flex cursor-pointer items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-xs font-medium ${checked ? "border-primary/20 bg-accent text-accent-foreground" : "bg-card text-muted-foreground hover:border-primary/35"}`}>
      <input type="checkbox" checked={checked} className="size-3.5 accent-primary" onChange={onChange} />
      {label}
    </label>
  )
}

export function FundAnalysisPage() {
  const [selected, setSelected] = useState<(Fund & { coverage: FundCoverage | null }) | null>(null)
  const [{ range, preset }, setDates] = useState<{ range: DateRange; preset: Preset }>({ range: emptyRange, preset: defaultPreset })
  const [curves, setCurves] = useState<Curve[]>(defaultCurves)
  const [benchmarks, setBenchmarks] = useState<string[]>([])
  const [catalog, setCatalog] = useState<Fund[]>([])
  const [catalogError, setCatalogError] = useState("")
  const [submitted, setSubmitted] = useState<{ range: DateRange; curves: Curve[]; benchmarks: string[]; result: FundAnalysis } | null>(null)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState("")
  const coverage = selected?.coverage
  const unavailable = selected !== null && coverage === null
  const modified = !!submitted && (
    selected?.code !== submitted.result.fund.code || range.start_date !== submitted.range.start_date
    || range.end_date !== submitted.range.end_date || !sameOptions(curves, submitted.curves)
    || !sameOptions(benchmarks, submitted.benchmarks)
  )

  useEffect(() => {
    let active = true
    void listBenchmarks().then((funds) => { if (active) setCatalog(funds) })
      .catch(() => { if (active) setCatalogError("暂时无法加载宽基列表。") })
    return () => { active = false }
  }, [])

  async function select(fund: Fund) {
    const bounds = await readCoverage(fund.code)
    setSelected({ ...fund, coverage: bounds })
    setError("")
    if (!bounds) {
      setDates({ range: emptyRange, preset: defaultPreset })
      setSubmitted(null)
      return
    }
    const clamp = (date: string) => {
      if (!date) return date
      if (date < bounds.start_date) return bounds.start_date
      return date > bounds.end_date ? bounds.end_date : date
    }
    setDates(({ range, preset }) => ({
      preset,
      range: preset === "自定义"
        ? { start_date: clamp(range.start_date), end_date: clamp(range.end_date) }
        : presetRange(preset, bounds),
    }))
  }

  async function analyze(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selected || !coverage || running) return
    if (range.start_date > range.end_date || (!coverage.money_market && !curves.length && !benchmarks.length)) {
      setError(range.start_date > range.end_date ? "开始日期不能晚于结束日期。" : "请至少选择一条曲线或一个宽基指数。")
      return
    }
    setRunning(true)
    setError("")
    try {
      const codes = coverage.money_market ? [] : catalog.filter((item) => benchmarks.includes(item.code)).map((item) => item.code)
      const result = await readAnalysis(selected.code, range, codes)
      setSubmitted({ range, curves, benchmarks, result })
    } catch (error) {
      setSubmitted(null)
      setError(errorMessage(error))
    } finally {
      setRunning(false)
    }
  }

  return (
    <>
      <h1 className="text-[1.75rem] leading-tight font-semibold tracking-tight sm:text-[2rem]">基金分析</h1>
      <Card className="gap-0 py-0 shadow-none">
        <CardContent className="px-4 py-4 sm:px-5">
          <div className="grid items-start gap-4 lg:grid-cols-[minmax(16rem,1fr)_auto]">
            <div className="min-w-0">
              <FundSearch onPick={select} selected={selected ? [selected.code] : []} />
              {selected ? (
                <p className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
                  <b className="font-medium text-foreground">{selected.name}</b>
                  {coverage ? <span className="inline-flex items-center gap-1"><CalendarDays aria-hidden="true" className="size-3" />{coverage.money_market ? "收益覆盖" : "净值覆盖"} {coverage.start_date} 至 {coverage.end_date}</span> : null}
                </p>
              ) : null}
            </div>
            <form id="analysis-query" onSubmit={analyze} className="flex flex-wrap items-end gap-2">
              <div className="w-full sm:w-auto">
                <RangeFields coverage={coverage ?? null} range={range} preset={preset}
                  onChange={(range, preset) => setDates({ range, preset })} />
              </div>
              <Button type="submit" className="w-full sm:w-auto" disabled={!coverage || running || !range.start_date || !range.end_date}>
                {running ? "查询中…" : "查询"}
                <ArrowRight aria-hidden="true" />
              </Button>
            </form>
          </div>
          {unavailable || coverage?.money_market ? null : <details className="group mt-3 border-t pt-2">
            <summary className="flex cursor-pointer list-none items-center gap-2 rounded-md py-1.5 text-sm font-medium focus-visible:outline-2 focus-visible:outline-ring">
              <SlidersHorizontal aria-hidden="true" className="size-4 text-primary" />
              曲线与宽基
              <span className="rounded-full bg-muted px-2 py-0.5 text-xs font-normal text-muted-foreground">{curves.length} 条曲线 · {benchmarks.length} 个指数</span>
              <ChevronDown aria-hidden="true" className="ml-auto size-4 text-muted-foreground group-open:rotate-180" />
            </summary>
            <div className="mt-2 grid gap-3 rounded-lg bg-background p-3 lg:grid-cols-2">
              <fieldset className="min-w-0">
                <legend className="mb-2 text-xs font-medium text-muted-foreground">展示曲线</legend>
                <div className="flex flex-wrap gap-1.5">
                  {curveOptions.map(([key, label]) => <Choice key={key} label={label} checked={curves.includes(key)} onChange={() => setCurves((values) => toggle(values, key))} />)}
                </div>
              </fieldset>
              <fieldset className="min-w-0">
                <legend className="mb-2 text-xs font-medium text-muted-foreground">宽基对比</legend>
                <div className="flex flex-wrap gap-1.5">
                  {catalog.map(({ code, name }) => <Choice key={code} label={name} checked={benchmarks.includes(code)} onChange={() => setBenchmarks((values) => toggle(values, code))} />)}
                  {catalogError ? <p className="text-sm text-muted-foreground">{catalogError}</p> : null}
                </div>
              </fieldset>
            </div>
          </details>}
        </CardContent>
      </Card>
      <QueryFeedback modified={!unavailable && modified && !running} error={unavailable ? "" : error} />
      {unavailable ? (
        <Card className="py-0 shadow-none">
          <CardContent role="status" className="px-5 py-8 text-sm text-muted-foreground">暂无本地收益数据。</CardContent>
        </Card>
      ) : submitted ? <AnalysisResult result={submitted.result} requested={submitted.range} curves={submitted.curves} catalog={catalog} /> : (
        <WorkspaceEmpty mode="analysis" picked={selected ? 1 : 0} busy={running} money={coverage?.money_market} />
      )}
    </>
  )
}
