# P4.5 系统集成与验证

2026-12-11。P4.5 已通过负责人最终验收。P4.5-01 和 P4.5-02 均为 `done`，P4.5-03 Docker 实际运行为 `deferred`。这三个补充项在原有 19 项正式任务计数之外。最终补测提交为 `2252b1b`，全量回归 245 项通过，DuckDB 和 ClickHouse 各 36/36，ClickHouse 临时服务已回收。P5-01、P5-02 等待方案审批。[最终回归](../logs/p45/b2-final/) · [任务清单](TASKS.md) · [P5 执行方案](P5_EXECUTION_PLAN.md)

## P4.5-01 DeepSeek 真实 API

### 本地配置

在仓库根目录检查忽略规则。已有 `.env` 时只编辑必要字段。文件不存在时，可先从 `.env.example` 初始化，并使用仅当前用户可读写的文件权限。

```bash
git check-ignore .env
if [ ! -e .env ]; then (umask 077; cp .env.example .env); fi
chmod 600 .env
```

在本机编辑器填入以下字段。将第一行等号后替换为真实 Key。Key 只通过环境变量供适配器使用。

```dotenv
DEEPSEEK_API_KEY=
DATAPILOT_MODEL_PROVIDER=deepseek
DATAPILOT_MODEL=deepseek-flash
DATAPILOT_MODEL_BASE_URL=https://api.deepseek.com
DATAPILOT_MODEL_TIMEOUT_S=10
DATAPILOT_MODEL_MAX_OUTPUT_TOKENS=512
```

命令显式使用 `uv run --env-file .env`。表中的输出上限由 CLI 参数覆盖 `.env` 默认值。复用现有 OpenAI-compatible Chat Completions 与 Non-thinking 实现。批准后先用本地 transport 复核配置，不打印环境变量及请求体。[现有配置及协议](DEEPSEEK.md) · [官方计价](https://api-docs.deepseek.com/quick_start/pricing/) · [官方工具调用](https://api-docs.deepseek.com/guides/tool_calls/)

### 调用、费用与数据审批

| 顺序 | 入口 | 预计成功路径请求 | 硬请求次数 | 单请求输出上限 | 验证 |
|---|---|---:|---:|---:|---|
| A | `smoke` | 1 | 1 | 32 tokens | 官方认证、固定回复和可读的用量 |
| B1 | `agent` | 7 | 7 | 512 tokens | 授权 Schema，函数 JSON，匹配 `tool_call_id` 的多轮消息，真实 SQL 与查询证据 |
| B2 | `decisions` | 4 | 4 | 512 tokens | 模型分别为零售及出行选择指标与完整月数，并调用已授权的分析工具 |

A、B1、B2 已按顺序授权。A 通过再运行 B1，B1 通过再运行 B2。总共最多 12 次请求和 5,664 输出 tokens，失败尝试计入限额。现有适配器对每条 DeepSeek 请求的紧凑 JSON 表示限制 8 KiB。执行前用内存 transport 复核实际发送边界。输入采用预算估算，固定 Smoke 预留 256 输入 tokens，B 预留每请求 8,192 输入 tokens，B 合计 90,112。它们是保守计价假设，真实输入量按供应商 usage 记录。执行前核对费率并按已消耗用量加下一次请求预留做放行，遇缺用量、认证失败、429、协议异常或预算不足即停止。SDK 禁止重试，执行前核对并关闭验证图自动重试。任何额外尝试重新审批。

按 2026-12-11 官方 Flash 峰值、全输入未命中 US$0.30/百万 tokens、输出 US$1.20/百万 tokens 算，Smoke 估算 US$0.0001152，B 估算 US$0.033792。**申请 A 费用上限 US$0.001，B 合计 US$0.039，全轮申请上限 US$0.04。** 这由执行前预算检查和本地计数控制，供应商实际结算仍以官方用量为准。若要求供应商侧绝对封顶，先确认其支持的限额或独立余额可以满足，再发送请求。

允许外发固定的合成问题、参考日、合成来源已授权的表列与指标名称、已审定合成 SQL、最小工具参数、合成聚合标量、对应 Query ID 和工具协议所需元数据。API Key 仅发给官方 HTTPS 端点作认证。业务明细、NYC 样本、路径、连接凭据及原始日志留在本地。日志保留用例 ID、状态、请求次数、usage、估算费用及证据 ID。金额对照以当前人工金标为准。

B1 验收最近三完整月 380 CNY、最近一完整月 140 CNY、按渠道合计 380 CNY。固定已审查 SQL 用来验协议和执行链。B2 须核对模型主动选择的指标与月份是否正确，并通过真实 P2 验证链得到零售 380 CNY、出行 80 USD。记录预绑定 SQL 验证和模型选计划的结果。批准完整顺序后统一从预算台账入口执行：

```bash
uv run --env-file .env python -m datapilot.llm.deepseek_verify suite --allow-paid \
  --audit logs/p45/deepseek-approved-run.jsonl
```

套件要求新的本地审计文件。实际执行已在 logs/p45/deepseek-real.jsonl 留存，不得沿用示例重新发送 A/B1。本轮 A/B1 实测通过，B2 首次计划回复没通过本地校验，九次尝试后停止。现有余量只有三次，原 B2 独立路径需要四次。重新执行 B2 需单独授权。[真实验收记录](DEEPSEEK.md)

负责人随后验收 A 和 B1，并批准 B2 独立补测，限 4 次、2,048 输出 tokens、US$0.015，沿用同一官方 Flash 端点、Non-thinking、单次 8 KiB 和合成内容边界。实际执行使用 `decisions_retest --allow-paid --audit logs/p45/b2-retest.jsonl`，该入口只执行 B2 并要求新的审计文件。原授权已执行完毕，新增真实请求须重新授权。模型自行选择 `net_revenue` 和 `trip_revenue`、总计类型、完整月日期边界及空维度。两场景校验通过，实测 380 CNY 和 80 USD。四次请求耗用 1,903 输入及 267 输出 tokens，峰值费率估算 US$0.000778404。P4.5-01 转 `review`。[真实计划和证据](DEEPSEEK.md#b2-独立补测通过--2026-12-11)

## P4.5-02 NYC TLC 真实公开数据

### 来源与授权

选择 TLC 官网的 **2025 年 1 月 Yellow Taxi Trip Records Parquet**。2026-12-11 对官方分发地址只发 HEAD，返回 HTTP 200、59,158,238 B（56.42 MiB），ETag 为 `"3f99a46606c0c7e76a386f81167d8e15-12"`，与前轮留存的官方文件尾一致。文件尾显示 3,475,226 行，四个行组分别为 1,048,576、1,048,576、1,048,576 和 329,498 行。已测行级 API 为 403。完整文件低于 100 MiB，行组均大于最终样本上限。[官方发布目录](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page) · [官方 Parquet](https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_2025-01.parquet) · [此前核验](NYC_TAXI.md)

申请只下载这个月这一个文件，**总数据传输最多 100 MiB**，允许本地流式扫描整月 **3,475,226** 条记录。最终持久化业务样本最多 **100,000** 条，负责人批准在 Git 忽略目录保留整月原件及最终样本。下载限制域名及 HTTPS，锁定 HEAD 的文件版本与长度，按实际接收字节累计。只在 ETag 一致并有剩余预算时续传。同月对象变更时停下复核，不自动换月份或重新全量下载。记录 URL、ETag、长度、实际字节、时间和 SHA-256。开放数据可能修订，源文件与修改链应可追溯。[纽约市公开数据政策](https://cityofnewyork.github.io/opendatatsm/publicpolicies.html) · [纽约市使用条款](https://www.nyc.gov/main/terms-of-use)

### 采样、质量和资源

1. 用 PyArrow 按批仅读接客时间、`fare_amount` 和 `total_amount`。接客时间按纽约当地日期截断，过滤到 `[2025-01-01, 2025-02-01)`。不持久化精确时间。区分缺失或非法日期、缺失或非有限金额、负金额及金额精度异常，保留分类计数。负金额可能是冲销或更正，首轮正向收费指标排除并单列。零金额保留且单列。金额列是 DOUBLE，先用 Decimal 归一成整数分，对浮点噪声使用明确且经测试的舍入容差，统计修正数，超容差值进入隔离。
2. 以固定种子 42 对通过质量规则的记录做无放回蓄水池抽样，上限 100,000。保留可追溯的文件内源行定位用于抽样复验，注册时使用本地样本键。按日比较样本与合格总体的行数、比例和覆盖情况。发布相同文件、配置、种子和工具版本生成相同的样本摘要，记录最终抽样数、过滤统计和样本 SHA-256。相同投影可能代表不同出行记录，缺少源业务主键时不按投影相同删除记录。
3. 先串行处理，一个 Arrow 批次最多 32,768 行，抽样只保留三列和定位键；监测进程 RSS，512 MiB 为抽样软停止线。建议给原件、样本、数据库和日志预留 2 GiB 磁盘。DuckDB 与 ClickHouse 依次验证，沿用已批准的单查询 256 MiB、2 线程、只读和超时配置。ClickHouse 仅回环启动，沿用 P3 的宿主压力护栏。本轮采样时间和资源都是计划，执行时记录实测。

### 指标和验收

计价器车费为 `SUM(fare_cents)`，记录收费为 `SUM(total_cents)`，样本记录数为 `COUNT(*)`。同时检查按接客日的分组金额及平均记录收费；平均值使用同一分组的记录数为分母、先比对整数分合计与行数，再统一舍入。空集结果按批准的零行及空金额语义检查。全部结果注明这是样本统计。记录收费未包含现金小费，TLC 发布字段不足以计算平台净收入。[官方字段字典](https://www.nyc.gov/assets/tlc/downloads/pdf/data_dictionary_trip_records_yellow.pdf)

用现有 `nyc_taxi.py` 的来源隔离、导入及质量规则作为起点，既有 API 限额保留原入口。新增经单独授权的 Parquet 路径，将被抽中的同一份快照物化进 DuckDB 和 ClickHouse。用独立 SQLite 或 Decimal 实现按日和全样本对账。验收行数、金额整数分、空集、舍入、样本摘要、引擎间快照一致，以及两边真实 Query ID、证据状态及只读授权。将原件、样本和运行报告放在忽略目录，Git 仅保留代码、测试及可公开的汇总。避免将数据交给外部模型。

真实验收已完成。原件 59,158,238 B，最终样本 100,000 行，SQLite、DuckDB 与 ClickHouse 的全样本和 31 日汇总一致。[实测数据及复现](NYC_TAXI.md)

## P4.5-03 Docker · 暂缓

配置已实现，容器实际运行未验证，因本机存储资源限制暂缓。

负责人取消本轮 Docker 部署和容器验收。Dockerfile、.dockerignore、Compose 及部署文档保留。任何容器运行时、CLI、虚拟机、基础镜像和构建均不属于本轮。Docker 实际部署不再是 P4.5 或 P5 的强制验收条件。

## Checkpoint 与交付

各项先记录授权范围、基线 SHA、原始凭据或数据的忽略规则、测试与回滚边界。每个关键步骤完成后更新 PROGRESS，记录实际命令、计数、资源、输出路径和下一步。失败时保存错误状态，不把计划或历史离线结果写成真实验收。交付前跑相关专项与必要回归，保留 P4 的 230 项与双引擎各 36 个金标，核对 Git 暂存范围，再按两个获批任务分别做独立本地提交。所有 P4.5 验证完成后交回负责人重新确定 P5 方案。

P4.5-02 已通过负责人报告级验收并标记 `done`。复核 `3c9f689` 及本地留存证据。任一金额字段为负的记录在进入抽样前排除，样本汇总仅适用于获抽记录，不用于推算整月或平台净收入。[NYC 留存与口径](NYC_TAXI.md)
