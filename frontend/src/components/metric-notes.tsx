import type { Metrics } from "@/lib/api"
import { percent } from "@/lib/metrics"

export function MetricNotes({ metrics }: { metrics: Metrics }) {
  return (
    <ul className="space-y-1 text-xs leading-relaxed text-muted-foreground">
      <li>实际区间 {metrics.start_date} 至 {metrics.end_date}，有效复权净值 {metrics.nav_count} 条，排除非开市日披露 {metrics.excluded_non_trading_rows} 条。</li>
      <li>缺失开市日 {metrics.missing_count}/{metrics.expected_nav_count}（{percent.format(metrics.missing_rate)}），使用 {metrics.return_count} 组相邻开市日收益。</li>
      <li>年化系数 {metrics.periods_per_year}，无风险利率 {percent.format(metrics.risk_free_rate)}，目标收益率 {percent.format(metrics.target_return)}。</li>
    </ul>
  )
}
