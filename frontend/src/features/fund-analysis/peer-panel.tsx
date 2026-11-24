import { useState } from "react"
import { ChevronDown, ListOrdered } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import type { PeerGroup, PeerPeriod, PeerReturns } from "@/lib/api"
import { direction, signedPercent } from "@/lib/metrics"

const groups = [["stages", "阶段涨幅"], ["quarters", "季度涨幅"], ["years", "年度涨幅"]] as const
const rows = [["fund_return", "基金涨幅"], ["peer_average", "同类平均"], ["rank", "同类排名"], ["quartile", "四分位排名"]] as const

function ReturnCell({ value, absoluteMax }: { value: number | null; absoluteMax: number }) {
  if (value == null) return <span className="text-muted-foreground">—</span>
  const width = absoluteMax ? Math.abs(value) / absoluteMax * 50 : 0
  return (
    <span className="inline-block w-16 text-right">
      <span className={`font-medium ${direction(value)}`}>{signedPercent.format(value)}</span>
      <span aria-hidden="true" className="relative mt-1 block h-1.5 rounded-full bg-muted">
        <span className="absolute top-0 bottom-0 left-1/2 w-px bg-border" />
        <span className={`absolute top-0 bottom-0 rounded-full ${value < 0 ? "bg-loss/70" : "bg-gain/70"}`}
          style={{ left: value < 0 ? `${50 - width}%` : "50%", width: `${width}%` }} />
      </span>
    </span>
  )
}

function Quartile({ period }: { period: PeerPeriod }) {
  const { quartile, quartile_label: label } = period
  if (quartile == null) return "—"
  return (
    <span className="inline-flex items-center gap-1.5">
      <span aria-hidden="true" className="inline-flex gap-0.5">
        {[1, 2, 3, 4].map((level) => <span key={level} className={`h-2 w-2 rounded-sm ${level === quartile ? "bg-primary" : "bg-muted"}`} />)}
      </span>
      {label}
    </span>
  )
}

export function PeerPanel({ data, error }: { data: PeerReturns | null; error: string | null }) {
  const [group, setGroup] = useState<PeerGroup>("stages")
  const periods = data?.groups[group] ?? []
  const absoluteMax = Math.max(0, ...periods.flatMap(({ fund_return, peer_average }) =>
    [Math.abs(fund_return ?? 0), Math.abs(peer_average ?? 0)]))
  return (
    <Card className="min-w-0 gap-0 py-0 shadow-none">
      <CardContent className="px-4 py-5 sm:px-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="flex items-center gap-2 text-base font-semibold"><ListOrdered aria-hidden="true" className="size-4 text-primary" />涨幅与同类比较</h2>
          {data ? <span className="rounded-md bg-background px-2 py-1 text-xs text-muted-foreground">统计截至 {data.as_of}</span> : null}
        </div>
        {data ? (
          <>
            <div className="my-3 flex flex-wrap items-center justify-between gap-2">
              <div className="inline-flex max-w-full flex-wrap gap-0.5 rounded-lg bg-muted p-1" aria-label="统计周期">
                {groups.map(([key, label]) => (
                  <Button key={key} type="button" variant="ghost" size="sm"
                    className={key === group ? "bg-card text-primary shadow-xs hover:bg-card" : "text-muted-foreground"}
                    aria-pressed={key === group} onClick={() => setGroup(key)}>{label}</Button>
                ))}
              </div>
              <p className="text-xs text-muted-foreground">
                {data.category ? <><span className="font-medium text-foreground">{data.category}</span> · {data.category_source === "akshare_eastmoney" ? "天天基金（AKShare）" : data.category_source ?? "来源未提供"} {data.category_snapshot_date ?? "日期未提供"}</> :
                  "暂无天天基金分类，仅展示基金涨幅。"}
              </p>
            </div>
            <div role="region" aria-label="同类比较表" tabIndex={0} className="max-w-full overflow-auto rounded-md border">
              <table className="w-full border-collapse text-right text-sm whitespace-nowrap">
                <thead className="bg-muted">
                  <tr>
                    <th className="sticky left-0 bg-muted px-3 py-2 text-left font-medium" scope="col">统计项</th>
                    {periods.map((period) => (
                      <th key={period.label} className="px-3 py-2 font-medium" scope="col">
                        {period.label}
                        {period.partial ? <small className="block text-muted-foreground">截至 {period.end_date ?? data.as_of}</small> : null}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {rows.map(([key, label]) => (
                    <tr key={key} className="border-t even:bg-background/65">
                      <th className="sticky left-0 z-1 bg-card px-3 py-2 text-left font-medium" scope="row">{label}</th>
                      {periods.map((period) => {
                        const hint = [`${period.start_date ?? "—"} 至 ${period.end_date ?? "—"}`, period.reason].filter(Boolean).join(" · ")
                        return (
                          <td key={period.label} title={hint} className="px-3 py-2">
                            {key === "quartile" ? <Quartile period={period} /> :
                              key === "rank" ? (period.rank == null ? "—" : `${period.rank} / ${period.sample_count}`) :
                                <ReturnCell value={period[key]} absoluteMax={absoluteMax} />}
                          </td>
                        )
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <details className="group mt-3 text-xs text-muted-foreground">
              <summary className="inline-flex cursor-pointer items-center gap-1.5 font-medium hover:text-primary">同类统计口径<ChevronDown aria-hidden="true" className="size-3.5 group-open:rotate-180" /></summary>
              <p className="mt-1 leading-relaxed">统计截至最新净值日，独立于图表区间。同类平均为有效份额等权平均，含本基金。各期样本数可能不同，四分位由优到劣为优秀、良好、一般、不佳。</p>
            </details>
          </>
        ) : <p className="mt-2 text-sm text-muted-foreground">{error ?? "暂无可展示的涨幅数据。"}</p>}
      </CardContent>
    </Card>
  )
}
