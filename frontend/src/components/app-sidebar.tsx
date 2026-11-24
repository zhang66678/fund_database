import { ChartNoAxesCombined, Database } from "lucide-react"
import { Button } from "@/components/ui/button"
import { pages, type Page } from "@/navigation"

export function AppSidebar({ activePage }: { activePage: Page }) {
  return (
    <aside aria-label="工作台侧栏" className="sticky top-0 flex h-dvh w-16 shrink-0 flex-col border-r bg-card md:w-56">
      <a href="#analysis" title="公募基金研究" className="flex min-h-20 shrink-0 items-center justify-center gap-3 px-3 focus-visible:outline-2 focus-visible:-outline-offset-4 focus-visible:outline-ring md:justify-start md:px-5">
        <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-primary text-primary-foreground">
          <ChartNoAxesCombined className="size-5" aria-hidden="true" />
        </span>
        <span className="sr-only text-sm font-semibold tracking-tight md:not-sr-only">公募基金研究</span>
      </a>
      <nav aria-label="主导航" className="min-h-0 flex-1 overflow-y-auto px-2 py-4 md:px-3">
        <p className="mb-3 hidden px-3 text-xs font-medium text-muted-foreground md:block">研究工作台</p>
        <ul className="space-y-1.5">
          {pages.map(({ id, label, icon: Icon }) => (
            <li key={id}>
              <Button asChild variant="ghost" className={`h-11 w-full justify-center px-0 motion-reduce:transition-none md:justify-start md:px-3 ${activePage === id ? "bg-accent text-accent-foreground hover:bg-accent" : "text-muted-foreground hover:text-foreground"}`}>
                <a href={`#${id}`} title={label} aria-current={activePage === id ? "page" : undefined}>
                  <Icon aria-hidden="true" className="size-4.5" />
                  <span className="sr-only md:not-sr-only">{label}</span>
                </a>
              </Button>
            </li>
          ))}
        </ul>
      </nav>
      <div className="shrink-0 border-t p-3 md:p-4">
        <div title="Tushare 本地数据" className="flex items-center justify-center gap-2.5 text-muted-foreground md:justify-start">
          <Database aria-hidden="true" className="size-4 shrink-0" />
          <span className="sr-only text-xs md:not-sr-only">Tushare 本地数据</span>
        </div>
      </div>
    </aside>
  )
}
