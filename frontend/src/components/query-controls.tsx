import { useId, useState, type FormEvent } from "react"
import { AlertCircle, Clock3, Search } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { errorMessage, searchFunds, type DateRange, type Fund, type FundCoverage, type SearchResult } from "@/lib/api"

export type Selection = Fund & { coverage: FundCoverage }
const presets = [["近1个月", 1], ["近3个月", 3], ["近6个月", 6], ["近1年", 12], ["近3年", 36], ["全部", 0]] as const
export type Preset = typeof presets[number][0] | "自定义"
export const defaultPreset = "近1年"
export const emptyRange: DateRange = { start_date: "", end_date: "" }

export function presetRange(preset: Preset, coverage: DateRange) {
  const months = presets.find(([label]) => label === preset)?.[1]
  if (!months) return coverage
  const [year, month, day] = coverage.end_date.split("-").map(Number)
  const start = new Date(Date.UTC(year, month - 1 - months, 1))
  const last = new Date(Date.UTC(start.getUTCFullYear(), start.getUTCMonth() + 1, 0)).getUTCDate()
  start.setUTCDate(Math.min(day, last))
  const earliest = start.toISOString().slice(0, 10)
  return { start_date: earliest < coverage.start_date ? coverage.start_date : earliest, end_date: coverage.end_date }
}

export function FundSearch({ onPick, selected, multiple = false }: {
  onPick: (fund: Fund) => Promise<void>
  selected: string[]
  multiple?: boolean
}) {
  const input = useId()
  const [keyword, setKeyword] = useState("")
  const [matches, setMatches] = useState<SearchResult | null>(null)
  const [busy, setBusy] = useState<"search" | "select" | null>(null)
  const [error, setError] = useState("")
  const value = keyword.trim()
  const exact = /^[0-9]{6}(?:\.OF)?$/i.test(value) ? value.slice(0, 6) + ".OF" : null

  async function find(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!value || busy) return
    setBusy("search")
    setError("")
    setMatches(null)
    try {
      setMatches(await searchFunds(value))
    } catch (error) {
      setError(errorMessage(error))
    } finally {
      setBusy(null)
    }
  }

  async function pick(fund: Fund) {
    setBusy("select")
    setError("")
    try {
      await onPick(fund)
      setMatches(null)
      setKeyword(multiple ? "" : fund.code.slice(0, 6))
    } catch (error) {
      setError(errorMessage(error))
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="min-w-0">
      <form onSubmit={find}>
        <label htmlFor={input} className="mb-1.5 block text-sm font-medium">基金代码或名称</label>
        <div className="flex flex-wrap gap-2">
          <div className="relative min-w-32 flex-1">
            <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
            <Input id={input} type="search" maxLength={64} placeholder="例如 000001" value={keyword}
              className="pl-9" onChange={(event) => setKeyword(event.target.value)} />
          </div>
          <Button type="submit" variant="outline" disabled={!!busy || !value}>
            {busy === "search" ? "搜索中…" : "搜索"}
          </Button>
          {exact && !selected.includes(exact) ? (
            <Button type="button" variant="outline" disabled={!!busy}
              onClick={() => void pick(matches?.funds.find((fund) => fund.code === exact) ?? { code: exact, name: exact })}>
              使用代码
            </Button>
          ) : null}
        </div>
      </form>
      {error ? <p className="mt-2 text-sm text-destructive" role="alert">{error}</p> : null}
      {busy === "select" ? <p className="mt-2 text-sm text-muted-foreground" role="status">正在读取可查询日期…</p> : null}
      {matches ? (
        <section aria-label="搜索结果" className="mt-3">
          {matches.truncated ? <p className="mb-2 text-xs text-muted-foreground">仅显示前 50 只基金，请缩小搜索范围。</p> : null}
          {matches.funds.length ? (
            <ul className="max-h-44 divide-y divide-border overflow-auto rounded-md border">
              {matches.funds.map((fund) => (
                <li key={fund.code}>
                  <Button type="button" variant="ghost" disabled={!!busy || selected.includes(fund.code)} onClick={() => void pick(fund)}
                    className="h-auto min-h-9 w-full justify-start rounded-none text-left whitespace-normal">
                    <span className="shrink-0 text-muted-foreground">{fund.code}</span>
                    {fund.name}{selected.includes(fund.code) ? "（已选）" : ""}
                  </Button>
                </li>
              ))}
            </ul>
          ) : <p role="status" className="text-sm text-muted-foreground">未找到匹配基金，请尝试其他代码或名称。</p>}
        </section>
      ) : null}
    </div>
  )
}

export function RangeFields({ coverage, range, preset, onChange }: {
  coverage: DateRange | null
  range: DateRange
  preset: Preset
  onChange: (range: DateRange, preset: Preset) => void
}) {
  return (
    <div className="grid grid-cols-2 gap-2 sm:flex sm:flex-wrap">
      <label className="col-span-2 block text-sm font-medium">
        查询区间
        <select disabled={!coverage} value={preset} className="mt-1.5 block h-9 w-full rounded-md border bg-card px-2 focus-visible:outline-2 focus-visible:outline-ring disabled:opacity-50 sm:w-26"
          onChange={(event) => {
            const next = event.target.value as Preset
            if (coverage) onChange(next === "自定义" ? range : presetRange(next, coverage), next)
          }}>
          {presets.map(([label]) => <option key={label}>{label}</option>)}
          <option>自定义</option>
        </select>
      </label>
      {(["start_date", "end_date"] as const).map((field) => (
        <label key={field} className="min-w-0 text-sm font-medium">
          {field === "start_date" ? "开始日期" : "结束日期"}
          <Input type="date" required disabled={!coverage} className="mt-1.5 block sm:w-37"
            min={coverage?.start_date} max={coverage?.end_date} value={range[field]}
            onChange={(event) => onChange({ ...range, [field]: event.target.value }, "自定义")} />
        </label>
      ))}
    </div>
  )
}

export function QueryFeedback({ modified, error }: { modified: boolean; error: string }) {
  return (
    <>
      {modified ? <p role="status" className="flex items-center gap-2 rounded-lg border border-primary/15 bg-accent px-4 py-2.5 text-sm text-accent-foreground">
        <Clock3 aria-hidden="true" className="size-4 shrink-0" />条件已修改。提交后更新当前结果。
      </p> : null}
      {error ? <p role="alert" className="flex items-center gap-2 rounded-lg border border-destructive/20 bg-destructive/5 px-4 py-2.5 text-sm text-destructive">
        <AlertCircle aria-hidden="true" className="size-4 shrink-0" />{error}
      </p> : null}
    </>
  )
}
