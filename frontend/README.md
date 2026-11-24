# 基金研究前端

React、TypeScript 和 Vite 构建页面，使用 Tailwind CSS 和 shadcn/ui 的 Button、Input、Card。ECharts 仅在显示查询结果时加载折线图、坐标轴、图例、悬停提示和缩放组件。

基金分析包含三种净值、累计收益、回撤、宽基对比、七项绩效、阶段/季度/年度涨幅与同类排名，以及概览、分红、基金经理和资产资料。基金对比按共同开市日展示累计收益与绩效对照。数据说明页介绍计算口径与缺失规则。

两页都支持按名称或代码搜索、快捷区间和自定义日期。编辑时保留上次提交的结果，切换导航保留各页的条件和结果。React 前端读取本地 Tushare 库，同类分类使用库中已有的 iFinD 分类快照。

## 导航与页面扩展

导航位于页面左侧, 桌面显示图标与名称, 小于 768px 时收为图标栏, 窄屏可通过悬停提示或辅助技术读取名称。菜单超出视口时独立滚动。

新增页面时在 `src/features/` 下创建页面组件, 再在 `src/navigation.ts` 的 `pages` 中添加 `id`、`label`、`icon` 和 `component`。侧栏、地址锚点和页面容器共用此配置, 无需在布局中追加判断。`id` 应唯一且保持稳定, 页面地址使用 `#id`。页面持续挂载, 切换时保留查询条件、结果和图表; 浏览器前进、后退与刷新均按地址选择页面。

侧栏外观维护在 `src/components/app-sidebar.tsx`, 全局布局维护在 `src/app.tsx`。

## 本地开发

需要项目的 Python 3.14 虚拟环境和 Node.js 24。首次使用时从仓库根目录安装依赖：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r web_api/requirements.txt
npm.cmd --prefix frontend ci
```

在两个 PowerShell 窗口中分别启动：

```powershell
.\.venv\Scripts\python.exe -m uvicorn web_api.main:app --host 127.0.0.1 --port 8000
npm.cmd --prefix frontend run dev
```

用浏览器打开 Vite 显示的地址，通常是 `http://127.0.0.1:5173`。Vite 将 `/api` 代理到 FastAPI。也可先运行 `npm.cmd --prefix frontend run build`，启动 FastAPI 后直接打开 `http://127.0.0.1:8000`。

FastAPI 默认读取 `data/fund_database.duckdb`，可在启动它的 PowerShell 窗口中通过 `DATABASE_PATH` 指定其他库。接口文档位于 `/docs`。更新主库前，请停止查询服务，更新后再启动。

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
