import type { ReactNode } from "react"
import { Banknote, ChevronDown, Landmark, ScrollText, UsersRound, type LucideIcon } from "lucide-react"
import { Card, CardContent } from "@/components/ui/card"
import type { FundDetails } from "@/lib/api"
import { ratio } from "@/lib/metrics"

const cash = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 10 })
const shares = new Intl.NumberFormat("zh-CN", { minimumFractionDigits: 4, maximumFractionDigits: 10, useGrouping: false })

function Panel({ title, icon: Icon, error, children }: { title: string; icon: LucideIcon; error?: string; children: ReactNode }) {
  return (
    <Card className="min-w-0 gap-0 py-0 shadow-none">
      <CardContent className="px-4 py-4 sm:px-5">
        <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold">
          <span className="grid size-7 place-items-center rounded-md bg-accent text-primary">
            <Icon className="size-4" aria-hidden="true" />
          </span>
          {title}
        </h3>
        {error ? <p className="text-sm text-destructive">{error}</p> : children}
      </CardContent>
    </Card>
  )
}

function DisclosureRow({ label, value, children }: { label: string; value?: string; children: ReactNode }) {
  return (
    <details className="group border-b last:border-b-0">
      <summary className="flex cursor-pointer list-none items-center justify-between gap-2 py-2.5 text-sm focus-visible:outline-2 focus-visible:outline-ring">
        <span className="min-w-0 break-words font-medium">{label}</span>
        <span className="flex shrink-0 items-center gap-2 text-xs text-muted-foreground">
          {value}<ChevronDown className="size-3.5 group-open:rotate-180" aria-hidden="true" />
        </span>
      </summary>
      <div className="mb-2 rounded-md bg-background px-3 py-2.5 text-xs leading-relaxed text-muted-foreground">{children}</div>
    </details>
  )
}

function Facts({ values }: { values: ReadonlyArray<readonly [string, string]> }) {
  return (
    <dl className="space-y-1.5">
      {values.map(([label, value]) => (
        <div key={label} className="flex items-baseline justify-between gap-2">
          <dt>{label}</dt><dd className="text-right font-medium text-foreground">{value}</dd>
        </div>
      ))}
    </dl>
  )
}

function Dividends({ details }: { details: FundDetails }) {
  return (
    <Panel title="分红记录" icon={Banknote} error={details.errors.dividends}>
      {details.dividends.length ? (
        <>
          <p className="text-xs text-muted-foreground">按除息日或折算日倒序 · 保留分红公告版本</p>
          <div className="mt-1 max-h-72 overflow-auto">
            {details.dividends.map((record, index) => record.split_ratio != null ? (
              <div key={`split-${record.split_date}`} className="flex flex-wrap items-baseline justify-between gap-x-2 gap-y-1 border-b py-2.5 last:border-b-0">
                <span className="text-sm font-medium tabular-nums">{record.split_date}</span>
                <span className="text-xs text-muted-foreground">
                  每份基金份额折算为 <span className="font-semibold text-foreground tabular-nums">{shares.format(record.split_ratio)}</span> 份
                </span>
              </div>
            ) : (
              <DisclosureRow key={index} label={record.ex_date ?? "除息日未提供"}
                value={record.div_cash == null ? "金额未提供" : `${cash.format(record.div_cash)} 元/份`}>
                <Facts values={[
                  ["方案进度", record.div_proc ?? "未提供"], ["公告日期", record.ann_date ?? "未提供"],
                  ["权益登记日", record.record_date ?? "未提供"], ["派息日", record.pay_date ?? "未提供"],
                ]} />
              </DisclosureRow>
            ))}
          </div>
        </>
      ) : <p className="py-2 text-sm text-muted-foreground">本地暂无分红记录。</p>}
    </Panel>
  )
}

export function FundOverview({ details }: { details: FundDetails }) {
  const { basic, errors } = details
  return (
    <Panel title="基金概览" icon={ScrollText} error={errors.basic}>
      <dl className="grid grid-cols-2 gap-x-3 gap-y-2.5">
        {([["成立日期", basic?.found_date], ["投资类型", basic?.fund_type], ["业绩比较基准", basic?.benchmark]] as const).map(([label, value]) => (
          <div key={label} className="min-w-0 last:col-span-2 last:border-t last:pt-2.5">
            <dt className="text-xs text-muted-foreground">{label}</dt>
            <dd className="mt-1 break-words text-sm font-medium">{value ?? "未提供"}</dd>
          </div>
        ))}
      </dl>
    </Panel>
  )
}

export function FundDisclosures({ details }: { details: FundDetails }) {
  const { asset, errors } = details
  return (
    <section aria-label="基金资料" className="space-y-3">
      <h2 className="text-lg font-semibold tracking-tight">基金资料</h2>
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        <Dividends details={details} />
        <Panel title="基金经理" icon={UsersRound} error={errors.managers}>
          {details.managers.length ? (
            <div className="max-h-72 overflow-auto">
              {details.managers.map((manager, index) => (
                <DisclosureRow key={index} label={manager.name ?? "姓名未提供"} value={`任职 ${manager.begin_date ?? "未提供"}`}>
                  <Facts values={[
                    ["离任", manager.end_date ?? "未提供"], ["学历", manager.edu ?? "未提供"], ["公告", manager.ann_date ?? "未提供"],
                  ]} />
                  <p className="mt-2 whitespace-pre-wrap break-words">{manager.resume ?? "暂无简历。"}</p>
                </DisclosureRow>
              ))}
            </div>
          ) : <p className="py-2 text-sm text-muted-foreground">本地暂无基金经理资料。</p>}
        </Panel>
        <Panel title="资产信息" icon={Landmark} error={errors.asset}>
          {asset ? (
            <>
              <p className="text-xs text-muted-foreground">资产日期 {asset.nav_date ?? "未提供"} · 公告 {asset.ann_date ?? "未提供"}</p>
              <dl className="mt-3 grid grid-cols-2 divide-x rounded-md border bg-background">
                {([["资产净值", asset.net_asset], ["合计资产净值", asset.total_netasset]] as const).map(([label, value]) => (
                  <div key={label} className="min-w-0 px-2.5 py-2">
                    <dt className="text-xs text-muted-foreground">{label}</dt>
                    <dd className="mt-1 break-words text-base font-semibold">{value == null ? "未提供" : ratio.format(value)}</dd>
                  </div>
                ))}
              </dl>
              <p className="mt-3 text-xs text-muted-foreground">金额按源数据原值展示，单位及合计范围未确认。</p>
            </>
          ) : <p className="py-2 text-sm text-muted-foreground">本地暂无资产资料。</p>}
        </Panel>
      </div>
    </section>
  )
}
