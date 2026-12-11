# 测试与验收
| 类别 | 必测内容 |
|---|---|
| 单元 | metric parser、日期边界、零基数、SQL policy、图表规格 |
| 查询安全 | 对执行与 EXPLAIN 验证同一授权范围，覆盖写入、多语句、外部文件和网络、扩展及未授权表列；权限或安全拒绝后终止查询路径 |
| 数据正确性 | JOIN 扇出、重复订单、退款、null、日期时区、非加性指标、独立金标 |
| Agent | mock LLM 工具选择、状态转移、可恢复查询错误的修复上限、预算耗尽、歧义澄清、提示注入 |
| 证据 | P1 验证 Query ID 对应真实工具结果，且失败结果未被引用为事实；P2 验证指标版本、证据引用、数字复核和降级 |
| 集成 | 真 DuckDB 文件、真实 API（需授权密钥）、ClickHouse 后续，分别记录 skip |
| UI | 数据源切换、追问、图表与导出、无数据/错误提示 |
| 资源 | 查询超时真实停止、输出上限、内存限制、无外部副作用 |

## 金标例子
订单 A 支付 10,000 分、退款 2,000 分，订单 B 支付 5,000 分、退款 0，两笔归同一付费用户，取消订单 C 不计。预期支付总额 150 元、净营收 130 元、有效订单量 2、客单价 75 元、退款率 2/15、付费用户数 1。按支付毛额的候选口径，人均付费金额为 150 元；P2-01 确认最终公式并冻结金标。为 A 添加两个明细行，关联后净营收仍须为 130 元。新增和消失渠道的贡献之和须等于总体差值。

## 验收规则
使用锁定环境运行 `uv sync --locked`、`uv run pytest`、`uv run ruff check .` 和 `uv run ruff format --check .`。每项任务附退出码、测试数量及失败或跳过原因。离线 mock 只验证受控行为，真实集成缺密钥时标为未验证。用户确认前状态为 review。[分阶段标准](BENCHMARK.md)

P1-01 使用两套独立数据。手写 CSV fixture 和手算 `expected.json` 由标准库 SQLite 查询复核，覆盖完整月、零分母、渠道增减和事实 JOIN 扇出。生成器集成测试在临时目录生成真实 CSV 与 Parquet，验证可复现性、行数、字段类型、键关系、日期和金额，逐表回读两种格式对比业务记录。[零售数据使用说明](RETAIL_DATA.md)

P1-02 使用 `uv run pytest tests/test_duckdb_engine.py` 运行真实 DuckDB 集成测试。覆盖原子发布、CSV/Parquet 查询一致、列授权、普通 EXPLAIN、截断、非法输入、内存压力及证据。超时测试在小型生成表上执行受限 JOIN，断言工作进程进入执行后收到终止、PID 已回收且下一条查询成功。独立金标对照订单粒度 380 元与扇出示例 560 元。[查询引擎使用说明](QUERY_ENGINE.md)

最终安全复验增加真实 IPC 的 SQL 指纹不匹配用例，分别覆盖 SELECT 和 EXPLAIN。SQLGlot 拒绝表函数、外部读取、元数据、通配符、CTE 遮蔽、未授权嵌套引用、多语句、配置变更和管理语句。合法 CTE、关联子查询及列引用继续通过。测试读取真实 worker 的连接配置，并验证同配置的原生连接无法重新启用锁定选项。

```bash
uv run pytest tests/test_duckdb_engine.py -vv -s -k 'twenty_consecutive or explicit_cancel or worker_observes'
```

连续超时测试从真实 STARTED 标记起使用 0.2 秒执行子预算，并保留 10 秒端到端上限；另外验证在执行前已达截止的 worker 也会回收。此命令在同一引擎连续发出 20 次超时查询，逐个核对执行标记、退出码、PID 与 waitpid，再检查合法查询恢复及文件集合。命令同时运行显式取消后的恢复与 worker 配置探针。测试作用范围为本地合成数据与当前平台。

P1-03 的模型适配测试使用真实 OpenAI SDK 与内存 transport，覆盖配置和请求、响应解析、token usage、失败分类、无 SDK 重试和日志检查。Agent 测试使用真实 LangGraph 与确定性模型。真实 SQLGlot/DuckDB 金标测试验证授权 schema、净营收 380 元、真实证据引用和拒绝后的终止。个别 Engine 错误 route 用受信任的替身测分支，其余查询集成与 P1-02 保持真实。外部模型 API smoke 独立记录为未运行。[离线演示和测试命令](AGENT.md)

P1-04 用 `uv run pytest tests/test_nl_analysis.py -q` 验证真实 LangGraph、SQLGlot、DuckDB 和独立零售金标。覆盖完整期 380 元、最近完整月 140 元、线上 230 元、null 无数据、安全拒绝、失败及历史证据、实际值和字段校验、560 元错误粒度、模型投影及有界修复和递归保护。真实外部模型 API smoke 独立记录为未运行。[CLI 验收用例](NL_ANALYSIS.md)

P2 新增真实语义、商业分析、证据、出行和 Streamlit AppTest。基础环境可以跳过界面两类测试，完整验收须执行 `uv sync --locked --extra ui` 再运行 `uv run pytest`。确定性评估运行 `uv run python -m datapilot.evaluation --output logs/p2-evaluation.json`，覆盖两个独立金标、计划组合、时间、贡献、粒度错误和安全拒绝。

P3-01 增加 7 个规模布局用例，覆盖文件摘要、分区日期、路径和符号链接拒绝、失败清理、双布局指标对账及外部访问限制。全量 201 项与离线独立金标 36/36 通过。[复现方法](P3_STORAGE.md)

P3-02 在回环 ClickHouse 运行 11 个专项测试。覆盖金标、物化后查询、只读表列授权、文件与网络表函数拒绝、共享 SELECT/EXPLAIN 策略、有界结果、原生内存拒绝、原生及客户端超时、按 Query ID 取消和后续恢复。两引擎另外各运行 36 个独立金标。[运行配置](P3_CLICKHOUSE_PLAN.md)

P3-03 增加两项 runner 回归，验证失败留在分母及已写样本的断点复用。最终双引擎各 36/36 独立金标，包含 UI、DeepSeek 离线及真实 ClickHouse 的全量复验 214 项通过。[基准命令](P3_MULTI_ENGINE.md)

P4-01 运行知识检索独立评估与三个专项测试，覆盖域隔离、索引更新、版本指纹、未命中和冲突文本。冲突测试经过实际 LangGraph 与 DuckDB 执行验证。[复现命令](KNOWLEDGE.md)

P4-02 API 测试覆盖 OpenAPI、授权、请求大小、并发、超时、取消信号、证据与日志脱敏。另启动真实回环 HTTP 检查两引擎分析。Docker 运行验证待运行时。[复现](API.md)

P4-03 专项验证受控时钟与时区、真实 DuckDB 报告对账、重复和配置冲突、可控停止和超时、不足基期、固定阈值及有限重试。异步处置用受控测试替身。分析计算使用真实引擎。[报告示例与命令](JOBS.md)

P4.5 复验保留 P4 基线。全量 238 项通过，两个引擎各 36/36。真实 NYC 双引擎验收核对 100,000 条样本的全量与按日汇总；DeepSeek 实际通过 A/B1，B2 在本地校验失败后停止。B2 契约收紧后专项 42 项通过，未追加外部请求。[模型验收](DEEPSEEK.md) · [NYC 验收](NYC_TAXI.md)

### P5-02 最终集成

在新 uv 环境使用真实回环 ClickHouse 完成 266/266，双引擎独立金标各 36/36 与 NYC 各 8/8。浏览器、CLI、真实 HTTP 和调度实际试用有独立结果。常规 pytest 不发供应商请求；P5-02 三次付费验证单列。历史评估结果提供离线评分回放。[命令、范围及过程](P5_DELIVERY.md)
