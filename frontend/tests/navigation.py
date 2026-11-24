"""使用模拟接口离线检查侧栏和单基金查询, 运行前启动 Vite."""

import sys
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


def check_navigation(url):
    fund = {"code": "000001.OF", "name": "导航测试基金"}
    dates = {"start_date": "2024-01-02", "end_date": "2024-01-03"}
    responses = {
        "/api/v1/benchmarks": [],
        "/api/v1/funds/000001.OF/coverage": {"start_date": "2020-01-01", "end_date": dates["end_date"]},
        "/api/v1/funds/000002.OF/coverage": {"start_date": "2020-06-01", "end_date": "2024-06-04"},
        "/api/v1/funds/000001.OF/analysis": {
            "fund": fund, "actual_range": dates,
            "nav": [{"nav_date": date, "unit_nav": value, "accum_nav": value, "adj_nav": value}
                    for date, value in zip(dates.values(), [1, 1.01])],
            "performance": [{"nav_date": date, "cumulative_return": value, "drawdown": 0}
                            for date, value in zip(dates.values(), [0, 0.01])],
            "performance_error": None, "metrics": None, "metrics_error": None,
            "benchmarks": [], "benchmark_errors": {},
            "details": {"basic": None, "asset": None, "dividends": [], "managers": [], "errors": {}},
            "peer_returns": None, "peer_error": None,
        },
    }
    responses["/api/v1/funds/000002.OF/analysis"] = {
        **responses["/api/v1/funds/000001.OF/analysis"],
        "fund": {"code": "000002.OF", "name": "资料测试基金"},
        "actual_range": None, "nav": [], "performance": [],
        "details": {"basic": {"found_date": "2019-01-01"}, "asset": None,
                    "dividends": [], "managers": [], "errors": {}},
    }
    screenshots = Path(__file__).resolve().parents[2] / "logs" / "previews"
    screenshots.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 1000}, device_scale_factor=1)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.route("**/api/**", lambda route: route.fulfill(
                status=200 if urlsplit(route.request.url).path in responses else 404,
                json=responses.get(urlsplit(route.request.url).path, {"detail": "未配置的测试接口"}),
            ))
            page.goto(url)
            page.wait_for_load_state("networkidle")
            navigation = page.get_by_role("navigation", name="主导航")
            main = page.get_by_role("main")

            def active(label):
                expect(main.get_by_role("heading", name=label, exact=True, level=1)).to_be_visible()
                expect(navigation.locator('[aria-current="page"]')).to_have_count(1)
                expect(navigation.get_by_role("link", name=label)).to_have_attribute("aria-current", "page")

            active("基金分析")
            sidebar = page.get_by_role("complementary", name="工作台侧栏")
            assert sidebar.bounding_box()["width"] == 224
            assert main.bounding_box()["x"] >= sidebar.bounding_box()["width"]
            main.get_by_role("searchbox").fill("000001")
            main.get_by_role("button", name="使用代码", exact=True).click()
            main.get_by_role("button", name="查询", exact=True).click()
            expect(main.locator("canvas")).to_be_visible()
            expect(main.get_by_text("已提交区间 2023-01-03 至 2024-01-03")).to_be_visible()
            expect(main.get_by_text("实际净值区间 2024-01-02 至 2024-01-03")).to_be_visible()
            canvas = main.locator("canvas").element_handle()
            navigation.get_by_role("link", name="基金对比").click()
            active("基金对比")
            main.get_by_role("searchbox").fill("对比条件")
            page.get_by_role("link", name="跳转到主要内容").focus()
            page.keyboard.press("Enter")
            active("基金对比")
            expect(main).to_be_focused()
            expect(page).to_have_url(f"{url}#comparison")
            navigation.get_by_role("link", name="数据说明").click()
            active("数据说明")
            page.go_back()
            active("基金对比")
            expect(main.get_by_role("searchbox")).to_have_value("对比条件")
            page.go_back()
            active("基金分析")
            expect(main.get_by_role("searchbox")).to_have_value("000001")
            expect(main.locator("canvas")).to_be_visible()
            assert main.locator("canvas").evaluate("(element, original) => element === original", canvas)
            page.mouse.move(1000, 20)
            page.screenshot(path=str(screenshots / "sidebar-desktop.png"), full_page=True, animations="disabled")
            for width in (768, 390, 320):
                page.set_viewport_size({"width": width, "height": 844})
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (width, "查询结果")
            page.go_forward()
            active("基金对比")
            page.reload()
            active("基金对比")
            page.goto(f"{url}#unknown")
            active("基金分析")

            for width in (768, 390, 320):
                page.set_viewport_size({"width": width, "height": 844})
                assert sidebar.bounding_box()["width"] == (224 if width >= 768 else 64)
                for label in ("基金分析", "基金对比", "数据说明"):
                    navigation.get_by_role("link", name=label).click()
                    active(label)
                    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (width, label)
                page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                assert abs(sidebar.bounding_box()["y"]) < 1
            page.evaluate("window.scrollTo(0, 0)")
            page.screenshot(path=str(screenshots / "sidebar-mobile.png"), full_page=True, animations="disabled")

            page.set_viewport_size({"width": 1440, "height": 1000})
            navigation.get_by_role("link", name="基金分析").click()
            active("基金分析")

            def select_fund(code):
                main.get_by_role("searchbox").fill(code)
                main.get_by_role("button", name="使用代码", exact=True).click()

            dates_form = main.locator("#analysis-query")
            preset = dates_form.get_by_label("查询区间")
            start = dates_form.get_by_label("开始日期")
            end = dates_form.get_by_label("结束日期")
            select_fund("000001")
            preset.select_option("近3年")
            select_fund("000002")
            expect(preset).to_have_value("近3年")
            expect(start).to_have_value("2021-06-04")
            expect(end).to_have_value("2024-06-04")

            start.fill("2024-03-01")
            end.fill("2024-03-02")
            main.get_by_role("button", name="查询", exact=True).click()
            expect(main.get_by_text("所选区间暂无净值。可调整日期查看走势。")).to_be_visible()
            expect(main.get_by_text("已提交区间 2024-03-01 至 2024-03-02")).to_be_visible()
            expect(main.get_by_text("2019-01-01", exact=True)).to_be_visible()
            for label in ("基金概览", "分红记录", "基金经理", "资产信息"):
                expect(main.get_by_role("heading", name=label, exact=True)).to_be_visible()
            expect(main.locator("canvas")).to_have_count(0)

            start.fill("2023-09-01")
            select_fund("000001")
            expect(preset).to_have_value("自定义")
            expect(start).to_have_value("2023-09-01")
            expect(end).to_have_value("2024-01-03")
            expect(main.get_by_text("已提交区间 2024-03-01 至 2024-03-02")).to_be_visible()
            assert not errors, errors
            print("PASS: 导航与查询状态, 窄屏布局, 换基金日期, 区间展示和无净值资料")
        finally:
            browser.close()


if __name__ == "__main__":
    check_navigation(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173/")
