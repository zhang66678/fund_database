import type { Metrics } from "./api"

export const metricsFields = [
  ["annual_return", "年化收益", true, true],
  ["annual_volatility", "年化波动", true, false],
  ["max_drawdown", "最大回撤", true, false],
  ["sharpe_ratio", "夏普比率", false, true],
  ["annual_downside_risk", "年化下行风险", true, false],
  ["sortino_ratio", "索提诺比率", false, true],
  ["calmar_ratio", "卡玛比率", false, true],
] as const satisfies ReadonlyArray<readonly [keyof Metrics["metrics"], string, boolean, boolean]>

export const percent = new Intl.NumberFormat("zh-CN", { style: "percent", minimumFractionDigits: 2, maximumFractionDigits: 2 })
export const signedPercent = new Intl.NumberFormat("zh-CN", { style: "percent", minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: "exceptZero" })
export const ratio = new Intl.NumberFormat("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
export function direction(value: number | null | undefined) {
  return value && value > 0 ? "text-gain" : value && value < 0 ? "text-loss" : ""
}
