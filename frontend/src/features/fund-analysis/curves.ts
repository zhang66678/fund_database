export const curveOptions = [
  ["unit_nav", "单位净值", "#234fd2"],
  ["accum_nav", "累计净值", "#087c83"],
  ["adj_nav", "复权单位净值", "#7145b2"],
  ["cumulative_return", "累计收益", "#94611e"],
  ["drawdown", "回撤", "#13704e"],
] as const

export type Curve = typeof curveOptions[number][0]
export const defaultCurves: Curve[] = ["unit_nav", "cumulative_return", "drawdown"]
export const comparisonColors = ["#234fd2", "#087c83", "#7145b2", "#b86816", "#a6306f", "#13704e", "#0070a2"]
