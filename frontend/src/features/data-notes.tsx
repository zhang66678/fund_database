import { ArrowDown, ArrowRight, CalendarDays, ChartNoAxesCombined, ChevronDown, Database } from "lucide-react"
import { Card, CardContent } from "@/components/ui/card"

const flow = [
  [Database, "取最新公告", "按净值日选取最新公告版本，保留单位、累计和复权净值。"],
  [CalendarDays, "对齐开市日", "派生指标使用 SSE 开市日。多基金取共同净值覆盖区间。"],
  [ChartNoAxesCombined, "计算表现", "以首个开市日的复权净值为基期，计算收益、回撤和绩效。"],
] as const

const rules = [
  ["区间与缺失值", [
    ["快捷区间", "以基金最新净值日为末日，多基金使用共同覆盖末日。"],
    ["净值与累计收益", "三种净值保留原始量级。累计收益和多基金对比均从基期的 0% 开始，缺失开市日保留断点。"],
    ["回撤", "以区间内已观测峰值为基准，曲线用负百分比展示。绩效表中的最大回撤显示损失幅度。"],
  ]],
  ["宽基指数", [
    ["覆盖指数", "沪深300、中证500、中证1000、上证50和创业板指。"],
    ["共同基期", "使用 Tushare 本地收盘价，与基金在同一开市日开始计算价格指数累计涨跌幅。"],
    ["缺失处理", "基期缺失时跳过该指数，内部缺失保留断点，末段不足时标注实际截止日。"],
  ]],
  ["绩效与同类比较", [
    ["七项绩效", "年化收益、年化波动、最大回撤、夏普比率、年化下行风险、索提诺比率和卡玛比率。首末开市日缺失或缺失超过 1% 时，整组指标无法计算。日收益样本只纳入净值均有效的相邻开市日。"],
    ["固定周期涨幅", "以最新净值日为截止日，独立于走势区间。按 AKShare 采集的天天基金类型分组，在相同起止日比较 Tushare 复权净值。"],
    ["排名样本", "至少两只有效样本才提供同类平均和排名，至少四只才提供四分位。"],
  ]],
  ["基金资料", [
    ["基础资料", "展示本地当前披露，未提供字段标记缺失。"],
    ["分红与经理", "分红保留各公告或方案版本，经理按任职日期倒序展示。"],
    ["资产信息", "展示最新本地披露的数值。资料不受净值查询区间限制。"],
  ]],
] as const

export function DataNotes() {
  return (
    <>
      <h1 className="text-[1.75rem] leading-tight font-semibold tracking-tight sm:text-[2rem]">数据说明</h1>
      <Card className="gap-0 py-0 shadow-none">
        <CardContent className="px-4 py-5 sm:px-6">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-lg font-semibold tracking-tight">数据范围与净值</h2>
            <span className="inline-flex items-center gap-1.5 rounded-md bg-accent px-2.5 py-1 text-xs text-accent-foreground">
              <Database aria-hidden="true" className="size-3.5" />Tushare 本地 DuckDB
            </span>
          </div>
          <ol className="grid gap-6 md:grid-cols-3" aria-label="净值计算流程">
            {flow.map(([Icon, label, description], index) => (
              <li key={label} className="relative flex items-start gap-3 rounded-lg border bg-background px-3.5 py-4 sm:px-4">
                <span className="grid size-9 shrink-0 place-items-center rounded-md border bg-card text-primary">
                  <Icon aria-hidden="true" className="size-4.5" />
                </span>
                <div>
                  <h3 className="text-sm font-semibold">{label}</h3>
                  <p className="mt-1 text-xs leading-relaxed text-muted-foreground">{description}</p>
                </div>
                {index < flow.length - 1 ? (
                  <>
                    <ArrowRight aria-hidden="true" className="absolute top-1/2 -right-5 hidden size-3.5 -translate-y-1/2 text-primary md:block" />
                    <ArrowDown aria-hidden="true" className="absolute -bottom-5 left-1/2 size-3.5 -translate-x-1/2 text-primary md:hidden" />
                  </>
                ) : null}
              </li>
            ))}
          </ol>
        </CardContent>
      </Card>
      <Card className="gap-0 py-0 shadow-none">
        <CardContent className="px-4 py-4 sm:px-6">
          <h2 className="mb-2 text-base font-semibold">计算与展示口径</h2>
          <div className="divide-y">
            {rules.map(([title, facts], index) => (
              <details key={title} className="group" open={index === 0}>
                <summary className="flex cursor-pointer list-none items-center justify-between gap-2 rounded-md py-3.5 text-sm font-medium hover:text-primary focus-visible:outline-2 focus-visible:outline-ring">
                  {title}<ChevronDown aria-hidden="true" className="size-4 text-muted-foreground group-open:rotate-180" />
                </summary>
                <dl className="mb-3 divide-y rounded-md border bg-background text-sm">
                  {facts.map(([label, description]) => (
                    <div key={label} className="grid gap-1 px-3.5 py-2.5 sm:grid-cols-[7rem_1fr] sm:gap-3">
                      <dt className="font-medium">{label}</dt>
                      <dd className="leading-relaxed text-muted-foreground">{description}</dd>
                    </div>
                  ))}
                </dl>
              </details>
            ))}
          </div>
        </CardContent>
      </Card>
    </>
  )
}
