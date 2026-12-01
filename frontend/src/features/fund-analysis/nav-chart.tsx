import { memo, useEffect, useMemo, useRef, useState } from "react"
import { LineChart, type LineSeriesOption } from "echarts/charts"
import {
  DataZoomSliderComponent, GridComponent, LegendPlainComponent, TooltipComponent,
  type DataZoomComponentOption, type GridComponentOption, type LegendComponentOption,
  type TooltipComponentOption,
} from "echarts/components"
import { init, use, type ComposeOption, type EChartsType } from "echarts/core"
import { CanvasRenderer } from "echarts/renderers"
import type { DateRange, FundAnalysis, FundComparison, MoneyYieldPoint } from "@/lib/api"
import { comparisonColors, curveOptions, type Curve } from "./curves"

use([LineChart, CanvasRenderer, DataZoomSliderComponent, GridComponent, LegendPlainComponent, TooltipComponent])

type ChartOption = ComposeOption<
  LineSeriesOption | DataZoomComponentOption | GridComponentOption | LegendComponentOption | TooltipComponentOption
>
type Point = [number, number | null]

function line(name: string, color: string, data: Point[], yAxis: number, percent: boolean, drawdown = false, xAxis = 0): LineSeriesOption {
  const isolated = new Set<number>()
  for (let i = 0; i < data.length; i += 1) {
    if (data[i][1] != null && data[i - 1]?.[1] == null && data[i + 1]?.[1] == null) isolated.add(i)
  }
  return {
    name,
    data,
    color,
    type: "line",
    xAxisIndex: xAxis,
    yAxisIndex: yAxis,
    connectNulls: false,
    showSymbol: isolated.size > 0,
    symbol: isolated.size ? (_, point) => isolated.has(point.dataIndex) ? "circle" : "none" : "circle",
    symbolSize: 5,
    lineStyle: { width: 2, type: name === "累计收益" ? "dashed" : "solid" },
    areaStyle: drawdown ? { color, opacity: 0.12, origin: 0 } : undefined,
    tooltip: {
      valueFormatter(value) {
        const number = Array.isArray(value) ? value.at(-1) : value
        return typeof number !== "number" || !Number.isFinite(number)
          ? "—"
          : percent ? `${(number * 100).toFixed(2)}%` : number.toFixed(4)
      },
    },
  }
}

function chartOptions(range: DateRange, series: LineSeriesOption[], { nav, returns, drawdown }: {
  nav: boolean; returns: boolean; drawdown: boolean
}): ChartOption {
  const min = Date.parse(range.start_date)
  const max = Date.parse(range.end_date)
  const lowerPanel = drawdown && (nav || returns)
  const timeAxis = {
    type: "time" as const,
    min: min === max ? min - 86_400_000 : min,
    max: min === max ? max + 86_400_000 : max,
    axisLabel: { color: "#52637b", hideOverlap: true, formatter: "{yyyy}-{MM}-{dd}" },
    axisLine: { lineStyle: { color: "#dce3eb" } },
  }
  const valueAxis = {
    type: "value" as const,
    scale: true,
    axisLabel: { color: "#52637b" },
    splitLine: { lineStyle: { color: "#edf1f6" } },
  }
  const percentAxis = {
    ...valueAxis,
    axisLabel: { ...valueAxis.axisLabel, formatter: (value: number) => `${+(value * 100).toFixed(2)}%` },
  }
  return {
    useUTC: true,
    animation: false,
    textStyle: { fontFamily: '"Segoe UI", "Microsoft YaHei", sans-serif' },
    legend: { show: false },
    tooltip: {
      trigger: "axis",
      confine: true,
      axisPointer: { type: "line", lineStyle: { color: "#7c8ea5", type: "dashed" } },
      extraCssText: "font-variant-numeric: tabular-nums;",
    },
    axisPointer: { link: [{ xAxisIndex: "all" }] },
    grid: [
      { left: 58, right: nav && returns ? 58 : 22, top: 16, bottom: lowerPanel ? 180 : 51 },
      ...(lowerPanel ? [{ left: 58, right: nav && returns ? 58 : 22, height: 96, bottom: 51 }] : []),
    ],
    xAxis: [
      { ...timeAxis, axisLabel: { ...timeAxis.axisLabel, show: !lowerPanel } },
      ...(lowerPanel ? [{ ...timeAxis, gridIndex: 1 }] : []),
    ],
    yAxis: [
      ...(nav ? [valueAxis] : []),
      ...(returns ? [{ ...percentAxis, position: nav ? "right" as const : "left" as const, splitLine: { show: !nav } }] : []),
      ...(drawdown ? [{ ...percentAxis, gridIndex: Number(lowerPanel), splitNumber: 3, max: 0,
        min: ({ min }: { min: number }) => Math.min(min, -0.01) }] : []),
    ],
    dataZoom: min !== max ? [{
      type: "slider",
      xAxisIndex: lowerPanel ? [0, 1] : [0],
      bottom: 6,
      height: 17,
      filterMode: "none",
      showDetail: false,
      borderColor: "#dce3eb",
      fillerColor: "rgba(35, 79, 210, 0.12)",
    }] : [],
    series,
  }
}

function Chart({ options, series, label, drawdown = false }: {
  options: ChartOption; series: LineSeriesOption[]; label: string; drawdown?: boolean
}) {
  const host = useRef<HTMLDivElement>(null)
  const chart = useRef<EChartsType | null>(null)
  const [selection, setSelection] = useState<{ options: ChartOption; hidden: string[] } | null>(null)
  const hidden = selection?.options === options ? selection.hidden : []

  useEffect(() => {
    const element = host.current!
    const instance = init(element, undefined, { renderer: "canvas" })
    chart.current = instance
    const resize = new ResizeObserver(() => { if (element.clientWidth) instance.resize() })
    resize.observe(element)
    return () => {
      resize.disconnect()
      instance.dispose()
      chart.current = null
    }
  }, [])

  useEffect(() => {
    chart.current?.setOption(options, { notMerge: true })
  }, [options])

  function toggle(name: string) {
    if (!chart.current) return
    chart.current.dispatchAction({ type: "legendToggleSelect", name })
    setSelection({ options, hidden: hidden.includes(name) ? hidden.filter((item) => item !== name) : [...hidden, name] })
  }

  return (
    <>
      <ul className="mt-2 mb-1 flex flex-wrap items-start gap-1.5" aria-label="曲线图例">
        {series.map(({ name, color }) => {
          const key = String(name)
          const visible = !hidden.includes(key)
          return (
            <li key={key} className="min-w-0">
              <button type="button" aria-pressed={visible} onClick={() => toggle(key)} disabled={visible && hidden.length === series.length - 1}
                className={`inline-flex max-w-full items-center gap-1.5 rounded-md border px-2 py-1 text-left text-xs focus-visible:outline-2 focus-visible:outline-ring disabled:cursor-default ${visible ? "bg-background text-foreground hover:border-primary/35" : "border-transparent text-muted-foreground line-through hover:bg-muted"}`}>
                <span className="h-0.5 w-3 shrink-0" style={{ backgroundColor: String(color) }} aria-hidden="true" />
                <span className="break-words">{name}</span>
              </button>
            </li>
          )
        })}
      </ul>
      <div ref={host} role="img" aria-label={label}
        className={drawdown ? "h-[345px] w-full sm:h-[405px]" : "h-[270px] w-full sm:h-[325px]"} />
    </>
  )
}

export default memo(function NavChart({ result, range, curves }: { result: FundAnalysis; range: DateRange; curves: Curve[] }) {
  const chart = useMemo(() => {
    const navCurves = curveOptions.filter(([key]) => key !== "drawdown" && key !== "cumulative_return" && curves.includes(key))
    const nav = navCurves.length > 0
    const returns = result.performance.length > 0 && (curves.includes("cumulative_return") || result.benchmarks.length > 0 || Object.keys(result.benchmark_errors).length > 0)
    const drawdown = result.performance.length > 0 && curves.includes("drawdown")
    const series = navCurves.map(([key, label, color]) => {
      if (key === "drawdown" || key === "cumulative_return") return null
      const points = new Map(result.nav.map((point) => [Date.parse(point.nav_date), point[key]]))
      for (const point of result.performance) {
        const date = Date.parse(point.nav_date)
        if (!points.has(date)) points.set(date, null)
      }
      return line(label, color, Array.from(points).sort(([a], [b]) => a - b), 0, false)
    }).filter((item) => item !== null)
    if (returns) {
      series.push(line("累计收益", "#94611e", result.performance.map((point) => [Date.parse(point.nav_date), point.cumulative_return]), Number(nav), true))
      result.benchmarks.forEach((benchmark, index) => {
        series.push(line(benchmark.name, comparisonColors[(index + 2) % comparisonColors.length],
          benchmark.points.map((point) => [Date.parse(point.nav_date), point.cumulative_return]), Number(nav), true))
      })
    }
    if (drawdown) series.push(line("回撤", "#13704e", result.performance.map((point) => [Date.parse(point.nav_date), point.drawdown]),
      Number(nav) + Number(returns), true, true, Number(nav || returns)))
    return { series, lowerPanel: drawdown && (nav || returns), options: chartOptions(range, series, { nav, returns, drawdown }) }
  }, [result, range, curves])
  if (!chart.series.length) return <p className="mt-3 text-sm text-muted-foreground">所选曲线在此区间内暂无可展示数据。</p>
  return <Chart options={chart.options} series={chart.series} label="基金净值与收益走势" drawdown={chart.lowerPanel} />
})

export function MoneyYieldChart({ points, range }: { points: MoneyYieldPoint[]; range: DateRange }) {
  const { options, series } = useMemo(() => {
    const income = points.some((point) => point.income_per_10000 != null)
    const annualized = points.some((point) => point.annualized_7d != null)
    const series: LineSeriesOption[] = []
    if (income) series.push(line("每万份收益（元）", "#254fd2",
      points.map((point) => [Date.parse(point.yield_date), point.income_per_10000]), 0, false))
    if (annualized) series.push(line("七日年化收益率", "#94611e",
      points.map((point) => [Date.parse(point.yield_date), point.annualized_7d]), Number(income), true))
    return { series, options: chartOptions(range, series, { nav: income, returns: annualized, drawdown: false }) }
  }, [points, range])
  return <Chart options={options} series={series} label="货币基金每万份收益与七日年化收益率走势" />
}

export function ComparisonChart({ result }: { result: FundComparison }) {
  const { series, options } = useMemo(() => {
    const dates = result.dates.map((date) => Date.parse(date))
    const series = result.funds.map((fund, index) => line(`${fund.code} ${fund.name}`,
      comparisonColors[index % comparisonColors.length],
      result.returns[fund.code].map((value, i) => [dates[i], value]), 0, true))
    return { series, options: chartOptions(result.actual_range, series, { nav: false, returns: true, drawdown: false }) }
  }, [result])
  return <Chart options={options} series={series} label="多基金累计收益对比图" />
}
