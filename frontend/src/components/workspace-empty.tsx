import { ChartNoAxesCombined, ChartNoAxesColumnIncreasing, Check, GitCompareArrows, Layers, ListOrdered, Plus } from "lucide-react"
import { Card } from "@/components/ui/card"

const analysisItems = [[ChartNoAxesCombined, "净值与收益"], [ChartNoAxesColumnIncreasing, "绩效指标"], [ListOrdered, "同类排名"]] as const
const moneyItems = [[ChartNoAxesCombined, "每万份收益"], [ChartNoAxesColumnIncreasing, "七日年化收益率"]] as const

export function WorkspaceEmpty({ mode, picked, busy, ready = false, money = false }: {
  mode: "analysis" | "comparison"; picked: number; busy: boolean; ready?: boolean; money?: boolean
}) {
  const analysis = mode === "analysis"
  const Icon = analysis ? ChartNoAxesCombined : GitCompareArrows
  const title = analysis
    ? picked ? (money ? "查看货币基金收益" : "查看基金走势和绩效") : "选择一只基金开始分析"
    : picked === 0 ? "选择至少两只基金开始对比" : picked === 1 ? "再添加一只基金" : ready ? "查看共同区间的表现" : "调整所选基金"
  const hint = analysis
    ? picked ? "确认区间后点击「查询」。" : "通过上方搜索，按基金代码或名称查找。"
    : picked < 2 ? "可分次搜索添加，已选基金会保留。" : ready ? "确认共同区间后点击「开始对比」。" : "移除没有共同区间的基金，再继续对比。"

  return (
    <Card className="gap-0 overflow-hidden py-0 shadow-none" aria-busy={busy}>
      <div className="grid min-h-52 md:grid-cols-[1fr_auto]">
        <div className="flex flex-col justify-center px-5 py-7 sm:px-8 sm:py-9">
          <span className="mb-4 grid size-10 place-items-center rounded-xl bg-accent text-primary">
            <Icon aria-hidden="true" className="size-5" />
          </span>
          <h2 className="text-lg font-semibold tracking-tight">{busy ? "正在读取基金数据…" : title}</h2>
          <p className="mt-1.5 text-sm text-muted-foreground">{busy ? "查询结果会在此处展示。" : hint}</p>
        </div>
        <div className="flex flex-wrap content-center gap-2 border-t bg-background px-5 py-4 sm:px-8 md:max-w-sm md:border-t-0 md:border-l">
          {analysis ? (money ? moneyItems : analysisItems).map(([PreviewIcon, label]) => (
            <span key={label} className="inline-flex items-center gap-2 rounded-md border bg-card px-3 py-2 text-sm text-muted-foreground">
              <PreviewIcon aria-hidden="true" className="size-4 text-primary" />{label}
            </span>
          )) : (
            <>
              {[1, 2].map((slot) => (
                <span key={slot} className={`inline-flex items-center gap-2 rounded-md border px-3 py-2 text-sm ${picked >= slot ? "bg-accent text-accent-foreground" : "border-dashed bg-card text-muted-foreground"}`}>
                  {picked >= slot ? <Check aria-hidden="true" className="size-4" /> : <Plus aria-hidden="true" className="size-4" />}
                  {picked >= slot ? `已选基金 ${slot}` : `基金 ${slot}`}
                </span>
              ))}
              {picked > 2 ? <span className="inline-flex items-center gap-1.5 px-1 text-sm text-muted-foreground"><Layers aria-hidden="true" className="size-4" />另有 {picked - 2} 只</span> : null}
            </>
          )}
        </div>
      </div>
    </Card>
  )
}
