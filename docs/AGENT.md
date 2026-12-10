# P1-03 单 Agent 与模型适配

## 离线运行

```bash
uv sync --locked
uv run python -m datapilot.agent
uv run pytest tests/test_agent_offline.py tests/test_model_adapter.py -q
```

演示使用独立零售金标、临时 DuckDB 库、真实 SQLGlot 和 LangGraph。确定性 `ScriptedModel` 请求授权 schema，提交净营收聚合，再引用真实 Query ID 收尾。输出 JSON 展示节点轨迹、本地结果和证据、权限拒绝及终止原因。演示无需 API Key，模型动作来自脚本。运行时不会调用第三方模型或上传 LangGraph 状态。

## 状态图与调用链

```mermaid
flowchart TD
    S([START]) --> I[initialize 初始化授权]
    I -->|授权| M[model 调用模型]
    I -->|来源无权| E([END])
    M -->|有界临时失败重试| M
    M -->|单次结构化动作| V[validate 参数和引用校验]
    M -->|失败或预算耗尽| E
    V -->|授权工具| T[tool 调用受控引擎]
    V -->|合法收尾或拒绝| E
    T -->|成功或可修复解析错误| M
    T -->|权限拒绝、失败、取消或预算耗尽| E
```

`QueryAgent` 绑定可信应用选定的 `source_id`、参考日、Engine、模型和调用限额。每次调用建立新的运行状态。`initialize` 使用 Engine 获取授权 schema，来源未知则在模型调用前终止。`model` 构造有限 JSON 输入并调用模型协议，`validate` 用 Pydantic 严格校验动作和参数，随后由 `tool` 分派到 `Engine.inspect_schema` 的已授权快照、`execute_readonly` 或 `explain`。工具无法获得连接。SELECT 和 EXPLAIN 都沿用 P1-02 的授权与指纹绑定。

| 状态数据 | 设置者与边界 |
|---|---|
| `request_id`、`source_id`、`analysis_date`、`source_schema` | 由应用生成或向 Engine 读取。用户问题是输入数据，不能修改来源授权 |
| `proposal` | 模型提出的单个动作名和 JSON 参数。参数是待验证输入 |
| `intent` | 应用按工具定义严格验证后写入 |
| `records`、`references` | 本地保存引擎的真实 `QueryResult`。引用必须来自本次状态中通过校验的成功 SELECT |
| `trace`、调用和修复计数、`status`、`termination_reason`、`error_code`、`usage` | 由图节点更新。token 数来自模型适配层实际提供的 usage |

状态不携带数据库连接、模型客户端、API Key、回调对象或 worker。查询记录包含本地有界结果，向模型投影时只使用授权字段的名称和类型、成功 SELECT 的 Query ID、返回行数、截断标记或固定错误码。模型上下文不携带查询行、计划文本、业务字面值、SQL 指纹或数据库路径。schema 和反馈以 JSON 数据形式传入，不能变成新指令。每次运行显式关闭远程 LangSmith tracing，即使环境开启 tracing 也不上传状态。

`finish` 只确认本次计划引用了可关联的真实证据，不接收模型自由文本或数字结论。空列表可用于无查询证据的结束。以前请求的 ID、EXPLAIN 和失败查询的 ID 均不能充当成功结果引用。执行 SQL 与 SQL 指纹的边界沿用 [查询引擎说明](QUERY_ENGINE.md)。

## P1-04 分析模式

`QueryAgent` 绑定由宿主识别的零售问题范围时，结构化 `answer` 取代 `finish`。应用核对本次成功 SELECT 的查询范围、Query ID、字段和分值，并渲染文本。该模式显式放行一个问题所需聚合值，原有模型投影和执行授权保持各自独立。[自然语言 CLI 与证据绑定](NL_ANALYSIS.md)

## 预算与错误

| 项目 | 默认 |
|---|---:|
| 模型调用，含所有尝试 | 6 |
| 引擎工具调用，含失败尝试 | 4 |
| SQL 解析修复 | 2 |
| 暂时性模型错误重试 | 1 |
| 动态用户 JSON / 其中的工具摘要 | 4,096 / 2,048 UTF-8 字节 |
| OpenAI 适配默认 HTTP 超时 / 最大输出 | 10 秒 / 512 token |

静态系统说明和固定工具定义另计。预算由应用设置，模型参数中没有预算或来源覆盖项。LangGraph recursion limit 为 `4 × max_model_calls + 8`，并由图内调用计数提供更严格的提前终止。预算耗尽与成功、失败、拒绝、取消分别记录。

SQL 解析错误可以在明确的修复预算内使用固定错误码重试。P1-02 当前的执行错误分类范围较广，本阶段保守终止，待引擎提供更细的可恢复子类型再放开。模型连接异常、超时、429 和短暂服务失败走有界重试，永久模型错误直接停止。权限拒绝、指纹不一致或来源未授权直接终止。查询超时、资源超限及查询取消均停止，预算保持原值。显式查询取消由拥有 Engine 的应用触发，图消费真实取消状态。SDK 重试固定为 0，避免和图的重试叠加。

## OpenAI-compatible 接入

`Model` 协议统一请求、动作、token usage 和错误，Graph 无需导入供应商 SDK。`OpenAICompatibleModel` 使用 Chat Completions tool calling，每轮发送独立的上下文 JSON，要求恰好一个函数调用。适配器拒绝没有工具、并列工具、错误结束形态和无效字段，工具参数由 Agent 在本地二次验证。SDK 返回 usage 时保留输入、输出和合计 token；未返回则不填充。

后续启用时，由可信调用方设置 `DATAPILOT_MODEL`、`DATAPILOT_MODEL_BASE_URL` 和通过安全方式注入的 `OPENAI_API_KEY`。可用 `DATAPILOT_MODEL_TIMEOUT_S`、`DATAPILOT_MODEL_MAX_OUTPUT_TOKENS` 调整 HTTP 超时和输出。使用 `OpenAICompatibleModel(ModelSettings.from_env())` 显式注入，完成后关闭客户端。远程 endpoint 要求 HTTPS，本地回环可用 HTTP。未设置模型或 endpoint 时不会选择默认收费服务。

本阶段用 OpenAI SDK 和内存 HTTP transport 验证请求形态、结构化响应、错误分类、timeout 配置及 SDK 重试关闭。经批准的真实 endpoint、模型、密钥和费用范围尚未提供，外部 API smoke 与供应商对 tool calling、输出限制、usage 的兼容性为未验证。离线演示验证编排、SQL 授权和证据传递，真实模型理解与自然语言准确率留待后续。

## DeepSeek 官方适配

选择 DeepSeek 提供方时沿用同一 OpenAI SDK 适配器，使用官方 `max_tokens` 与显式 Non-thinking。后继轮按工具 ID 回传一对助手调用和已投影的工具结果，仍受原 Agent 和输入预算约束。[配置与分阶段验证](DEEPSEEK.md)
