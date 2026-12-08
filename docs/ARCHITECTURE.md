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
  agent/         state.py graph.py planner.py nodes.py
  llm/           provider.py
  semantic/      models.py registry.py retrieval.py
  engines/       base.py duckdb_engine.py clickhouse_engine.py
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
- Engine: inspect_schema(source_id) -> SchemaCatalog；execute_readonly(QueryRequest) -> QueryResult；explain(QueryRequest) -> PlanSummary。执行与 EXPLAIN 共用单语句 AST、表列授权及资源策略。引擎只接受经过策略验证的查询和注册数据源。
- QueryRequest: source_id, sql, params, max_rows, timeout_s, request_id, query_id；QueryResult: query_id, columns, rows (bounded), elapsed_ms, truncated, evidence_id, error_code。request_id 用于关联整个应用请求，query_id 用于关联单次实际查询。应用授权后、执行前生成 Query ID，模型不得指定。失败的执行可记录状态，但不能作为支持数字的成功证据。
- MetricDefinition: id, version, label, description, source_id, grain, expression or approved template, time_column, allowed_dimensions, filters, join_contract, unit。
- AnalysisRequest: question, source_id, session_id, optional period；AnalysisResponse: status(ok/partial/clarification/error), answer, evidence_ids, chart_spec, warnings, trace_id。
- P1 最小查询证据包含 query_id、source_id、实际执行 SQL 的安全表示或指纹、可确认的数据范围、执行状态、时间与受限结果。证据由应用从引擎结果生成，模型依据真实工具结果撰写分析。
- P2 Evidence 在 P1 记录上增加 evidence_id、指标版本、可审计的脱敏参数、时间范围、结果摘要及数字复核状态。发布数字时校验证据引用与受限结果是否匹配，无法核实则明确降级。

## Agent 状态机
START → interpret → retrieve_context → plan → tool_call → validate/execute → verify → synthesize → END。歧义转 clarification。只有可恢复的查询错误进入 repair（≤2 次），权限或安全错误终止当前查询路径，预算耗尽输出 partial/error。每轮工具调用计数，验证失败的结果标为不可确认。追问沿用 source_id、时间和指标上下文，用户可覆盖。MVP 用本地会话保存状态。对 LLM 使用结构化输出并验证 schema。

## 数据执行
P1-02 优先验证可信导入与受限执行分离。可信导入阶段从已注册的 CSV/Parquet 分批物化为 DuckDB 表。查询侧使用只读连接，限制外部文件、网络、扩展和有副作用的函数，并配置结果行数、执行时间、内存、线程与临时磁盘策略。执行与 EXPLAIN 都经过同一授权入口。超时必须真实取消查询或终止受限 worker。SQL 聚合下推数据库，模型仅接收授权的受限聚合数据。安全的 Parquet 直接查询待后续验证。ClickHouse 使用只读账号与 max_execution_time、max_memory_usage、max_result_rows 等服务端限制。实际配置须按版本验证。

## 商业分析
固定函数：trend、period_compare、dimension_contribution、data_profile；维度贡献 = 本期分组值减上期分组值，补齐缺失分组；总贡献须等于总差额（容差内）。比率及乘积指标采用明确分解公式，不将相关性当因果。图表只接收验证过的表格与有限声明式规格。

## 失败与可观测性
错误码 INVALID_SQL / FORBIDDEN / TIMEOUT / MISSING_METRIC / DATA_QUALITY / BUDGET / MODEL_UNAVAILABLE；只重试可恢复错误；禁止绕过安全策略。日志记录 trace、工具名称、耗时、状态、token（若供应商提供），脱敏，不记录密钥及原始敏感行。
