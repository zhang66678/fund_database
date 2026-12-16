# 数据更新指南

在项目根目录的 PowerShell 中运行以下命令. **写入主库前先停止 FastAPI, 同一时间只运行一个更新任务.** 默认数据库为 `data/fund_database.duckdb`.

数据源配置见 [数据源](data-sources.md), 表结构与写入规则见 [数据库说明](../database/README.md).

## 日常同步入库

日常维护按顺序执行两步: **同步公共名单, 再更新所需数据.**

### 1. 同步公共名单

```powershell
# 获取最新名单, 添加新基金, 更新已有基金的基础资料和状态
.\.venv\Scripts\python.exe -m scripts.sync_fund_list
```

**今天已下载过名单**, 第一步可替换为:

```powershell
.\.venv\Scripts\python.exe -m scripts.sync_fund_list --from-list
```

`--from-list` 默认取最新完整快照, 也可在后面指定目录, 如 `data/fund_list/20261103_091133`.

名单同步直接复用名单中的基础字段, 无需逐只请求接口:

| 名单变化 | 数据库处理 |
| --- | --- |
| 新增基金 | 写入基础资料, 纳入后续数据更新 |
| 已有资料或状态变化, 如 L 转 D | 更新基础资料, 保留历史数据 |
| 基金从名单中消失 | 保留原记录, 在摘要的 `missing_from_snapshot` 中列出 |
| 非六位代码, 名称缺失, 成立日期无效 | 跳过该记录, 在 `skipped_records` 中列出原因; 已有资料保持原样 |

同步覆盖 L(存续), D(终止), I(发行) 三种状态, 入库代码格式为六位数字加 `.OF`. 名单同步只写基础资料; 净值等数据和天天基金分类分别由对应命令更新.

### 2. 更新数据

```powershell
# Tushare: 更新全库净值和 SSE 日历, 使用 8 并发
.\.venv\Scripts\python.exe -m scripts.update_database --datasets nav calendar --workers 8
```

已有净值的基金按本地最新日期增量更新, 尚无净值的新基金从成立日回填. 首次全库回填通常比日常更新耗时更长.

可用 `--codes`, `--file` 或 `--nav-state` 缩小范围. 请求速度和增量区间参数见下文.

## 按需更新其他数据

### 分红, 经理和资产

这些资料可按需要更新, 例如每周运行一次:

```powershell
.\.venv\Scripts\python.exe -m scripts.update_database --datasets dividend manager asset --workers 8
```

已同步名单时, 基础资料已刷新. 单独刷新基础资料可使用 `--datasets basic`.

### 天天基金分类

页面同类排名使用 `fund_category` 中来源为 `akshare_eastmoney` 的分类. 项目 `.venv` 中的 AKShare 通过 `fund_name_em()` 一次获取名单, 按六位代码匹配本地场外份额. 写库前请停止 FastAPI 和其他更新任务:

```powershell
# 更新全部已入库基金的分类
.\.venv\Scripts\python.exe -m scripts.update_fund_categories

# 只更新指定基金, 适合补充新基金分类
.\.venv\Scripts\python.exe -m scripts.update_fund_categories --codes 000001 000003
```

添加 `--snapshot-only` 时仅保存快照. `--run-dir` 可指定尚未存在的输出目录. 已有 `code,category` 两列的完整天天基金名单可用 `--from-list 路径 --snapshot-date YYYY-MM-DD` 导入.

分组保留天天基金原始类型标签. 每只基金使用该来源最新快照, 同日重跑更新同日记录. 名单未覆盖或类型缺失的基金保留空分组, 只算自身涨幅. 原 iFinD 分类仅作历史归档.

### 宽基指数行情

基金分析图表中的宽基对比需要单独采集指数行情. 停止 FastAPI 后运行:

```powershell
# 首次回填全部五个指数; 后续同一命令按各指数最新日期增量更新
.\.venv\Scripts\python.exe -m scripts.update_index_prices

# 只更新沪深300和中证500
.\.venv\Scripts\python.exe -m scripts.update_index_prices --codes 000300.SH 000905.SH
```

默认从 1990-01-01 查询, 实际历史以接口返回为准. 支持 `--start-date YYYY-MM-DD`, `--end-date YYYY-MM-DD`, `--full-history` 和 `--database`. 增量覆盖各指数最后数据日及之前六个自然日, 更早修订需加 `--full-history`.

每五年一段请求, 单个指数全部获取成功后才提交. 某指数失败保留原数据并继续其他指数, 摘要标记 `partial`. 此命令不下载基金数据, `update_database` 也不会自动更新指数. 字段和账号权限见 [数据源](data-sources.md#index_daily).

## 指定范围与参数

### 更新哪些基金

`update_database` 默认处理全部已入库基金. `--codes` 和 `--file` 二选一, 可搭配 `--datasets` 等参数:

```powershell
# 指定基金, 六位代码会自动补 .OF
.\.venv\Scripts\python.exe -m scripts.update_database --codes 000001 040001.OF --datasets nav --workers 8

# 指定批次, CSV 只需包含 ts_code 列
.\.venv\Scripts\python.exe -m scripts.update_database --file data/fund_batches/batch_001.csv --datasets nav --workers 8
```

指定代码必须已入库. 净值筛选还可使用 `--nav-state existing`(已有净值) 或 `--nav-state missing`(尚无净值), 默认 `all`. 终止基金仍在更新范围内.

### 更新哪些数据

| `--datasets` 值 | 内容 | 获取范围 |
| --- | --- | --- |
| `basic` | 基础资料 | 每次获取最新资料 |
| `nav` | 普通基金净值, 货币基金收益 | 分别按最后净值日或收益日增量更新 |
| `money` | 仅货币基金的每万份收益、七日年化收益率 | 首次回填历史, 后续按收益日增量写入 |
| `dividend` | 分红披露 | 首次取全历史, 后续从各基金上次检查日期按公告日回看 |
| `manager` | 经理任职历史 | 多基金分批取全部任职记录, 包含旧公告补填的离任日期 |
| `asset` | 资产净值与合计资产净值 | 按资产表自己的末日增量更新 |
| `calendar` | SSE 交易日历 | 按日历末日增量更新, 每轮只处理一次 |

省略 `--datasets` 会更新全部数据. `nav` 与 `money` 同时指定时, 每只货币基金只取一次收益.

分红首次成功更新后记录检查截止日, 即使基金无分红也记录. 后续大批量更新按公告日共享取数, 默认回看 7 个自然日. 审核和写库成功才推进检查截止日. 当逐只查询更省请求时, 直接取所选基金的完整分红历史.

分红检查截止日每成功处理 100 只基金保存一次, 正常收尾时保存余量. 首次补分红历史时可单独选 `--datasets dividend`, 并用 `--akshare-workers 0` 暂缓异常复核, 结束后按待复核清单重跑.

基金经理每批最多查询 100 只基金. 资产继续使用资产表自己的最后净值日, 默认回看 7 个自然日. 没有资产记录的基金从成立日取数.

### 货币基金收益

Tushare `fund_nav` 未提供每万份收益及七日年化收益率. 货币基金的两项指标直接由 AKShare 按同一份额采集天天基金的历史披露, 存在 `fund_money_yield`. 每万份收益的单位为元, 七日年化以小数存储、以百分数展示. 按披露日期保留周末和节假日记录, 一项接口失败时保留另一项有效结果及本地已有值. 单独运行 `money` 不需要 Tushare Token:

```powershell
.\.venv\Scripts\python.exe -m scripts.update_database --datasets money --workers 6
```

可加 `--codes` 或 `--file` 指定范围. AKShare 返回历史序列, 本地按本轮日期区间写入. 直接采集的并发由 `--workers` 控制, 净值复核并发由 `--akshare-workers` 控制. 按净值披露的货币份额 (含银华日利 B、浮动净值型货币基金和前海开源尊享 A/B) 使用 `nav` 更新和展示净值. 按收益披露的份额使用独立收益走势, 不参与净值筛查、绩效或对比. 收益为空时页面显示暂无数据.

已核对的终止份额从 AKShare 的天天基金历史收益表回填. 工银安心增利 A/B (`519886`、`519887`) 原公告按每百万份披露, 入库折为每万份收益. 已覆盖历史表末日的份额在增量更新中跳过, 需要重新取数时使用 `--full-history`.

分红接口同一公告、除息日和方案进度可能返回缺项互补的多行记录. 非空字段全部一致时合并为一条并补齐缺项; 金额或日期存在不同非空值时触发下述 AKShare 复核, 未核实的冲突记录不写入. 不同公告或方案进度分别保留.

基金管理人确认某份额当次未分红的零金额记录会从分红输入中排除. 已核实的 `000255.OF` 五次记录按公告日、登记日、除息日和发放日准确匹配, 摘要用 `verified_no_dividend_rows` 记录排除的源行数. 其他零金额记录继续审核.

分红更新遇到主键冲突或与库内记录不一致时, 先筛选有效的 Tushare 公告版本, 再查询 AKShare 同一份额的分红送配详情. 没有有效版本的分组直接隔离, 正常分组仍可写入. 接口返回空表时, 若遗漏库内已实施分红, 或净值显示可能有现金分红且已入库的份额折算不能解释, 仍触发复核. 复核按除息日、每份金额、登记日、发放日匹配, 仅选择能核实的 Tushare 版本, 保留原公告日及方案进度. 证据不足或请求失败时保留原库记录, 状态为 `partial`.

分红复核在同轮净值审核前完成, 共用 `--akshare-workers` 后台线程. 设为 `0` 时暂缓并输出待复核基金 CSV, 可继续用 `--file` 重跑分红更新. 摘要的 `dividend_audit` 记录触发原因、确认条数、未解决问题与证据路径; 原始返回、AKShare 对照和通过记录保存到 `data/rejected_rows/本轮时间戳/dividend_基金代码_*.csv`. 此流程不重算复权净值, 也不将缺少公告版本的 AKShare 事件直接插入主表.

### 份额折算

停止 FastAPI 后, 可单独采集已入库基金的全部折算历史. 数据来自 AKShare 的天天基金拆分详情, 无需 Tushare Token. 页面在“分红记录”中按日期展示现金分红和折算.

```powershell
.\.venv\Scripts\python.exe -m scripts.update_fund_splits --codes 164818 160420
```

批量采集可用 `--file <CSV>` (包含 `ts_code`), 或用 `--from-csv <CSV>` 导入已核实的 `ts_code,event_date,split_ratio` 清单. 比例表示 1 份旧份额对应的新份额数. 同一基金、同一折算日重复导入只更新变化, 不删除历史记录.

### 并发和日期

以下参数用于 `update_database`:

| 参数 | 默认值 | 用途 |
| --- | --- | --- |
| `--workers` | `1` | 取数并发数, 可选 1 至 16; 示例使用 8 |
| `--request-interval` | `0.15` | 所有线程共享的请求间隔(秒), 最小 `0.12` |
| `--refresh-days` | `7` | 增量窗口包含末日及之前 6 个日历日, 并更新至本轮结束日期 |
| `--end-date` | 今天 | 限制净值, 资产, 日历和按公告日查询的分红结束日期, 格式 `YYYY-MM-DD` |
| `--full-history` | 关闭 | 复查所选净值, 分红, 资产和日历的全部历史 |
| `--database` | `data/fund_database.duckdb` | 指定数据库; 其他入库命令也支持此参数 |

默认请求节奏合计约 400 次/分钟, 项目按账号 500 次/分钟设置上限. 并发用于重叠网络等待, 数据库由主线程统一写入; 发生限频时所有线程共同冷却 30 秒.

增量窗口外的历史缺口或修订, 使用 `--full-history` 复查. 例如:

```powershell
.\.venv\Scripts\python.exe -m scripts.update_database --codes 000001 --datasets nav --full-history
```

## 首次建库与手动添加

**首次使用**先初始化, 然后按前面的日常流程同步名单和数据:

```powershell
.\.venv\Scripts\python.exe -m scripts.init_database
```

初始化只创建缺失的表, 重跑保留已有数据; 旧表字段变更需要单独迁移.

**只维护少量基金**时, 可以手动添加, 再更新该基金的数据:

```powershell
.\.venv\Scripts\python.exe -m scripts.add_fund 000001
.\.venv\Scripts\python.exe -m scripts.update_database --codes 000001
```

**批量添加**时, CSV 格式如下:

```csv
ts_code
000001.OF
040001.OF
```

```powershell
.\.venv\Scripts\python.exe -m scripts.add_fund --file data/fund_batches/batch_001.csv
.\.venv\Scripts\python.exe -m scripts.update_database --file data/fund_batches/batch_001.csv
```

批量添加会跳过已有代码, 每只新基金单独提交; 失败后可重跑同一文件. 刷新已有资料使用名单同步或 `update_database --datasets basic`.

也可从本地名单生成候选批次:

```powershell
.\.venv\Scripts\python.exe -m scripts.add_fund --from-list --fund-types 股票型 混合型 债券型 --limit 30
```

此命令仅生成 CSV, 路径在终端输出. 默认选取存续基金, 排除已入库代码, 按成立日期和代码排序; 不指定数量时最多 20 只. `--status` 可选 L/D/I, `--output` 可指定输出文件, 已有文件不覆盖. 生成后用同一 CSV 添加和更新数据.

## 中断与异常处理

| 情况 | 如何处理 |
| --- | --- |
| 断网, 超时或 `FetchError` | 查看重试日志; 默认最多尝试 3 次, 权限或凭证错误直接失败 |
| 某只基金最终失败 | 任务继续处理其他基金; 结束摘要标记 `partial`, 命令返回非零退出码 |
| 关机或手动中断 | 已提交数据保留; 等旧进程退出后可重跑原命令, 按主键新增或更新 |
| 需要跳过已处理基金续跑 | 根据日志整理剩余代码 CSV, 再用 `--file` 更新; 当前没有自动断点续跑参数 |
| 净值或资产缺少公告日期 | 异常行写入数据库同目录的 `rejected_rows/运行时间/`, 合格行继续入库, 本轮标记 `partial` |
| 修复更早的异常记录 | 来源补全后, 对对应基金加 `--full-history` 复查 |

日常更新中, 同一基金的基础资料与净值共同提交, 分红, 经理和资产各自提交. 名单同步和分类更新分别在整批获取及校验成功后提交, 写入失败整批回滚.

净值筛选 `existing` 只表示至少已有一条净值, 更早的缺口仍需全历史复查. 接口空返回时保留已有记录; 尚无净值的基金继续属于 `missing`.

## 日志与输出

更新结束后查看 JSON 摘要中的状态, 写入数量和失败原因. **强制中断可能没有结束摘要**, 此时以过程日志和数据库记录核对进度.

日志按任务分类存放. 历史文件归入相应目录; 整理时已运行的任务继续写原路径, 等任务结束后再迁移本轮日志.

| 任务 | 过程日志 | 摘要或快照 |
| --- | --- | --- |
| 名单同步 | `logs/fund_list/fund_list_sync.log` | `logs/fund_list/fund_list_sync_时间戳.json` |
| 数据更新 | `logs/database/database_update.log` | `logs/database/database_update_时间戳.json` |
| 指数行情 | `logs/database/index_prices.log` | `logs/database/index_prices_时间戳.json` |
| 建库与快照导入 | `logs/database/database_import.log` | 终端输出 |
| 手动添加 | `logs/fund_add/add_fund.log` | 批量添加: `logs/fund_add/add_funds_时间戳.json` |
| 生成批次 | `logs/fund_add/add_fund.log` | `data/fund_batches/batch_时间戳.csv`, `logs/fund_add/fund_batch_时间戳.json` |
| 名单快照 | 仅下载时为 `logs/fund_list/fund_list.log` | `data/fund_list/时间戳/` |
| 天天基金分类 | 终端输出 | `data/fund_categories/时间戳/` 中的 `fund_categories.csv` 和 `summary.json` |

研究脚本日志放在 `logs/research/`, 公网演示记录放在 `logs/demo/`, 页面预览记录放在 `logs/previews/`. 中断检查报告放在 `logs/database/`.

名单快照包含 `fund_basic_all.csv`, L/D/I 三份 CSV 和 `list_summary.json`. 三种状态全部获取并校验完成后才生成摘要; 自动选择名单时取目录名最新的完整快照.

### 空间控制

命令行过程日志每个文件最多约 10 MB, 自动轮转为 `.log.1` 至 `.log.5`, 保留五个备份. 已有超大日志会在下次写入时整体转为备份, 后续随轮转替换.

定期运行以下命令, 例如每周一次:

```powershell
# 先查看待清理清单
.\.venv\Scripts\python.exe -m scripts.clean_logs

# 执行清理
.\.venv\Scripts\python.exe -m scripts.clean_logs --apply
```

清理按最后修改时间计算: 成功摘要(`status=completed`)保留 30 天, 异常或其他任务摘要保留 90 天, 页面预览目录保留 7 天. 预览目录按全部子项的最新时间判断; 符号链接, 目录联接, 无法解析的摘要和检查后发生变化的文件跳过并列出原因.

命令只清理 `logs/` 中已知命名的任务摘要和过期预览目录, 保留过程日志, 演示记录和其他文件. 数据库及 `data/` 快照不在清理范围内. 当前没有定时清理任务, `--apply` 才执行删除.

## 净值异常筛查与复核

筛查、AKShare 复核和写库均使用本项目 `.venv`. 若尚未同步依赖, 先运行 `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`.

```powershell
# 本地只读筛查全库, 或指定基金和日期区间
.\.venv\Scripts\python.exe -m scripts.audit_nav
.\.venv\Scripts\python.exe -m scripts.audit_nav --codes 006011 006210 --start-date 2026-06-02 --end-date 2026-06-02

# 复核整份异常清单, 同一轮修正能确认的复权跳变
$list = "data/nav_audit/scans/候选清单.csv"
.\.venv\Scripts\python.exe -m scripts.audit_nav --review $list --workers 8 --apply
```

筛查按净值日取最新公告. 默认标出两种净值涨幅相差 2 个百分点以上、任一涨幅绝对值达到 20%、单位或复权净值无效的记录. 全历史范围也标出完全没有净值的基金. 可按需设置 `--gap-pp` 和 `--move-pct`. 同日集中出现的大幅偏离排在前面. `gap_days` 表示前后两笔净值的自然日间隔.

筛查自动读取数据库同目录 `nav_audit/reviews/` 下的复核 CSV. 对已核对一致的记录, 比对基金代码、净值日、前一净值日、公告版本及两端的单位、累计和复权净值. 原值一致且复权涨幅符合 `reference_move_pct` 时排除. 仅符合旧现金加回公式或缺少参考涨幅的旧结论会重新进入筛查. 新生成的清单也保存前一笔净值的公告日期. 后续明确的复核结论覆盖旧结论, 请求失败保留此前的一致结论. 终端显示本次排除条数.

筛查会核对本地已实施分红的净值除权日、分红金额、累计净值变化和复权涨幅. 能解释差异的正常区间直接排除. 净值筛查通过 `--split-events <CSV>` 读取已核实的折算记录. CSV 列为 `ts_code,event_date,split_ratio`, 日期格式为 `YYYY-MM-DD`, 比例表示每份旧份额对应的新份额数. 没有核实比例、同区间有多笔事件、数值对不上或复权涨幅本身仍超阈值的记录继续列入清单.

现金分红的收益统一按 `除息日单位净值 / (除息前一笔单位净值 - 每份现金分红) - 1` 计算. 多日区间按对应日收益因子连乘. AKShare 用于核对单位、累计净值及权益事件, 复核输出的 `reference_move_pct` 使用统一公式. `consistent_with_akshare` 表示与该参考涨幅一致, `adj_return_discrepancy` 表示超出 0.05 个百分点的核对容差. 货币基金、拆分、证据冲突或缺失由人工核对. 筛查清单默认存放在 `data/nav_audit/scans/`, 复核结果存放在 `data/nav_audit/reviews/`. 可以指定 `--output`. 筛查读取 `fund_nav` 中当前的净值.

复核默认串行. `--workers` 按基金并发, 各线程共用 `--request-interval` 控制指标调用的启动间隔, 默认 0.11 秒. 可用 `--codes` 或 `--file` 选择范围. 每处理 100 只输出一次进度, 整批结束后写出结果 CSV.

### 用已有复核结果修正复权净值

已有 AKShare 复核 CSV 时, 直接使用其中已确认的 `reference_move_pct`. 旧 CSV 中仅按现金加回口径判为一致的记录, 需重新复核才能作为修复依据.

```powershell
.\.venv\Scripts\python.exe -m scripts.repair_nav --review data/nav_audit/reviews/复核结果.csv --apply
```

修正以断点前的本地复权净值为基准, 使用 AKShare 区间收益修正跳变, 后续日期按同一比例接续. 复核一致或证据不足的记录保留原值. `--apply` 只更新 `fund_nav.adj_nav`, 写入前自动备份原值到 `data/nav_audit/backups/`. 省略 `--apply` 时只检查结果. 写库前按日常更新要求停止 FastAPI.

同一基金后续仍有未解决异常时, 已核实的修复只接续到最早未解决区间的前一净值日, 后续保留原值. 终端汇总暂缓原因, 完整清单写入 `data/nav_audit/repairs/repair_pending_时间戳.csv`. 部分日期已修改的基金仍可能出现在暂缓清单中.

AKShare 已核实的收益也用于补齐本地复权空值. 筛查会同时保留缺口后的第一笔净值, 用于核对补齐后的序列能否连续接回有效净值.

已有单只基金手工核对的完整修正 CSV 时, 也可用 `scripts.repair_nav --code <代码> --file <修正文件> --apply`.

如果该完整序列是已核实的本地复权重建结果, 可加 `--local-adjusted`. 标签保存在 `fund_nav_local_adjustment`, 并以最后已核实的净值日为基准. 以后增量只向 Tushare 请求单位净值及日期, 同步核对分红和份额折算, 以库内复权净值接续. 同日已有且仍适用的累计净值保留, 新增日的累计净值留空. 分红未通过审核、折算比例缺失或接续依据不足时, 保留库内值并报告原因.

### 日常更新写入前审核

`scripts.update_database` 更新净值时自动审核, 原命令照常使用. 审核范围为本轮净值窗口, 包含与库内上一笔净值的衔接. 检查开市日缺失、复权净值为空或无效、复权与单位净值涨幅相差 2 个百分点以上的区间. 本地已实施分红能解释的变化直接通过.

缺失检查截至本轮截止日与昨天中的较早日期. 已采集到期或终止日期的基金, 净值和货币收益取数也以该日期为上限. 休市日跳过. 日历覆盖不足时自动补取 SSE 日历, 包括只更新 `nav` 的情况.

只有数据末尾的缺失日期享受披露宽限. 默认普通基金等净值日的次日结束, FOF 等三个 SSE 开市日结束, QDII 等两个 SSE 开市日结束. 优先按代码使用自定义规则, 其余基金根据本地简称、投资类型和最新天天基金分类识别 FOF/QDII. 特殊基金默认用 SSE 开市日近似工作日, 个别披露期限以基金公告为准. 日历无法确认宽限时沿用缺失检查.

宽限内记入 `nav_audit.pending_disclosure_dates`, 不触发 AKShare, 下一轮继续取数. 逾期缺失记入 `missing_open_dates`; 后面已有净值的中间缺口、已返回的无效净值和异常涨幅继续立即审核. 等待披露本身不导致 `partial`.

首次开放前的成立首周按每周披露的口径处理日缺失, 同样记录为待披露. 定开基金的封闭期和实际披露频率按当期基金公告核实.

个别基金可通过 `--nav-disclosure-overrides <CSV>` 覆盖宽限, 例如:

```csv
ts_code,days,day_type
006991,3,trading
```

`day_type` 为 `calendar` (自然日) 或 `trading` (SSE 开市日), `days` 为净值日之后必须结束的天数. 设为 `0` 时沿用原来的即时缺失检查.

异常时由独立线程取 AKShare 数据, 主线程可以继续审核和写入正常基金. `--akshare-workers` 默认 1, 可设为 1–4. 新复核请求达到队列上限时等待空位, 取数结束后等待剩余复核. 每只基金先检查异常日的单位和累计净值, 缺日期时结束该次复核, 有匹配数据才查分红和折算. 核对通过后, 以前一笔有效复权净值为基准补数或修正, 再接续后续日期的复权口径.

AKShare 连接缓慢或大批基金待核时, 可分两步执行. 第一轮用 `--akshare-workers 0` 暂缓在线复核, 继续写入正常基金和已通过审核的异常日前记录. 等第一轮结束后, 用其日志打印的待复核 CSV 指定第二轮范围, 沿用第一轮的截止日期和回看天数:

```powershell
$fundUpdateEnd = Get-Date -Format yyyy-MM-dd
.\.venv\Scripts\python.exe -m scripts.update_database --datasets nav calendar --workers 8 --akshare-workers 0 --end-date $fundUpdateEnd
.\.venv\Scripts\python.exe -m scripts.update_database --file "logs/database/第一轮实际生成的待复核清单.csv" --datasets nav --workers 4 --akshare-workers 2 --end-date $fundUpdateEnd
```

无法补齐的缺失日留在 `missing_open_dates`, 后续净值与上一笔有效净值衔接, 审核通过后继续写入. 已返回的净值无效或衔接无法核实, 从该异常日起暂缓写入, 日期记在 `blocked_from`. 有未解决问题时状态为 `partial` (CLI 退出码 1). 待复核 CSV 在第一轮结束时生成, 字段 `ts_code` 可直接传给 `--file`.

结果记录在原有更新摘要各基金的 `nav_audit` 中, 包含缺失日、补齐日、修正日及未解决原因. AKShare 没有提供公告日期, 新补净值日使用净值日期作为 `ann_date` 存储键, 可由 `filled_dates` 追溯. Tushare 已有记录沿用原公告日期.

## 其他操作

**只下载名单, 暂不入库:**

```powershell
.\.venv\Scripts\python.exe -m scripts.update_fund_list
```

`--run-dir` 可指定输出目录. 后续运行 `sync_fund_list --from-list <该目录>` 即可同步该快照.

**从已有单基金快照导入:**

```powershell
.\.venv\Scripts\python.exe -m scripts.init_database --snapshot data/single_fund_audit/20261012_093903
```

目录须包含 `fund_basic.csv`, `fund_nav.csv`, `fund_div.csv`, `trade_cal.csv`. 导入时统一类型, 去除完全重复行, 主键缺失或冲突则拒绝导入; 四张表在同一事务中提交.
