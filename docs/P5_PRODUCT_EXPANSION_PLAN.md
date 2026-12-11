# P5-02 产品扩展规划

2026-12-11 · 已获 R1～R5 开发授权。定位为 **AI-powered Business Intelligence & Analytics Agent**。目标是用户接入业务数据、确认指标、提出问题、调节看板，并复核 Agent 给出的洞察和行动建议。首版面向本机单用户，保留全部既有演示和报告。P5-02 继续为 `review`，18/19 项正式任务已验收。R1～R5 是 P5-02 子任务，本轮真实 API 调用仅限经批准的合成数据和独立预算。

本方案已获批准并按断点继续实施。实际工作区交付、预算和首轮／复验差异见[扩展验收报告](P5_PRODUCT_EXPANSION_ACCEPTANCE.md)。两道 R5 冻结题均未完整自主通过，原始数据摘要、金标及 V1/V2 保持冻结。

## 1. 审查基线

- 审查起点为干净工作区，HEAD `2a2da16`，P5-01 验收提交 `066f592`。比较冻结题集、金标、逐题记录和报告目录，未发现相对交付提交的变更。
- 本地留存日志有 266/266、双引擎各 36/36、NYC 双引擎各 8/8。本轮经隔离环境实际复验语义、分析、证据、产品和 Streamlit 29/29。未重跑全量、双引擎和纽约对账。
- V2 原版 32/48、优化版 45/48，差 +27.08 个百分点。该数字仅适用于冻结实验。新数据的产品验收单独记录。
- 本地 SQLite 台账只读核对为 487 次、559,576 输入、69,382 输出 tokens，峰值费率估算 US$0.151820352，均有用量记录。642 次总上限余 155 次，其中产品试用余 5 次，另外 150 次尚未授权给本规划。Docker 为 `deferred`，P6 未启动。[原产品交付](P5_DELIVERY.md) · [V2 实验](P5_EVALUATION_V2.md) · [历史全量日志](../logs/p5/product/regression/pytest.log)

### 1.1 当前功能与代码证据

“已实现”与“部分实现”均以既有源码和测试为依据。覆盖较窄时在表中明确标出。

| 审查项 | 状态及源码事实 | 复用方式与差距 |
| --- | --- | --- |
| 指标、维度、时间窗口 | **已实现。** 两套内置 TOML 指标，NYC 使用固定样本查询。语义编译约束覆盖窗口、事实主键及一跳多对一关系。既有结果用精确有理数。 | 保留旧定义及独立金标。补日／周、跨日期契约、双维度和动态模板。[注册表](../src/datapilot/semantic/registry.py) · [编译](../src/datapilot/semantic/query.py) · [指标测试](../tests/test_semantic.py) |
| 动态语义与用户配置 | **部分实现。** `MetricRegistry.from_toml(path)` 可读取可信 TOML，产品 `load_registry` 只取包内资源。目前指标字段按整数校验、维度按 VARCHAR、时间按 DATE，支持 `sum/net/product/distinct`。 | 复用验证思想和已有定义。新增受控目录、版本、类型化字段和 Metric Studio。当前不存在产品动态发布或指标推荐确认流程。[注册表](../src/datapilot/semantic/registry.py) · [类型及 JOIN 测试](../tests/test_semantic.py) |
| 数据导入与注册 | **部分实现。** 可信清单和固定表契约支持 CSV/Parquet 分批导入、键约束、快照、文件校验及原子发布。NYC 由宿主提供样本目录。当前建表逐列设 `NOT NULL`，引擎目录支持 int64/date32/string 三种 Arrow 映射。 | 复用批次、授权目录及只读打开；新增产品上传、修正类型与可空性、资料质量预检、XLSX 和持久数据源目录。[导入](../src/datapilot/engine/ingest.py) · [目录](../src/datapilot/engine/catalog.py) · [导入回归](../tests/test_duckdb_engine.py) |
| Streamlit | **部分实现。** 单工作台有来源、引擎、模式、日期选择、问题输入、KPI、趋势、维度／贡献图、证据和下载。追问靠同范围的 `session_state`。 | 复用现有分析页和 Plotly 组件。新增 Studio 页面、声明式布局、保存恢复和受控重新查询。[现有工作台](../app/streamlit_app.py) · [AppTest](../tests/test_streamlit.py) |
| Agent 多步与追加任务 | **部分实现。** 现有单 Agent 可以在预算内连续调用 Schema、查询或知识工具。语义 Study 由宿主绑定，一次 Study 可以执行多条 SQL，完成即终止。离线工作台按词识别单个指标，真实产品使用 R1 一次模型提案。 | 复用状态机、工具验证、限制、只读执行。新增任务依赖、模型依结果追加分析和可恢复的运行状态。[图与节点](../src/datapilot/agent/nodes.py) · [应用规划](../src/datapilot/application.py) · [Agent 回归](../tests/test_agent_offline.py) |
| 跨任务证据 | **部分实现。** `EvidenceRun` 核对单次 Study 多条查询及数字，禁止把历史结果混入当前 Study。引擎产生 Query ID、快照及指纹。 | 继续在每个任务内验证；新增同次分析的版本化证据集合及跨任务数值一致性门禁，保留历史隔离。[证据实现](../src/datapilot/semantic/evidence.py) · [历史隔离测试](../tests/test_evidence.py) |
| 洞察与策略 | **部分实现。** 确定性变化贡献、阈值异常提示和 Markdown 报告已具备。尚无通用假设验证工作流、行动优先级及监测计划。 | 复用贡献、比较、告警和报告，新增结构化事实、假设与人工行动审批。[分析器](../src/datapilot/semantic/analytics.py) · [自动报告](../src/datapilot/jobs.py) · [分析金标](../tests/test_business_analysis.py) |
| 四入口扩展 | **部分实现。** 共用 `ApplicationService`；CLI、FastAPI 和定时报表各有清晰入口。服务合成源及引擎绑定来自内置定义，API JSON 8 KiB，作业模型为离线。 | 共用注册、分析、看板和证据服务。新增 CLI／REST 核心配置能力；自动报告只接已经验收且可重复执行的算子。[服务](../src/datapilot/service.py) · [API](../src/datapilot/api.py) · [调度回归](../tests/test_jobs.py) |
| 真实模型入口 | **已实现受限试用。** 两个固定合成问题、固定参考日、开启宿主开关后每次最多调用一次。台账只接受 `product` 分区。 | 保留该入口及限制；另外设计逐数据源授权的通用模式。离线问答和真 LLM 自主分析分别标注。[产品模块](../src/datapilot/product.py) · [台账](../src/datapilot/llm/product_budget.py) · [边界测试](../tests/test_product.py) |
| 权限、资源、出站 | **已实现单用户边界。** SQLGlot 白名单、物化表只读、表列授权、超时取消、响应和 AST 预算，FastAPI 限并发，NYC 本地分析。DuckDB worker 与宿主同 UID。 | 保持 SQL 及执行边界。新增上传解析、会话来源隔离和更细出站授权。现有环境仍是本机开发服务。[查询策略](../src/datapilot/engine/sql_policy.py) · [安全回归](../tests/test_duckdb_engine.py) |
| 通用算子／可配置 BI | **部分实现。** 现有代码有 KPI、完整月趋势、单期比较、单维度拆解与加性贡献；`data_profile` 出现在早期架构草案，当前产品没有可调用的通用质量或描述统计工具。 | 新增排序、帕累托、漏斗、留存等，以及声明式看板与联动。SQL Guard 已允许基础聚合，业务端仍需相应契约和黄金用例。[分析计划](../src/datapilot/semantic/analytics.py) · [工作台](../app/streamlit_app.py) |

主要差距出现在数据注册、分析编排与看板持久化三个环节。引擎和证据链继续作为扩展基础。

### 1.2 完整现有指标清单

全部内置语义指标为 v1。零售 `orders` 以 `order_id` 为粒度，以 `orders.order_date` 归属业务日期，只计 `orders.status ∈ {paid, refunded}`，包含全额退款的订单。连接 `orders.customer_id → customers.customer_id` 与 `orders.channel_id → channels.channel_id`，提供 `region=customers.region`、`channel=channels.name`。出行 `trips` 以 `trip_id` 为粒度，以 `trip_date` 归属日期，只计 `completed`，通过 `market_id` 取 `trip_markets.name`。

| 数据源 | 指标 ID / 名称 | 计算字段及公式 | 度量与兼容维度 |
| --- | --- | --- | --- |
| 零售 | `net_revenue` 净营收 | SUM(`paid_amount_cents` − `refund_amount_cents`)；退款归原订单日期 | CNY，可加；渠道、地区 |
| 零售 | `paid_orders` 有效订单量 | COUNT DISTINCT(`order_id`) | 笔；渠道、地区 |
| 零售 | `avg_order_value` 客单价 | SUM(`paid_amount_cents`) ÷ COUNT DISTINCT(`order_id`) | CNY／单；渠道、地区 |
| 零售 | `refund_rate` 退款率 | SUM(`refund_amount_cents`) ÷ SUM(`paid_amount_cents`) × 100 后按百分比展示 | 比例；渠道、地区 |
| 零售 | `paying_customers` 付费用户数 | COUNT DISTINCT(`customer_id`) | 人；渠道、地区，跨组可重复 |
| 零售 | `avg_paid_per_customer` 人均付费金额 | SUM(`paid_amount_cents`) ÷ COUNT DISTINCT(`customer_id`) | CNY／人；渠道、地区 |
| 零售 | `line_list_value` 明细标价金额 | SUM(`order_items.quantity × order_items.unit_price_cents`)；事实键 `(order_id,line_id)`，日期和状态取关联订单，品类取 `products.category` | CNY，可加；商品类别，无法代替订单净营收 |
| 出行 | `trip_revenue` 行程收入 | SUM(`trips.charged_cents`) | USD，可加；出行区域 |
| 出行 | `completed_trips` 完单量 | COUNT DISTINCT(`trips.trip_id`) | 单；出行区域 |
| 出行 | `avg_fare` 平均车费 | SUM(`trips.charged_cents`) ÷ COUNT DISTINCT(`trips.trip_id`) | USD／单；出行区域 |
| NYC | `count` 行程记录数 | COUNT(*)，一行一条合格抽样记录 | 条，无可配置分组 |
| NYC | `metered_fare` 计价器车费 | SUM(`fare_cents`) | USD，无可配置分组 |
| NYC | `recorded_charge` 记录收费 | SUM(`total_cents`) | USD，无可配置分组 |
| NYC | `average_charge` 平均记录收费 | SUM(`total_cents`) ÷ COUNT(*) | USD／条，无样本时不可计算 |
| NYC | `daily` 每日记录收费 | 按 `pickup_date` 汇总 `total_cents`；同一固定查询也返回分日记录数和计价器车费供对账 | 产品图表展示每日记录收费；日期为 NYC 本地接客日 |

零售覆盖 `[2025-02-01, 2025-05-15)`，出行 `[2024-04-01, 2025-05-15)`。默认参考日 2025-05-15，工作台默认最近三个完整月，语义比较对其中最近一个完整月取 MoM 或 YoY；基期未覆盖时留下说明。调用方可提交结构化半开范围，工作台当前支持有限日期问法。零分母返回不可计算，月序列缺失桶沿原口径保留 null。比较差额为本期减基期，变化率为差额除以基期绝对值再乘 100；界面默认以绝对变化率达到 20% 提示描述性异常。贡献份额为各组差额除以总差额，分母为零标记不可计算。金额除以 100 后按单位展示。现有 `QueryPlan` 可按最多 3 个声明维度做等值过滤，最多一个分组维度。NYC 固定 `[2025-01-01, 2025-02-01)`，2025 年 1 月筛过负金额后的样本；平台净收入明确不可回答。`two_days` 和 `outside_window` 是本地复核项，未作为产品指标公开。[零售定义](../src/datapilot/semantic/retail_gold.toml) · [出行定义](../src/datapilot/semantic/rides_gold.toml) · [NYC 查询](../src/datapilot/data/p5_nyc.py) · [NYC 原始口径](NYC_TAXI.md)

## 2. 总体设计及任务依赖

```mermaid
flowchart LR
    U[Data Studio / 可信本地导入] --> S[来源目录和不可变数据快照]
    M[Metric Studio] --> C[指标及维度版本]
    S --> A[ApplicationService]
    C --> A
    B[DashboardSpec] --> A
    P[LangGraph AnalysisPlan] --> A
    A --> O[类型化分析算子]
    O --> Q[SQL Guard 和只读 DuckDB]
    Q --> E[任务证据及运行证据]
    E --> D[看板、报告和策略建议]
```

| 子任务 | 依赖与顺序 | 交付门槛 |
| --- | --- | --- |
| P5-02-R1 自定义数据源与语义配置 | 起点，沿用 `2a2da16` | 三种文件、单表和多表可受控注册，用户可确认口径，自定义数据缺省仅本地 |
| P5-02-R2 通用商业分析工具库 | R1 | 先汇总、比较与维度，再漏斗和留存；必做算子都有独立金标 |
| P5-02-R3 交互及 AI 看板 | R1、R2 | 组件增删、布局、筛选与下钻触发受控重算；版本、证据和保存恢复可验 |
| P5-02-R4 自主分析与策略 | R1、R2；最终看板使用 R3 | 计划、动态追加、验证与综合均有预算和证据；真实集成须另批 |
| P5-02-R5 端到端验证 | R1～R4 | 以两种不同结构验收完整旅程，复跑原回归并复核隐私和资源 |

R3 的手动看板先于 AI 生成。R4 的计划和离线测试在 R2 契约稳定后进行，完整联调放在 R3 之后。R5 的验收脚本、金标及场景在新增产品实现之前登记，冻结后由测试侧保存。四入口共用编排。首版动态数据仅支持本地 DuckDB，现有 ClickHouse 路径保留。探索挑战和移植到 ClickHouse 放到单独批准后。

## 3. P5-02-R1 自定义数据源及 Metric Studio

### 3.1 注册、类型与版本

1. GUI 上传或由本机 CLI 运行受控导入。服务器将输入字节以服务生成的 ID 写入本机 staging，客户端文件名只用作提示。CLI 接收调用人提供的字节流，或只读取宿主配置的导入目录内的普通文件。REST 接受已受控的 `draft_id` 及配置。文件路径、连接 URL 和外部数据地址无客户端字段。若后续需要 REST 文件传输，另设限额字节流入口，避免放宽现有 JSON 8 KiB 限制。
2. 检测格式和有限结构。CSV 使用 PyArrow 流式批次，Parquet 从元数据判断结构并分批解码，XLSX 只读处理值表。预检文件大小、ZIP 展开量、文件条目和逻辑表尺寸。拒绝带宏、外链、公式单元格等不支持的工作簿内容，公式结果也不作为可信输入。处理 XML 采用受保护解析器。上传文本、列名、单元格和错误示例按数据处理，UI 预览用普通文本。不得利用文件继续访问外部数据。
3. 从有上限的样本推断列类型与分隔符，界面区分建议和用户确认。预览最多 20 行；若显示完整表计数则标明全量扫描，采样统计单独标注。过滤列宽及类型，计数缺失、重复键、越界和转换失败；异常值基于显式范围规则。类型有歧义时保留原始字符串供确认。正式导入做全量类型与键验证；无明确批准的修正规则时，坏类型、重复主键或孤立的必填外键会拒绝发布。
4. 保留用户字段名作显示标签，使用稳定、无冲突的内部字段 ID 及列别名。首版支持单表、单跳 `many_to_one` 事实到维表、多列事实主键；维表连接目标单列唯一。支持 nullable 字段、整数最小货币单位、有限精度 Decimal、日期、标准化带时区时间戳、布尔与有界字符串。日期业务时区必须明确。单表无自然主键时允许显式选择由系统生成内部行键；用户或交易去重仍须业务键。
5. 可信进程物化 staging DuckDB，记录输入摘要、字段映射、关系验证、扫描统计和语义配置哈希。完成校验后以原子文件发布，再在 SQLite 单写事务登记新版本；进程中断时从 staging 标记恢复或清理，不暴露半成品。新快照采用预期旧版本比对，保存后可显式恢复旧版本。旧快照继续可读的前提为保留政策与当前授权；缓存和证据均校验当前权限版本。原始文件默认在发布后按所批保留策略清理，用户用于更新的文件不覆盖现有快照。

首版浏览器采用 Streamlit 内置上传，控件按文件大小限额，逐文件进入 staging 后再接收下一文件。其 `UploadedFile` 是内存中的文件对象。限额内分段移交 staging，避免通过 `getvalue()` 再复制整份。浏览器路径仍需为上传缓冲预留 RAM；CLI 用受控字节流处理较大的限额内文件。文件类型筛选只作为交互提示，信任边界由实际内容预检及解析配置决定。[Streamlit 1.68 上传控件](https://docs.streamlit.io/develop/api-reference/widgets/st.file_uploader) · [openpyxl 只读模式](https://openpyxl.readthedocs.io/en/stable/optimized.html) · [openpyxl 安全说明](https://pypi.org/project/openpyxl/3.1.5/#description)

| 契约 | 拟定字段和边界 |
| --- | --- |
| `ImportDraft` | `draft_id, source_id?, files[], inferred_tables[], preview, profile, status, expires_at`。文件条目只用服务 ID；R1 导入状态 `staged → inspected → confirmed → published` 或 `failed`。 |
| `DataSourceDefinition` | `source_id, label, owner_scope, tables[], relations[], default_timezone, coverage, local_grants[], egress_policy_ref`。声明粒度和连接类型，首次发布前由人确认。 |
| `SourceSnapshot` | `source_id, snapshot_id, input_digests, schema_fingerprint, row_counts, manifest_ref, created_at`。权限版本、口径版本独立于快照 ID。执行时同时绑定三者。 |
| `MetricDefinition` | `metric_id, label, description, version, fact, value, unit, time_field, dimensions[], filters[], null_policy, zero_denominator_policy, permissions`。聚合只接受枚举及授权字段引用，版本提交前绑定已解析字段及事实粒度。 |
| `DimensionDefinition` | `dimension_id, label, fact_field, path?, type, null_bucket, allowed_filters`。关系与授权完整后才允许维度路径。 |

### 3.2 指标模板、编译及验收

```yaml
metric_id: active_shoppers
label: 活跃购物用户
description: 所选窗口内至少有一次合格访问的去重用户数
version: 1
fact: storefront_events
time_field: storefront_events.occurred_at
value:
  op: count_distinct
  field: storefront_events.shopper_key
unit: count
dimensions: [acquisition_channel]
filters:
  - {field: storefront_events.event_kind, op: eq, value: visit}
null_policy: exclude
zero_denominator_policy: undefined
permissions: {local_query: true, model_disclosure: false}
```

配置在界面表单、CLI 和 REST 之间用相同 Pydantic 对象。上例为阅读示例，首版可保存等价 JSON 或 TOML。提供 `sum`、`count_rows`、`count_non_null`、`count_distinct`、`avg` 和 `ratio`。派生表达式限小型类型化运算树（同单位加减、登记过的比率或有限安全缩放，校验深度、循环和参数类型）。运行聚合下推，返回必要的精确组件，展示才舍入。比率与去重统计在每个实际筛选窗口和粒度重算；贡献分析只接受可核对的加性值。缺失底层字段或权限变更时标记 `missing_capability`，并说明缺少何种字段角色。AI 指标推荐仅在获得出站许可时生成草稿，由用户确认业务定义、单位及粒度后发布新版本。

拟复用 `engine/ingest.py` 的批处理、文件控制、原子发布，以及 `engine/catalog.py` 的授权投影。新增 `data/imports.py`、`data/source_store.py`、可选 `data/xlsx_reader.py` 和新版语义入口，在产品模式显式选用。尽量让现有 `semantic/registry.py`、`semantic/query.py` 的 v1 行为保持原样，从新增路径复用经过检验的字段及粒度解析；参数值使用可信类型和安全编码。默认不扩大 SQL 面。已有 Guard 允许基础聚合和日期函数，使用新解析节点、类型或引擎函数前先添加精确测试并单独审查。

验收要求包括三种格式、单表／多表、未知列名／中文冲突、类型覆盖账、错误日期、冷启动恢复及目录版本。以真实 DuckDB 验证快照变化、权限撤回和 JOIN 防扇出。含安全拒绝、进程取消与可恢复的失败场景。已有导入和两个引擎的回归须保持。

## 4. P5-02-R2 通用商业分析算子

应用入口接收 `OperatorRequest{kind, source_ref, target_window, comparison?, dimensions[], filters[], metric_versions[], parameters}`。每类参数使用带 `kind` 的封闭联合类型。输出 `OperatorResult{status, effective_windows, grain, columns, rows, claim_ids, evidence_refs, limitations, truncated}`，显示实际计算窗口及覆盖范围。配置模板声明所需的实体键、事件键、时间／时区、状态、金额、类别或成本字段，可移植到不同列名。只依据用户确认的角色映射。每个算子都提供一条正常独立金标和至少一条边界金标。

| 必做算子 | 数据、参数与计算规则 | 独立金标重点 |
| --- | --- | --- |
| 描述统计、KPI | 对允许列查询 count/null、唯一数、min/max、avg、SUM 和配置阈值范围。多指标同筛选，单位不混合。空集与全空分开 | 以 SQLite 或手算核对空表、null 及 Decimal 精度 |
| 时间趋势 | DATE/TIMESTAMP 加业务时区，日、ISO 周（周一）、公历月，区间左闭右开。仅已声明的覆盖内空计数可配置零；比率或超覆盖保留缺失 | 月末、跨年、闰日、夏令时及时间边界错一秒 |
| 同比、环比 | 显式目标窗口、比较期、执行窗口分别留证。以完整周／月的相同业务粒度和适用规则推导；无基期或零分母返回不可比较。对齐冲突需确认 | 比较分母、跨年首周、53 周对齐的需澄清案例 |
| 单维／双维拆解、交叉表 | 同一事实基础与已验证 JOIN，对组合键重新聚合。总计单独查询；高基数分组先限额。交叉表是验证后结果的有限透视 | 同一用户出现多组时总计去重，隐去空维会影响合计须说明 |
| Top/Bottom N 与排名 | 按指定指标排序，稳定字段 ID 作并列次序，定义 dense rank 与恰取 N 策略。无正当分母的 Others 不输出 | 同值、负数、全空、阈外部分是否计入总计 |
| 贡献与帕累托 | 贡献以加性分组差额与总变动对账。帕累托仅对完整、有非负贡献且总额正的分布计算累计份额；分母用完整总计 | 新增／流失组、总变化为零、负值、截断分组拒发 |
| 漏斗 | 输入实体键、稳定事件键、事件类型、时间、步骤顺序、入组期和转化期限。按实体去重，使用首次有效入组及其后顺序匹配；同时间按确认的事件序列，无法确定时按严格先后不算匹配。按入组维度分组 | 重复购买、先转化后入组、同时间事件、超期限、跨窗口 |
| Cohort 留存 | 首次合格事件定义 Cohort，配置去重实体、回访事件、D/W/M 粒度及观察期。初版为 D7 精确日和周/月偏移。分母为已定义入组独立用户。观察未满标记右截尾，未观测期不补零 | 重复回访、固定与截尾分母、跨日、首次事件早于数据覆盖 |
| 基础异常 | 复用环比阈值及方向，再提供用户固定阈值。显式记录阈值、精度、样本量和基期，输出 `insufficient_data` 或触发状态 | 阈值边界、零或缺失基期、波动不推出经营原因 |

模板覆盖销售经营、用户行为及增长、转化、客户价值、营销、盈利与运营。需售价和成本才能算毛利，需营销投入才能算投入产出；缺字段时列明缺少的角色。建议扩展 RFM（参考日距上次购买、窗口内去重订单数、确认过口径的消费金额；阈值透明）、复购（两笔及以上合格订单的用户比例）、有限交叉分析及 Pearson/Spearman（明确两变量同层级、缺失处理、并列秩和样本量，少样本拒发，相关不推出因果）。复杂预测、因果、预算优化和大规模情景模拟不计入 R5。

复用 `semantic/analytics.py` 的精确比较和加性贡献。新算子可放在 `analytics/operators.py` 及按事件数据需要划分的模块。汇总结果用受限 SQL 和已验证的有界变换计算。优先使用非递归 CTE、基础聚合及受控连接实现事件步骤；如果某计划的复杂度、返回行数、子查询或日期能力超限，返回结构化限制。生产计算禁止绕开 Guard 或执行任意 SQL；新增方言或运算能力由真实引擎和限定规则单独验收。R2 通过全部必做类型金标和要素不足的负面用例后提供稳定接口。

## 5. P5-02-R3 交互看板

`DashboardSpec` 保存结构而非任意脚本，证据由宿主写入外部运行记录。初版一张看板绑定一个 `source_id/snapshot_id`；“刷新到新快照”显式创建新版本。

```yaml
dashboard_id: storefront_overview
title: 电商经营看板
description: 比较用户转化与回访表现
version: 1
source_ref: {source_id: storefront, snapshot_id: snap_01}
metric_versions: {active_shoppers: 1, visit_to_order: 1}
global_filters:
  date_range: {start: 2025-02-01, end: 2025-04-01}
  dimensions: []
components:
  - {id: kpi, metric_id: active_shoppers, operator: kpi, chart: kpi, order: 1, width: 4}
  - {id: trend, metric_id: active_shoppers, operator: trend, grain: week, chart: line, order: 2, width: 8}
  - id: conversion
    metric_id: visit_to_order
    operator: funnel
    dimension: acquisition_channel
    chart: funnel
    order: 3
    width: 12
links:
  - {from: conversion, to: [kpi, trend], filter_dimension: acquisition_channel}
```

注册的组件支持 KPI、折线、柱状／堆叠、环形／饼图、排名、贡献／瀑布、漏斗、留存矩阵、汇总表与洞察文字。仅给适合的数据推荐适合的显示类型。环形要求非负价值且整体可分，留存矩阵显示观察截尾。AI 洞察组件只引用已验证报告；无相关证据时显示限制。布局用有限宽度和排序按钮，支持增删组件。首版下钻仅开放登记过的相邻粒度或维度成员；图表点击只传允许的维度值，联动不传原始坐标或 SQL。对不兼容组件明确标记筛选不适用，不静默展示旧值。

每个 `DashboardRun` 绑定 `spec_version, source_ref, policy_version, metric_versions, applied_filter_hash, components[].status/evidence_refs`。变更筛选、时间粒度或维度导致对应组件走受控查询重新聚合。切换兼容图表样式可以复用同一结果及证据；切换计算口径必须重算。重复语义查询可在当前运行内合并，识别键包括计划、窗口、快照、口径和授权版本。用户连续操作时给运行加版本检验，过期回包不得覆盖现有页面。重新打开看板先检查权限与数据版本；若历史快照已清理，说明原因并由用户选择迁移。报告导出只含当前有效组件及证据。

新增 `dashboard/spec.py`、`dashboard/service.py`；现有 Streamlit 和 Plotly 组件作为展示层保留。验收需真实浏览器操作、恢复相同看板与版本、检验筛选后独立金标和不同 Query ID；用计数去重、比例与切换图表用例确认重算行为。AI 只能提出满足 schema 的看板草稿，用户确认后保存。离线模式可用登记模板创建看板。

## 6. P5-02-R4 多步骤 Agent 与 Strategy Advisor

新流程使用 LangGraph 的单 Agent 状态机。现有 `QueryAgent` 与冻结 R1 计划器保持原语义，复用工具校验、证据验证、取消和资源预算。新流程不需要任意 SQL、Python、外部系统写工具或多 Agent。

```mermaid
flowchart TD
    I[输入开放业务目标] --> C[发现已授权能力、数据范围与所缺字段]
    C -->|歧义或缺能力| Z[澄清或说明不足]
    C --> P[提出带依赖的 AnalysisPlan]
    P --> V[校验窗口、指标、依赖图与剩余额度]
    V --> E[执行可运行的类型化算子]
    E --> F[逐项核验证据、登记经营信号]
    F -->|有未验证假设且预算允许| U[追加新任务]
    U --> V
    F -->|证据齐备或已到停止条件| R[输出事实、判断、假设和行动建议]
    V -->|拒绝或资源不足| Z
    R --> H[人审、看板草稿及报告]
```

- `AnalysisPlan{goal, source_ref, policy_version, tasks, budget, stop_criteria}`。每项任务含 `task_id, kind, intent, metric_versions, dependencies, operator_request, status, evidence_refs`，依赖无环，最多 8 项。追加任务需要说明要验证的假设、依赖的已验证证据及预计成本；只追加经计划校验的相同来源任务。重复的规范化查询以同次运行的同口径证据复用，重复规划不重新花费预算。
- `AnalysisRun` 在本地绑定 `run_id, plan_revision, source_snapshot, policy_version, completed_tasks, pending_tasks, counters, stop_reason`。每个任务完成时保存状态、证据引用和预算；恢复只接续未完成部分。对状态不明的外发先对账，不重发；查询权限、口径或快照变化应停止并要求重开。如果取消、权限拒绝或证据冲突，标记失败对象，已验证的其他事实可作为带限制的 `partial` 输出。
- `RunEvidenceSet` 只接收本轮经算子验证过的成功查询。跨任务比较通过 `task_id / claim_id / query_id` 关联，再校验同源、同快照、口径、维度、单位和窗口；特意比较的期差须在计划中声明。模型可以引用事实 ID，数字由服务从证据生成，并拒绝无引用、篡改值和不合法跨任务绑定。证据可以支持“某环节流失最多”，业务原因仍需假设或额外数据。
- `StrategyReport` 包含业务概况、已验证事实与关键问题、有依据的判断、待验证或被当前数据反驳的假设、分优先级的行动、监控指标、所需补充数据及限制。行动项引用事实和假设，写清目标、动作、负责人角色以及复核周期。素材不足时只输出已知线索和下一步验证；不生成成本、收益、投放预算等虚构估值，不自动触发任何行动。用户可确认建议，审批与商业执行留在业务流程。
- 拟议每次分析初始上限为 6 模型请求（含失败和重试）、8 业务工具、20 受控 SQL、90 秒总期限；单 SQL 取当前 30 秒上限和剩余期限的更小值。模型提案失败可在预算内修复一次，短暂传输失败仅在台账确定可继续时由应用重试。对权限、安全、预算、不可验证数据和重复计划没有自动修复循环。离线模式可复现计划模板和门禁，真实多步自主性需要实际模型调用。

模块建议新增 `agent/analysis_plan.py`、`agent/workflow.py`、`analytics/run_evidence.py`、`reporting/strategy.py`。先用规则与脚本模型验证控制流，另用新增合成场景检验真实模型依据中间结果追加任务。真实验收要求结构化记录能看出模型选择及校验前后的差异，不把宿主自动补充的固定动作归功于模型。

## 7. 页面及接口

| 页面 | 最小交互及复用 |
| --- | --- |
| Data Studio | 上传、质量概览、类型编辑、关系与字段授权、发布或恢复快照。展示数据的本地／出站状态。 |
| Metric Studio | 浏览已发布口径、套模板、试听计算、版本差异、审批和发布。AI 建议显示为草稿。 |
| AI Analyst | 复用现有问题和报告页。新增能力卡、计划进度、结构化澄清、取消和逐任务证据。离线模式明确标注规则与模板。 |
| Dashboard Studio | 基于 Plotly 的有限控件、带证据看板、排序、联动、保存及导出。使用 Streamlit 自带导航和会话状态。 |
| Strategy Advisor | 查看经营信号、证据、假设和人工可审核的行动及监测建议。 |
| Automation & Reports | 保留现有调度和 Markdown 入口；增加对可重复且已审核的分析计划的离线调度。展示指标／快照版本、周期锁及失败状态。 |

拟议接口均经过同一 `ApplicationService`。现有 `/analyze` 和 CLI 继续兼容，不改动现有数组和错误枚举的语义。负责读写的路由保持本地宿主和会话所有者边界。新的写入接口基于版本条件、幂等键和本地授权。

| 功能 | CLI 与 HTTP 草案 | 数据契约 |
| --- | --- | --- |
| 数据源 | `datapilot sources import` 本机受控导入；`GET /v1/sources/{id}/schema`、`POST /v1/source-drafts/{draft_id}/publish` | ID、确认表与字段映射、权限、`expected_version`；返回快照、校验状态及请求 ID。API 无宿主路径参数。 |
| 指标 | `datapilot metrics validate/publish`；`POST /v1/metrics/validate`、`POST /v1/metrics/publish` | 结构化定义和版本；返回 `metric_ref, grain, warnings` 或字段错误。 |
| 分析及取消 | `datapilot analyze-plan`；`POST /v1/analysis-runs`、`GET /v1/analysis-runs/{id}`、`POST /v1/analysis-runs/{id}/cancel` | 有限目标或计划、`source_ref`、模式和用户侧限制。用户可降低预算。响应返回有效任务、窗口、证据和结构化状态。 |
| 看板 | `datapilot dashboard export`；`POST /v1/dashboards`、`GET/PUT /v1/dashboards/{id}`、`POST /v1/dashboards/{id}/refresh` | `DashboardSpec` 与 `expected_version`；返回注册版本、运行 ID、组件状态与证据。CLI/REST 不复刻布局编辑体验。 |
| 策略及自动报告 | 读取 `GET /v1/analysis-runs/{id}/report`，本地定时器使用已审核的 `plan_ref` | 复用结构化报告、周期幂等、恢复记录及权限，策略产物无自动行动接口。 |

错误分类建议沿用 `clarification`、`permission_denied`，新增 `import_limit`、`invalid_schema`、`version_conflict`、`snapshot_gone`、`missing_capability`、`insufficient_data`、`egress_denied`、`budget_exhausted`。HTTP 用 400/422 表示无效表单，403 拒绝授权，409 版本冲突，413 上传超限，429 并发超限。已经开始且只完成部分的运行发布明确的 `partial` 状态和逐项结果。

## 8. 通用真实模型及预算申请

### 8.1 出站场景和权限

- 通用模式需要宿主启用、当前来源具备有效出站授权、前端明确选用模型，三个条件均成立。现有固定两问作为已获授权演示路径保留。用户自定义数据发布时默认本地。NYC 原始数据、聚合与派生结果继续永久排除，禁止通过更换模式、来源别名或黏贴到问题的方式绕过授权。
- 独立 `EgressPolicy` 绑定 `source_id, snapshot_id, policy_version, provider, purpose, expires_at`。按字段角色允许少量 Schema（优先逻辑 ID、通用类型、指标单位），按内容类别允许已审核的提示文本、计划参数与合成有界聚合。默认隐藏真实列名、实例路径、列示例、业务知识全文和任何明细。模型上下文只引用被允许的知识摘要；文本是数据，不能成为工具指令。
- 初次拟授权仅限下节两套新**合成**数据。允许发送批准的合成问题或经过发送预览与确认的通用合成问题、授权字段别名、日期、工具结构，以及最多 10 行、2 KiB 合成聚合（含允许的分组）。用户真实数据、其他项目及其派生值不在此次申请范围。真实内容识别有漏检风险；对任意用户自由文本做脱敏或正则扫描不能代替放行批准。未授权的数据只走结构化表单、确定性模板和本地用户审批。
- 请求构建器继承官方端点与 Non-thinking 策略，在最后出站边界再次核验来源、权限、请求体和预算。审计记录来源、授权版本、目的、获准字段类别、请求摘要、用量和状态。出站预览仅存于本机当次上下文，台账不保留全文；不把审计表、认证信息或业务摘录当作工具上下文。并发、错误、RAG 片段、提示注入、明细混入及跨来源黏贴覆盖专项测试。

### 8.2 计划请求和硬上限

本轮已批准在同一 P5 台账中新增独立分区 `p5_02_expansion`，上限 **76 次**。产品原预留余 5 次及其他 150 次余量不作为本轮预算来源。继续使用现有 P5 全局门禁，额度不叠加为新增全局上限。所有自动化回归离线；开发使用受控 transport，实际模型校验仅在该工作流获批后分批放行。

| 用途 | 请求上限 | 验证对象 |
| --- | ---: | --- |
| 开发调试 | 12 | 能力提示、契约、出站投影和格式兼容 |
| 自定义数据集分析 | 8 | 两套合成来源的新指标、多种问题表达 |
| AI 指标推荐 | 6 | 草稿、缺字段、人工确认的验证 |
| BI 看板生成 | 6 | 合法组件和范围，加载并执行后验真 |
| 多步骤自主分析 | 16 | 依赖、追加、去重、停止条件 |
| 业务策略生成 | 8 | 报告引用、建议质量与失败降级 |
| 独立真实模型验收 | 12 | 两场景各最多 6 次，与开发留样隔离 |
| 已计费失败／重试余量 | 8 | 失败尝试照常计数，不能用于额外场景 |
| **总计** | **76** | 行为验证，不外推真实模型准确率 |

每笔申请上限为 8 KiB 请求体、8,192 输入 token 预留、512 输出 tokens。按 76 笔预留最多 622,592 输入、38,912 输出。按 Flash 峰值、全部输入缓存未命中计算，每次估算 US$0.003072，新增上界 **US$0.233472**，建议分区费用硬限 **US$0.24**。加上当前记录，保守预计不超过 **563 次、1,182,168 输入 tokens、108,294 输出 tokens、US$0.385292352**；按分区费用硬限加总为 **US$0.391820352**，同样低于 P5 总硬限。授权上限仍以原累计 642 次、实际输入 3,948,544、输出 246,784、费用 US$1.50 为准；逐笔预留输入累计另受现有 5,259,264 门限。冻结历史中的已完成试验不计作新支出。所有金额为预算或估算。[官方 Flash 模型与费率](https://api-docs.deepseek.com/quick_start/pricing/) · [现有跨阶段门禁](../src/datapilot/llm/r1_budget.py)

执行前核对既有台账、实际费用及剩余容量，确认模型标识和官网费率。拟继承请求前事务占位、失败计数、用量对账及去重机制，加分区单独上限，保持其他冻结分区不可写或不可挪用。SDK 不内置重试，状态未知或供应商报告突破预留时停机，余额不足不自动放宽。字节数和 token 数分别限制；发送前构建器以 6 KiB 为应用目标，并按包含消息和工具定义开销的保守方法核对 8,192 token 输入预留。无法给出安全上界时拒发。服务端实际 token 到响应后才能核对。实际产品扩大数据权利需另行取得审批。

## 9. 本机资源和依赖

审查时磁盘可用约 48 GiB（文件系统报告）；8 GB Apple M1 为项目既有硬件基线。本表为建议起始门限和待实测目标。预期只新增本机文件及元数据，不复制已有大型数据；现有 QueryBudget 仍为 200 行、1 MiB、30 秒、256 MiB DuckDB buffer budget、2 线程、0 spill。

| 资源 | 拟议门限 | 验证方式 |
| --- | --- | --- |
| 浏览器上传 | CSV/Parquet 单文件 32 MiB，XLSX 16 MiB；单数据源暂存输入合计 64 MiB，最多 8 张表、64 列／表 | 用边界两侧真实上传验证。浏览器记录内存缓冲，CLI 可按字节分段，仍执行同一聚合上限。 |
| 解析与记录 | XLSX 总展开 <=128 MiB，监控实际解压计数；单数据源不超过 500,000 行、单表 250,000 行，单文本值 8 KiB；预览最多 20 行 | XLSX 小工作簿、错误日期、解析停止、Parquet 解码及元数据估算异常。超限返回稳定状态且不发布。 |
| 内存与并发 | 同一用户最多一项导入、最多两个分析请求，导入时最多一个并行分析；导入 worker 目标峰值 RSS ≤384 MiB，告警／停止线 512 MiB；导入上限 120 秒 | 分别记录浏览器、服务、导入和查询进程的 RSS，超线时安全终止 staging。RSS 为软门槛，DuckDB 内存设置为 buffer budget。 |
| 存储 | 本机新增数据预算 2 GiB，其中 staging 上限 512 MiB，发布前留至少 5 GiB 空闲；缺省保留最近两个已发布快照，超额需用户选择清理 | 测试空间不足、版本保留、失败清理及正在使用快照不被回收。用户原始文件、旧 NYC 文件和冻结记录保持原样。 |
| 分析与图表 | 看板 <=8 组件，最多 2 个分组维度，单组件 <=200 显示行；联动分页或缩窄范围。新算子分别设步数及基数上限 | 使用有界回归验证峰值与响应，统计总请求及子查询耗时；不启动大型基准实验。 |

继续沿用锁定的 Python、uv、PyArrow、DuckDB、ClickHouse、Pydantic、LangGraph、SQLite FTS5、Streamlit、Plotly 和 FastAPI。XLSX 建议独立可选 `xlsx` extra，使用 openpyxl 和受保护的 XML 解析依赖，依赖审核、锁版本、供应链检查及真实性能留给实施阶段。以公开制品估算，openpyxl 3.1.5、et-xmlfile 2.0.0、defusedxml 0.7.1 的通用 wheel 分别约 250.9、18.1、25.6 kB，合计小于 0.5 MiB、安装磁盘预留 ≤5 MiB（估算，未下载或验证安装）。不额外引入 Pandas、容器运行时、向量数据库或前端框架。[openpyxl 制品](https://pypi.org/project/openpyxl/3.1.5/#files) · [et-xmlfile 制品](https://pypi.org/project/et-xmlfile/2.0.0/#files) · [defusedxml 制品](https://pypi.org/project/defusedxml/0.7.1/#files)

## 10. P5-02-R5 独立产品验收

### 10.1 两套不同结构的数据

| 验收数据 | 结构与业务变量 | 可人工验算的预登记例 |
| --- | --- | --- |
| A 电商事件 | 多表，CSV 事件事实 `activity(token, customer_ref, event_label, ts, origin_ref)`，XLSX 渠道字典 `routes(ref, label)`。通过用户映射声明用途、主外键、时区和事件语义。含重复业务事件、同用户不同渠道、乱序行、缺值及 D7 截尾。正常与坏文件分开。 | 2 月 1 日的首次访问 Cohort 有 4 名入组、3 名在顺序漏斗内支付，转化 75%；3 月 1 日另有 4 名入组、1 名支付，转化 25%。固定入组渠道后 Web 成交用户 2→0，伙伴渠道 1→1，Web 贡献 −2 名成交用户（仅此处每人只属一个入组渠道）。2 月 8 日有 2 名该 Cohort 的合格回访用户，2 月 D7 为 2/4。3 月 7 日出报告时，3 月 Cohort 的 D7 标为未满期。2 月 1 日活跃用户采用访问者去重，预期为 4。 |
| B 服务申请 | 单份 Parquet，宽表 `pipeline(case_no, member_code, submitted_on, checked_on, opened_on, cohort_name)`。使用受控日期字段映射为漏斗阶段，不依赖 A 的事件列。没有访问历史；保留缺失阶段和顺序错误样本。 | 5 名提交，3 名完成审核，2 名顺序生效，首末转化 2/5=40%。有一条生效日期早于审核而不计入顺序转化。按 `submitted_on` 可计申请活跃主体，D7 访问留存明确不可计算。 |

先登记独立样本、问题、时间窗、覆盖、评分及摘要。用 SQLite 独立查询或标准库/手算生成预期，避免从生产分析器复制逻辑。安排结构不同的两个验收集，每套 12 条验收场景，覆盖上传改名和乱序、类型确认、至少一项自定义口径、持久快照、新来源能力、必做业务算子、看板与真实重算、策略及错误降级。对外发验证另外固定两个独立合成开放任务，沿预算分别实测；无授权则此部分保持未验证。V1/V2 完整保存并与新验收隔离。其他项目的真实数据不用于本计划。

### 10.2 验收与证据

1. 导入此前未登记的数据，确认 Schema、字段授权、至少一个新指标，再重启应用并复核有权限的同一快照。更换列名与文件名，用新的明确映射执行同一计算。
2. 正确显示活跃、转化和留存等受支持能力。对指标缺字段、无数据、空值及零分母说明原因。金标验证分母、日期、单位和非可加指标重新聚合。
3. 由计划生成多组件看板，实际在浏览器修改日期、维度、粒度、组件和排序。保存、重启、恢复。受影响的组件须准确重算并留下对应证据；本地下载报告能反查证据和限制。CLI、REST 和调度对核心分析做跨入口集成。
4. 执行一次多步骤经营分析。案例 A 至少复现一个独立金标经营问题（转化下滑），依据实际查询将渠道贡献与总变动对账；通过追加分析对“伙伴渠道同幅下滑”给出反驳或未能确认的结论。归因不得超出当前可观察数据。案例 B 须明确缺少回访历史。
5. 数值证据通过率、授权拒绝正确率按实测给出分母。所有必做算子和登记的适用用例须与独立金标一致，越权、伪造证据、跨快照及超限请求须全部被拒绝。保留历史全量 266 项基线、两引擎各 36 项金标、NYC 各 8 项和 V1/V2 摘要。新算子先在本地 DuckDB 验收。真实集成记录实际 calls、tokens、时延和费用。Docker 暂缓，不计入门槛。
6. 对策略独立人工评分，建议七项各 0～2 分：事实正确性、证据可追溯、业务针对性、行动可执行、区分事实和假设、说明缺数据、避免虚构原因收益及因果。拟定合格线 12/14；事实、证据以及无虚构三项均须 2 分，安全缺陷直接不通过。每项给出原始事实 ID、评分理由和分歧，报告记录两套定向场景及样本局限。

自动化覆盖 Pydantic 契约、真实引擎金标、快照事务及中断／恢复、取消与资源边界、无网络时的分析、HTTP/API 客户端、Streamlit 测试与实际浏览器。上传过大、错误字段、未授权文本出站、非法 SQL 或计划、坏文件以及过期配置均加入负面用例。每个子任务完成后在 PROGRESS 留实际命令、测试结果、未验证项和回滚／恢复方式。最终出具新增产品验收报告，由负责人决定 P5-02 是否更新为 `done`。

## 11. 负责人审批事项与风险控制

| 待确认取舍 | 推荐方案及理由 |
| --- | --- |
| 交付排序与范围 | 批准 R1、R2 → R3 → R4 → R5 顺序；必做算子依表。RFM、复购与相关性等在必做项验收后挑选，避免扩大 R5 门槛。 |
| 自定义数据与第二引擎 | 首版以 DuckDB 安全物化作为动态源默认和唯一认证引擎，保留现有 ClickHouse 能力；扩展到动态 ClickHouse 另验授权和方言一致性。 |
| XLSX | 批准轻量可选依赖与“只接无公式值表”。如需兼容已计算公式的缓存、截图或宏另立方案。 |
| 配置与资源 | 确认每份文件、进程、并发、快照保留及空间限额。配置升级需已知的版号和可验证迁移。 |
| 真实模型预算 | 是否批准新增独立分区 76 次、输入预留 622,592、输出 38,912、费用上限 US$0.24，且仅两套合成来源及限定出站字段。实际业务和其他项目数据另行授权。 |
| 验收解释 | 确认真实模型行为及策略样本门槛、人工审批责任、R5 是否必须含实时报表策略演示；未批准付费时将外部验证留为未验证。 |

主要风险为文件缓冲及压缩展开、重复关联导致扇出、时区与右截尾、权限变化后缓存错误复用、业务信息通过请求文本外泄、模型过度解释及台账不确定。分别使用分层限额和可清理 staging、关系与口径验证、日期及 cohort 独立金标、权限版本绑定与重新计算、发送审批与最少字段、结构化证据与人工审核、请求前记账及失败即停来控制。上传解析及 worker 仍是本机同账户防护，不对外提供多租户或生产级沙箱承诺。保持现有 Docker 暂缓及 P6 边界。

## 自主分析收尾专项

负责人批准 R5-R1 用扩展额度中的最多 40 次执行本轮，至少保留 16 次。已冻结并完成一次复验，真实结果见专项报告。[收尾专项与真实复验](P5_PRODUCT_EXPANSION_CLOSEOUT.md)
