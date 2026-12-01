# 基金研究前端

React、TypeScript 和 Vite 构建页面，使用 Tailwind CSS 和 shadcn/ui 的 Button、Input、Card。ECharts 仅在显示查询结果时加载折线图、坐标轴、图例、悬停提示和缩放组件。

## 启动浏览器界面

以下命令都在**项目根目录** `fund_database` 的 PowerShell 中执行。需要 Python 3.14 虚拟环境 `.venv` 和 Node.js 24。

首次使用时安装依赖：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r web_api/requirements.txt
npm.cmd --prefix frontend ci
```

### 日常使用：一个 PowerShell 窗口

首次启动或修改前端代码后，先构建页面：

```powershell
npm.cmd --prefix frontend run build
```

构建完成后，在同一窗口启动 FastAPI，它会同时提供页面和查询接口：

```powershell
.\.venv\Scripts\python.exe -m uvicorn web_api.main:app --host 127.0.0.1 --port 8000
```

保持窗口运行，用浏览器打开 [http://127.0.0.1:8000/](http://127.0.0.1:8000/)。已有最新构建时，下次直接运行 Uvicorn 命令即可。按 `Ctrl+C` 停止服务。

### 修改前端：两个 PowerShell 窗口

窗口 1 启动查询 API，保持运行：

```powershell
.\.venv\Scripts\python.exe -m uvicorn web_api.main:app --host 127.0.0.1 --port 8000
```

窗口 2 启动 Vite，保持运行：

```powershell
npm.cmd --prefix frontend run dev
```

用浏览器打开 **Vite 在窗口 2 打印的 `Local` 地址**，通常是 [http://127.0.0.1:5173/](http://127.0.0.1:5173/)。保存前端代码后，Vite 会自动更新页面，并把 `/api` 请求转发到窗口 1 的服务。

FastAPI 默认只读查询 `data/fund_database.duckdb`。如需换库，在启动 Uvicorn 的窗口先设置 `$env:DATABASE_PATH = "D:\path\to\fund_database.duckdb"`。更新主库前请先停止查询服务。接口文档可在 [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) 查看。

## 页面功能

基金分析包含三种净值、累计收益、回撤、宽基对比、七项绩效、阶段/季度/年度涨幅与同类排名，以及概览、分红、基金经理和资产资料。基金对比按共同开市日展示累计收益与绩效对照。数据说明页介绍计算口径与缺失规则。

两页都支持按名称或代码搜索、快捷区间和自定义日期。编辑时保留上次提交的结果，切换导航保留各页的条件和结果。React 前端读取本地 Tushare 库，同类排名使用 AKShare 采集的天天基金类型快照。

单基金分析换基金时保留区间选项。快捷区间按新基金的最新净值日重算，自定义日期只调整超出覆盖范围的部分。查询结果的实际净值区间与提交区间不同时会同时标注两者。所选区间无净值时仍显示基金概览、分红、经理和资产资料。

按收益披露的货币基金显示每万份收益和七日年化收益率，含已终止份额的历史记录。按净值披露的货币份额显示净值走势，可参加多基金净值对比。本地没有收益记录的份额可搜索，选中后显示「暂无本地收益数据」。

## 导航与页面扩展

导航位于页面左侧, 桌面显示图标与名称, 小于 768px 时收为图标栏, 窄屏可通过悬停提示或辅助技术读取名称。菜单超出视口时独立滚动。

新增页面时在 `src/features/` 下创建页面组件, 再在 `src/navigation.ts` 的 `pages` 中添加 `id`、`label`、`icon` 和 `component`。侧栏、地址锚点和页面容器共用此配置, 无需在布局中追加判断。`id` 应唯一且保持稳定, 页面地址使用 `#id`。页面持续挂载, 切换时保留查询条件、结果和图表; 浏览器前进、后退与刷新均按地址选择页面。

侧栏外观维护在 `src/components/app-sidebar.tsx`, 全局布局维护在 `src/app.tsx`。

## 离线验证

```powershell
.\.venv\Scripts\python.exe -m pip install -r web_api/requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q tests/test_web_api.py
npm.cmd --prefix frontend run build
```

侧栏浏览器回归使用模拟接口和本机 Microsoft Edge, 不需要后端或真实数据库。首次使用需安装 Playwright:

```powershell
.\.venv\Scripts\python.exe -m pip install playwright
# 先在另一窗口运行 npm.cmd --prefix frontend run dev
.\.venv\Scripts\python.exe frontend/tests/navigation.py
```

检查左侧布局、地址导航、查询结果与图表保留、键盘跳转和窄屏溢出, 截图保存至 `logs/previews/sidebar-*.png`。
