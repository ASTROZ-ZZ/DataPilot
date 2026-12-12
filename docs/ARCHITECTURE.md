# 技术架构 v0.1（拟定）

```mermaid
flowchart TD
 UI[Streamlit / later FastAPI] --> G[LangGraph Agent]
 G --> M[Schema + Metric Registry]
 G --> T[Typed Tool Registry]
 T --> V[SQL Policy / Budget]
 V --> Q[Application Query ID]
 Q --> E[Query Engine Interface]
 E --> D[DuckDB + Parquet]
 E --> C[ClickHouse later]
 T --> A[Deterministic Analytics]
 A --> R[Evidence Store / Verification]
 E --> R
 R --> G
 G --> O[Answer / Chart / Report]
```

## 模块边界
```text
src/datapilot/
  cli.py         offline retail ask
  agent/         state.py graph.py nodes.py tools.py analysis.py
  llm/           models.py adapter.py
  semantic/      models.py registry.py retrieval.py
  engine/        models.py catalog.py ingest.py sql_policy.py duckdb_engine.py
  tools/         registry.py sql.py metrics.py analytics.py charts.py
  validation/    sql_policy.py evidence.py
  reporting/     report.py
  workflows/     jobs.py
  config.py
app/             streamlit_app.py
api/             main.py (P4)
configs/         metrics/*.yaml sources.yaml
scripts/         generate_demo.py prepare_data.py
benchmarks/      cases/ runner.py results/
tests/           unit/ integration/ fixtures/
```

## 接口契约
- Engine: inspect_schema(source_id) -> SourceSchema；execute_readonly(QueryRequest) -> QueryResult；explain(QueryRequest) -> QueryResult。执行与 EXPLAIN 共用单语句 AST、表列授权及资源策略。引擎只接受经过策略验证的查询和注册数据源。
- P1-02 QueryRequest 只接受 source_id 和 sql。DuckDBEngine 从可信配置取得预算，验证后为执行生成 Query ID。失败样本有独立记录 ID。QueryResult 包含列、受限行和 QueryEvidence，后续阶段再增加参数绑定及 request_id 等应用字段。
- MetricDefinition: id, version, label, description, source_id, grain, expression or approved template, time_column, allowed_dimensions, filters, join_contract, unit。
- AnalysisRequest: question, source_id, session_id, optional period；AnalysisResponse: status(ok/partial/clarification/error), answer, evidence_ids, chart_spec, warnings, trace_id。
- P1 最小查询证据包含 query_id、source_id、实际执行 SQL 的安全表示或指纹、可确认的数据范围、执行状态、时间与受限结果。证据由应用从引擎结果生成，模型依据真实工具结果撰写分析。
- P2 Evidence 在 P1 记录上增加 evidence_id、指标版本、可审计的脱敏参数、时间范围、结果摘要及数字复核状态。发布数字时校验证据引用与受限结果是否匹配，无法核实则明确降级。

## Agent 状态机

P1-03 实际执行 initialize → model → validate → tool，再按确定性规则进入下一轮、收尾或终止。工具以应用绑定的来源调用 Engine。真实 QueryResult 进入本地状态，模型只接收受限 schema、元数据和固定反馈。输出引用需匹配同一次请求成功的 SELECT。完整分析规划及证据综合留给后续任务。[已实现状态图和节点职责](AGENT.md)

P1-04 的 CLI 由宿主绑定固定零售问题范围。图用结构化 `answer` 收尾，宿主核对本次成功 SELECT 的原始查询范围、真实字段及整数分值。Engine 继续负责 SQL 授权。CLI 从受验证的声明渲染中文，并展示执行指纹。

规划中的完整流程为 START → interpret → retrieve_context → plan → tool_call → validate/execute → verify → synthesize → END。歧义转 clarification。只有可恢复的查询错误进入 repair（≤2 次），权限或安全错误终止当前查询路径，预算耗尽输出 partial/error。每轮工具调用计数，验证失败的结果标为不可确认。追问沿用 source_id、时间和指标上下文，用户可覆盖。MVP 用本地会话保存状态。对 LLM 使用结构化输出并验证 schema。

## 数据执行
P1-02 优先验证可信导入与受限执行分离。可信导入阶段从已注册的 CSV/Parquet 分批物化为 DuckDB 表。查询侧使用只读连接，限制外部文件、网络、扩展和有副作用的函数，并配置结果行数、执行时间、内存、线程与临时磁盘策略。执行与 EXPLAIN 都经过同一授权入口。超时必须真实取消查询或终止受限 worker。SQL 聚合下推数据库，模型仅接收授权的受限聚合数据。安全的 Parquet 直接查询待后续验证。ClickHouse 使用只读账号与 max_execution_time、max_memory_usage、max_result_rows 等服务端限制。实际配置须按版本验证。

P1-02 的可信导入结束后原子发布新 DuckDB 文件。受限查询使用可终止并回收的工作进程，连接只读且锁定资源和外部访问配置。SQL 在授权 schema 中绑定，物理扫描只投影授权字段。结果与证据共同返回，证据保存原始和实际执行 SQL 的指纹。[实现与限制](QUERY_ENGINE.md)

## 商业分析

P2-01 通过 Pydantic 校验声明式 TOML 指标。编译器检查注册源授权字段与事实 PK/FK，生成受控 SQL，结果保留精确的聚合分子和分母。

当前工具实现完整月趋势、周期比较、维度拆解及贡献分析。维度贡献 = 本期分组值减上期分组值，补齐缺失分组，总贡献核对总差额。比率及去重指标在目标粒度重新计算。通用数据质量与描述统计见待审批的产品扩展方案。

## 失败与可观测性
错误码 INVALID_SQL / FORBIDDEN / TIMEOUT / MISSING_METRIC / DATA_QUALITY / BUDGET / MODEL_UNAVAILABLE；只重试可恢复错误；禁止绕过安全策略。日志记录 trace、工具名称、耗时、状态、token（若供应商提供），脱敏，不记录密钥及原始敏感行。

P2-03 在单次执行的证据台账中保存真实 QueryResult。发布前按预编译查询重算分析计划、周期与所有派生值，拒绝跨次引用、无证据结果、公示单位和舍入差异。Markdown 导出只包含验证后的数字、语义版本、Query ID 和指纹。

工作台与 CLI 复用应用服务。可信宿主将结构化 Study 绑定到原 LangGraph 的分析工具，按注册目录选择本地源，经过同一个 SQL 编译与证据台账。合成出行仅增加数据契约、加载入口、指标定义和金标。

P3-01 增加订单按月分区 Parquet 的可信导入和布局实验。受限 worker 继续仅查询物化库。宿主侧分区扫描与受控查询分别测量。[存储与规模验证](P3_STORAGE.md)

P3-02 让可信宿主选择 DuckDB 或 ClickHouse，复用同一 Engine Protocol、语义注册表及证据台账。ClickHouse 先从已校验的快照分批物化，再授权独立只读账号。适配器在共享 AST 与表列授权之后转译。服务端取消通过可信控制连接核对 Query ID。应用默认继续使用 DuckDB。[本机部署与边界](P3_CLICKHOUSE_PLAN.md)

P4-01 在授权来源内提供 SQLite FTS5 检索。知识引用提供背景，指标登记项决定可执行计算，查询证据进入验证台账。LangGraph 将检索域绑定到应用来源，模型不接收原始检索文本。[知识检索](KNOWLEDGE.md)

P4-02 的 ApplicationService 共用 CLI、Streamlit 与 FastAPI 的分析编排。FastAPI 的数据源与引擎选项来自应用白名单。请求、分析、Agent 与查询通过脱敏结构化事件关联，响应只发布通过验证的业务值及引用。[本机 API 与容器](API.md)

P4-03 的本地任务以明确的时区、频率与分析窗口调用同一应用服务。SQLite 记录执行和重试事件，进程锁约束单写入，报告以目录为单位发布。告警阈值使用验证过的变化率。[本地报告任务](JOBS.md)

### P5-02 产品路径

宿主决定数据源、引擎和模型模式。产品服务沿用受控离线分析、R1 计划及本地 NYC 统计。真实模型只接受两个固定合成问题，使用继承的出站与台账约束；NYC 统计复用本机查询证据与已验证样本逻辑。四个入口复用 ApplicationService。 [架构与调用图](TECHNICAL_REPORT.md#4-系统架构)


### P5-02 自定义分析工作台

产品侧通过受控导入发布不可变数据快照，另行保存指标和授权版本。ApplicationService 接收声明式指标、算子、看板和分析计划，统一调度只读引擎及发布前证据验证。新计划的跨任务证据限定同一次运行，绑定实际窗口、快照、口径和查询指纹。数据接入起步于本地 DuckDB，既有 ClickHouse 产品绑定保留。出站授权独立于数据访问权限。已交付的两个合成试用入口和冻结实验继续使用原契约。真实模型在扩展图每轮只能选择一个已声明工具。后续动作由 `choose_next` 的结构化分支表达。预算或证据不足时保留已验证任务和部分完成状态。辅助手动策略从明确选定的已验证聚合中选择行动和引用，仍需人工审核。[扩展技术方案](P5_PRODUCT_EXPANSION_PLAN.md) · [复验](P5_PRODUCT_EXPANSION_ACCEPTANCE.md)

### 自主报告收尾

模型先声明必要分析。确定性检查只认可同源同快照、按窗口及注册口径取得的查询证据。报告预留独立于探索调用。模型报告使用本次 task ID 引用，数值由已验证查询输出。[收尾专项与真实复验](P5_PRODUCT_EXPANSION_CLOSEOUT.md)

### 业务事实和策略报告

已通过 Evidence Validation 的同源、同快照、同窗口查询结果进入本次运行的事实注册表。每项事实携带指标版本、维度、值、查询证据以及派生变化的输入与分母。引用集合来自模型已获准看到的观测。只有一个合格事实时，宿主可将它绑定为追加任务的依据；有多个事实时工具只接收本轮事实 ID。执行器把有效引用解析回原任务和查询证据，业务指标 ID 和监控指标与之独立。

模型继续决定分析、后续任务、经营判断及行动。Markdown 中的业务数值、比较窗口与 Query ID 由宿主读取已验证事实生成。报告保持事实、判断、假设、行动和数据限制，继续对未经证据支持的数字、强因果及虚构收益失败关闭。JSON 保存事实及参考，Markdown 提供可读输出。

### F3 覆盖与缺失值约束

内置语义注册表的 coverage 和自定义来源的可选 `coverage[time_field]` 是数据完整性声明，不能从最早或最晚记录推断。计算层区分计数空期零值、字段 NULL、零分母及覆盖不足，并将口径和覆盖状态传给看板和报告。不可计算结果不注册为已验证事实。模型外发过滤不传送新增的本地 scope 对象。见 [数据正确性说明](F3_DATA_CORRECTNESS.md)。
