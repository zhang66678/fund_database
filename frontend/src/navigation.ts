import { GitCompareArrows, LibraryBig, TrendingUp } from "lucide-react"
import { DataNotes } from "@/features/data-notes"
import { FundAnalysisPage } from "@/features/fund-analysis/page"
import { FundComparisonPage } from "@/features/fund-comparison/page"

export const pages = [
  { id: "analysis", label: "基金分析", icon: TrendingUp, component: FundAnalysisPage },
  { id: "comparison", label: "基金对比", icon: GitCompareArrows, component: FundComparisonPage },
  { id: "data", label: "数据说明", icon: LibraryBig, component: DataNotes },
] as const

export type Page = typeof pages[number]["id"]
