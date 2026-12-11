# DeepSeek 官方 API 验证

## 本地配置

在仓库根目录使用编辑器打开被 Git 忽略的 `.env`。可先执行 `git check-ignore .env` 确认。如果不想使用文件，可把同名变量注入启动命令所在的终端环境。密钥仅填在本机，不要发到聊天、写进命令行或提交。

```dotenv
DEEPSEEK_API_KEY=
DATAPILOT_MODEL_PROVIDER=deepseek
DATAPILOT_MODEL=deepseek-flash
DATAPILOT_MODEL_BASE_URL=https://api.deepseek.com
DATAPILOT_MODEL_TIMEOUT_S=10
DATAPILOT_MODEL_MAX_OUTPUT_TOKENS=512
```

将 Key 填在第一行等号后。后五行提供显式配置。选择 DeepSeek 时，模型和 endpoint 留空也会采用上述官方默认值。可指定 `deepseek-v4-pro`。两种型号的接入参数均采用 Non-thinking。DeepSeek 配置固定官方 HTTPS endpoint，使用独立的 Key，不从 `OPENAI_API_KEY` 回退。默认客户端不跟随重定向，不读取代理环境变量。原有通用适配器、ScriptedModel、CLI 和 Streamlit 的默认离线行为保持一致。[DeepSeek 官方接入指南](https://api-docs.deepseek.com/)

## 协议兼容与数据边界

DeepSeek 侧使用 `max_tokens` 控制输出，OpenAI-compatible 默认策略保持原字段。DeepSeek 的 thinking 通过 `extra_body` 显式关闭，保留必需的工具调用选择。收到多个工具调用或缺失工具 ID 的响应会被拒绝，工具 JSON 继续由应用严格校验。[Chat Completions 参考](https://api-docs.deepseek.com/api/create-chat-completion/) · [Thinking 参数](https://api-docs.deepseek.com/guides/thinking_mode/)

后续轮保留上一条助手工具调用，以及带同一 `tool_call_id` 的工具结果消息。工具结果只含 P1/P2 已批准的 Schema、元数据、单个合成净营收标量及固定反馈。保留最新调用对及当前投影，不缓存完整对话。在重复发送工具调用参数后仍检查 4 KiB 动态输入上限。数据库行、文件路径、原始数据文件、执行计划、SQL 指纹、数据库连接和密钥留在本地。普通的离线 CLI 和 Streamlit 没有向 DeepSeek 发请求的启用开关。Agent 的可复核数字继续来自实际 DuckDB 执行与证据校验。[DeepSeek 工具调用示例](https://api-docs.deepseek.com/guides/tool_calls/)

## 分阶段执行

只有在本阶段调用、输出 Token 与费用预算已明确批准后才运行相应命令。使用终端环境时省略 `--env-file .env`。

```bash
uv run --env-file .env python -m datapilot.llm.deepseek_verify smoke \
  --allow-paid --max-requests 1 --max-output-tokens 32
```

Smoke 发送固定的短文本，验证认证后的模型响应及是否有可统计的 usage。一共尝试一次。SDK 自动重试关闭。

```bash
uv run --env-file .env python -m datapilot.llm.deepseek_verify agent \
  --allow-paid --max-requests 10 --max-output-tokens 512
```

Agent 验证须等待 Smoke 通过和独立授权。第一问核对最近三完整月净营收 380 元，第二问核对最近一完整月净营收 140 元。两问要求模型调用 Schema、提交供验证的固定 SQL，并引用真实聚合结果。第三问通过已绑定的 P2 语义工具验证 380 元总量和渠道拆解。任一前置用例失败立即结束。固定 SQL 用于验证函数协议及执行链，开放问题 SQL 生成准确率需另行评估。权限、API 错误和预算耗尽由自动化测试离线验证。

输出仅包含 HTTP 错误状态、调用次数、输入与输出 usage、成本估算、用例值和 Query ID。成本估算使用官方峰值单价，按已报告输入的缓存命中/未命中和输出 Token 分项计算。没有 usage 的请求单独计数，估算只覆盖已返回的 usage。2026-12-10 查询的 Flash 峰值单价为每百万 Token 输入命中 US$0.006、未命中 US$0.30、输出 US$1.20。费用以服务商用量结算为准。[官方价格](https://api-docs.deepseek.com/quick_start/pricing/)

## 离线复验

```bash
uv run pytest tests/test_deepseek.py tests/test_model_adapter.py
```

测试使用 OpenAI SDK 的内存 HTTP transport，真实 LangGraph、SQLGlot 和 DuckDB。测试进程只使用固定的占位凭据，所有响应均由本地 transport 提供。

## P4 收尾时的验证准备（历史）

官方文档确认 `deepseek-flash` 和 `deepseek-v4-pro` 支持 Thinking、Non-thinking 与工具调用。DataPilot 固定 Non-thinking，目前只验证该模式的离线协议。CLI 和 Streamlit 产品入口保持离线，收费验证只通过显式入口执行。适配器在发送前限制 DeepSeek 请求体为 8 KiB。

当时待验证真实模型的业务计划选择。模型根据固定的合成问题选择注册指标和月份，应用验真后才执行真实引擎查询。人工金标用于对账。后续实际预算和验证结果见下文。

## P4.5-01 首次套件记录 · 2026-12-11

密钥在用户本地修改后通过 `uv --env-file .env` 加载。文件权限 600，当前未跟踪，该路径未出现在所有本地分支的 Git 历史。应用只显示变量加载状态。固定使用官方 Flash Non-thinking、直连 HTTPS。真实执行通过一次性审计路径，记录发送前计数、实际 JSON 体积及供应商 usage。最大实际 JSON 请求 4,694 B。

| 项目 | 实际请求 | 输入 tokens | 输出 tokens | 实际结果 |
|---|---:|---:|---:|---|
| A | 1 | 9 | 1 | HTTP 200，回复 `OK` |
| B1 | 7 | 7,373 | 479 | 函数调用成功，四次工具回传的 ID 匹配。净营收为 380 CNY 和 140 CNY，渠道 230 / 90 / 60 CNY |
| B2 | 1 | 426 | 50 | HTTP 200 并返回 `select_plan`，应用返回 `model_invalid_response` 并停止 |
| 合计 | 9 | 7,808 | 530 | 供应商 usage 齐全，其中 3,200 输入 tokens 命中缓存 |

按官方峰值计价估算 **US$0.0020376**，该数值来自 usage 和计价公式。B1 近三月及近一月对应 Query ID 为 `0a5a6917ba2647a6a218419fc3869c40` 和 `14f9c53cfd5e4dda86a0505a09671e0a`，均经过现有查询证据绑定。渠道分析通过 VerifiedReport 全部声明验证。

B2 未形成通过校验的模型计划或结果。首次审计只保留了工具名，无法回溯拒绝是响应形态还是指标标识不匹配。后续离线修改给计划工具加入注册指标 ID 枚举，明确月份须为整数，并仅记录通过白名单的计划字段及有限错误诊断。现有授权余量三次，原 B2 路径仍需四次。补测需新授权并沿用预算闸门。正式评估、消融和真实模型准确率仍未验证。[本地脱敏审计](../logs/p45/deepseek-real.jsonl) · [官方计价](https://api-docs.deepseek.com/quick_start/pricing/)

## B2 独立补测通过 · 2026-12-11

负责人已最终验收 A、B1 和 B2，P4.5-01 为 `done`。本次证据来自补测提交 `2252b1b`。P5 评估使用独立预算及新授权。[P5 执行方案](P5_EXECUTION_PLAN.md)

本轮 `.env` 通过显式配置加载，文件权限 `600`。A 与 B1 直接复用已验收结果。B2 的独立预算最多 4 次、2,048 输出 tokens、US$0.015。每次上限 512 输出 tokens 和 8,192 B 请求 JSON，费用按每次预留 8,192 输入 tokens 计算，四次峰值预留 US$0.012288。独立审计文件以独占模式创建，每次发送前写入尝试并落盘。缺 usage、认证失败、参数校验失败或预算不足都会停止。日志只保留已校验计划、允许的工具名及已知字段的错误类型，SQL 原文、未校验字段值、原始回复和凭据留在审计之外。

模型收到固定自然语言问题、参考日 `2025-05-15`、来源指标名称及受控函数契约。第一个响应调用 `select_plan`，模型选择已注册指标、分析类型、日期窗口和维度。应用严格校验参数，再从实际选值构建 `Study`。第二个响应调用 `analyze_metric({})`，真实语义层编译 SQL，DuckDB 受控执行，应用验证全部报告声明。人工金标仅用于最后比对。

| 问题 | 模型通过校验的计划 | 金标与实测 | 总计 Query ID |
|---|---|---|---|
| 最近三个完整月净营收 | `net_revenue`，`total`，`[2025-02-01, 2025-05-01)`，`dimension=null` | 380 CNY，声明与证据通过 | `1380b02ce21a4171aabad4766c297816` |
| 最近一个完整月行程收入 | `trip_revenue`，`total`，`[2025-04-01, 2025-05-01)`，`dimension=null` | 80 USD，声明与证据通过 | `40318fadc09b4629b443f49a6f368cd4` |

月度序列 Query ID 分别为 `ce6e22136ccc45e891d14bce52c2fd0c` 和 `d5c11ad62e904b62b7208f827dad5c6c`。两条总计查询与各自月度序列绑定同一来源快照。四条证据均为 `ok`，均有执行 SQL 的 SHA-256。三个月出行金标 150 USD 对应不同窗口。

本轮 4 次 HTTP 200，供应商报告 1,903 输入 tokens（384 缓存命中）及 267 输出 tokens。最大请求 JSON 为 1,948 B。基于官方 Flash 峰值单价估算 US$0.000778404。与初次套件合计 13 次、9,711 输入（3,584 缓存命中）、797 输出，估算 US$0.002816004。以上为用量估算，账单金额以供应商结算为准。真实验证仅覆盖这两个合成问题及此前 A/B1。从旧审计无法确定原 B2 拒绝具体成因，真实模型总体准确率和正式消融未测。[本地补测审计](../logs/p45/b2-retest.jsonl) · [官方费率](https://api-docs.deepseek.com/quick_start/pricing/) · [官方工具调用](https://api-docs.deepseek.com/guides/tool_calls/)

## P5-02 产品试用

`DATAPILOT_ENABLE_DEEPSEEK=1` 允许显式选择产品模式。必须使用已授权的两个合成示例，固定参考日 2025-05-15。使用既有 `logs/p5/budget.sqlite` 的 `product` 分区，最多 8 次试用，每次最多 1 请求、512 输出 tokens。官方 Flash Non-thinking，无 SDK 重试。模式选择受宿主授权约束，API 密钥仍在本机环境。NYC 来源和不匹配的题目在创建模型前被拒绝。冻结 V1/V2 用量独立保存。[完整命令](PROJECT_GUIDE.md#真实模型的本机开启) · [实际试用统计](P5_DELIVERY.md)
