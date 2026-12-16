# AGENTS.md — 公募基金数据库与可视化平台

> 本文档为项目级 AI 协作规范。按模块维护，新增规则直接追加到对应章节即可。

---

## 1. 协作与工作流

* **沟通与起手式**：使用中文沟通。开始前先执行 `git status --short`，再阅读 `README.md`、相关模块文档及实际代码（按需查阅 `docs/` 下的 `architecture.md`、`etl.md`、`metrics.md`、`data-sources.md`、`development.md`）。
* **执行原则**：改动前先简述计划，分阶段推进；已授权任务直接执行，遇到阻塞说明具体原因。
* **核查结论与交付**：
  * 用户问一个具体问题时，直接给结论和必要的日期、数量或证据。计算过程和中间产物只在需要复现时保留，默认不另建结果表。
  * 需要把结论落表时，优先更新用户正在核查的原表，保留已有内容。每项用一句短话写明结论和对应日期，例如「分红可解释（日期）」或「分红无法解释复权差异（日期）」。证据不足时标「待核对」。
  * 只有用户明确要求，或任务确实需要独立文件时，才新建表。必须保留的任务明细放在任务产物目录，主表只留阅读和处理所需的信息。
* **代码与测试**：
  * 保持实现轻量、清晰，优先复用现有逻辑；中文注释与 docstring 简洁清晰，统一使用英文半角标点。
  * 测试只覆盖必要的行为边界和回归问题，修改后使用项目 `.venv` 运行相关 `pytest`，并区分说明离线测试与联网验证结果。
* **命令与 Git 规范**：
  * 回复与产物保持简洁，命令尽量一步到位；长任务直接给出可复制的 PowerShell 命令。
  * **仅在用户明确要求时**执行 `git commit` / `git push`，严禁破坏工作区和暂存区已有改动。

---

## 2. 项目架构与环境

**技术栈**：Python 3.14、Tushare、DuckDB、FastAPI；前端使用 React、TypeScript、Vite、Tailwind CSS、shadcn/ui 与 ECharts。AKShare 用于异常净值复核和天天基金分类采集。

**依赖方向**：`frontend -> web_api -> services -> database`，`etl -> api / database`。

| 目录 | 职责 |
| :--- | :--- |
| `api/` | 数据源客户端、字段映射、请求与重试 |
| `etl/` | 名单同步、取数清洗、数据审核、更新与历史修复 |
| `database/` | 表结构、事务写入、Repository 查询 |
| `services/` | 收益、回撤、绩效、同类比较、宽基指数比较 |
| `web_api/` | FastAPI 只读接口和前端构建产物入口 |
| `frontend/` | React 页面、组件与 ECharts 图表 |
| `scripts/` | 命令行入口 |
| `tests/` | 单元测试与回归测试 |

**环境与安全红线**：
* **运行环境**：Windows + PowerShell。统一使用项目的 `.\.venv\Scripts\python.exe`，包括 AKShare 复核和分类采集。依赖由 `requirements.txt` 安装。
* **数据库**：主库为 `data/fund_database.duckdb`（配置见 `database/connection.py`）。写库前停止 FastAPI 查询服务并检查是否有其他更新任务，**同一时间仅允许一个任务写主库**。
* **数据源现状**：iFinD 账号已到期，净值库 `data/ifind_nav.duckdb` 和原分类快照仅作历史归档。日常采集使用 **Tushare + AKShare**，同类排名按天天基金原始类型分组。
* **凭证安全**：禁止直接读取、打印或修改 `.env` 中的真实 Token/凭证；排查问题只输出 HTTP 状态、脱敏错误、条数和日期范围。

---

## 3. 核心业务规则（按模块维护）

### 3.1 数据采集与净值审核
**标准流程**：`Tushare 取数 -> 本地审核 -> 正常数据入库 -> 异常自动查 AKShare -> 核对通过后修正/补齐入库`

* **审核原则**：
  * 筛查命中仅代表“待核对”，必须有证据支持才修改，正常记录保留原值；依据不足、来源冲突或接口失败时保留原数据，记录原因并将状态标为 `partial`。
  * 休市日缺净值属正常；开市日缺失需结合基金成立、到期、终止及实际披露情况判断（日常更新自动补取缺失的 SSE 日历，检查截至 `min(更新截止日, 昨天)`）。
  * 复权涨幅与单位净值涨幅偏离阈值默认为 **2 个百分点**，需结合分红和份额折算判断（真实大涨可能存在）。
* **存储与修复口径**：
  * `fund_nav` 主键为 `(ts_code, nav_date, ann_date)`，查询按净值日取最新公告；金额统一使用 `Decimal`，保证幂等与事务一致。
  * AKShare 核算的复权值需准确标注来源；确认复权断点后，以断点前有效本地复权净值接续受影响区间，直接写入 `fund_nav.adj_nav`。
  * AKShare 补充的全新净值日以净值日作为 `ann_date`（记录在 `nav_audit.filled_dates`）；Tushare 已有行保留原公告日。
* **复核缓存与排除**：
  * 历史筛查自动读取 `data/nav_audit/reviews/` 下的复核 CSV；已核对一致且当前两端净值、日期和公告版本仍匹配的记录自动排除（旧 CSV 缺 `prev_ann_date` 时仅比对已有字段，新清单保存该字段）。
  * 日常审核针对本轮更新窗口及与上一笔净值的衔接，AKShare 失败或依据不足时暂缓该基金从异常日起的写入。

| 核心模块 | 职责 |
| :--- | :--- |
| `etl/nav_quality.py` | 本地历史筛查（排除可解释分红及已核对记录） |
| `etl/nav_review_history.py` | 读取历史复核 CSV，匹配已核实结论 |
| `etl/nav_reconcile.py` | AKShare 区间核对与复权计算 |
| `etl/batch_nav_repair.py` | 按复核结果修复历史跳变或复权空值 |
| `database/nav_corrections.py` | 直接修改原表并备份旧值 |
| `etl/nav_update_audit.py` | 日常更新写入前审核 |
| `etl/update_funds.py` | 更新编排（工作线程取数，主线程审核写库） |

### 3.2 前端页面与 UI 规范（后续可随时补充）
* 风格定位：专业金融看板（参考 Stripe / 晨星）。
* 视觉规范：浅灰底色 + 纯白细边框卡片；金融语义色遵循**红涨绿跌**；数字与净值强制使用等宽字体（`tabular-nums`）。
* 交互规范：顶部搜索区与主操作按钮同行；未选基金时使用引导式空状态，避免大面积空白坐标系。
* 设计要求：前端ui设计不能是简单的文字堆积
<!-- 以后有新的组件、图表或页面规矩，直接往这里追加 -->

---

## 4. 常用命令（PowerShell）

> 在项目根目录执行；更多参数见 `docs/etl.md`。  
> 限速说明：Tushare 工作线程共享请求间隔（默认 `0.15s`，下限 `0.12s`）；AKShare 默认串行，支持 `--workers` 和 `--request-interval`。

```powershell
# 1. 构建并启动前端页面（依赖安装和开发模式见 frontend/README.md）
npm.cmd --prefix frontend run build
.\.venv\Scripts\python.exe -m uvicorn web_api.main:app --host 127.0.0.1 --port 8000

# 2. 同步名单（已有本地快照可加 --from-list）
.\.venv\Scripts\python.exe -m scripts.sync_fund_list

# 3. 日常更新（自动审核并写库；支持 --codes 或 --file 指定批次）
.\.venv\Scripts\python.exe -m scripts.update_database --datasets nav calendar --workers 8
.\.venv\Scripts\python.exe -m scripts.update_database --codes 000001 --datasets nav --workers 4

# 4. 更新宽基指数行情
.\.venv\Scripts\python.exe -m scripts.update_index_prices

# 5. 全库历史筛查
.\.venv\Scripts\python.exe -m scripts.audit_nav

# 6. AKShare 复核并修库（--apply 控制是否写库）
.\.venv\Scripts\python.exe -m scripts.audit_nav --review "data/nav_audit/scans/筛查清单.csv" --workers 8 --request-interval 0.11 --apply

# 7. 直接用已有复核结果入库
.\.venv\Scripts\python.exe -m scripts.repair_nav --review "data/nav_audit/reviews/复核结果.csv" --apply

# 8. 运行核心测试
.\.venv\Scripts\python.exe -m pytest -q tests/test_nav_quality.py tests/test_batch_nav_repair.py tests/test_nav_update_audit.py tests/test_update_funds.py
