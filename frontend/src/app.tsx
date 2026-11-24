import { useEffect, useState } from "react"
import { AppSidebar } from "@/components/app-sidebar"
import { pages, type Page } from "@/navigation"

function currentPage(): Page {
  return pages.find(({ id }) => `#${id}` === window.location.hash)?.id ?? pages[0].id
}

export function App() {
  const [page, setPage] = useState(currentPage)

  useEffect(() => {
    function navigate() {
      setPage(currentPage())
      window.scrollTo(0, 0)
    }
    window.addEventListener("hashchange", navigate)
    return () => window.removeEventListener("hashchange", navigate)
  }, [])

  return (
    <div className="flex min-h-dvh">
      <a href="#main-content" onClick={(event) => { event.preventDefault(); document.getElementById("main-content")?.focus() }}
        className="sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:not-sr-only focus:rounded-md focus:bg-primary focus:px-4 focus:py-2 focus:text-primary-foreground">跳转到主要内容</a>
      <AppSidebar activePage={page} />
      <main id="main-content" tabIndex={-1} className="min-w-0 flex-1 px-4 pt-7 pb-12 outline-none sm:px-7 sm:pt-9">
        <div className="mx-auto max-w-7xl">
          {pages.map(({ id, component: Component }) => (
            <div key={id} className="space-y-5" hidden={page !== id}><Component /></div>
          ))}
        </div>
      </main>
    </div>
  )
}
