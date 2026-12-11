# P5-02 产品与技术交付验收记录

2026-12-11，技术验收完成，P5-02 为 `review`。P5-01 已获负责人最终验收，正式任务进度 18/19。验收提交 `066f592`，冻结 V1、R1、V2 与技术交付分别为 `b00477d`、`e7f943b`、`c5cc245`、`c86a5ed`。本次回放已保存的评分与数据，无新增保留集或准确率调优。[V2 正式评估](P5_EVALUATION_V2.md)

## 开工检查和实际改动

| 检查项 | 开工时 | 本轮实际变更 |
| --- | --- | --- |
| Streamlit | 仅两组合成夹具、离线 | 增加可用来源、引擎、受预算模式和 NYC 覆盖说明；保留原图表与追问；展示快照、计划、证据与导出 |
| CLI | `analyze` 主要为合成离线命令 | 增加引擎、模式、经验证样本聚合、Markdown 文件和错误退出；`ask` 保留 |
| FastAPI | 合成业务离线分析 | 新增宿主注册样本、真实模型模式、计划及证据状态；沿用回环、超时和关联日志 |
| 定时报告 | 合成报表及阈值、幂等、重试已实现 | 增加固定 NYC 本地样本报告，沿用 SQLite 状态和原子发布 |
| 共用能力 | R1、NYC 与 P5 台账面向独立验收或实验脚本 | 产品服务复用经过验证的计划器、指纹、SQL Guard 和样本统计；单独管理 `product` 分区 |
| 复现 | 原实验报告再生成依赖本机台账与内部审计文件 | 增加只读公开化评估记录的离线重算命令，补齐技术报告、架构、产品和复现指南 |

代码按职责分为 `service.py`（注册、资源与出站范围）、`product.py`（结果与证据契约、固定样本口径、R1 编排）、`llm/product_budget.py`（产品子额度）、入口文件和 `tests/test_product.py`。锁文件和评估冻结源码无变更。

## 实际入口和输出

| 入口 | 动作 | 实际结果 |
| --- | --- | --- |
| Streamlit 实际浏览器 | 合成零售离线，工作台提交 | 380.00 CNY，实际显示月度趋势、维度拆解、变化贡献、查询证据和下载按钮 |
| Streamlit 实际浏览器 | 合成出行离线、切换 NYC | 分别显示 150.00 USD 及样本 100,000 条；NYC 仅显示离线模式 |
| Streamlit 实际浏览器 | 出行切换 DeepSeek、运行固定示例并打开 Query Evidence | 80.00 USD，窗口 `[2025-04-01, 2025-05-01)`，总量 Query ID `a92ad4d2cef0414cad158b562437e63a` |
| CLI | 零售离线与报告文件 | 380.00 CNY，Query ID `ed6a827439214eadaf0bd9da28d875fc` |
| CLI | NYC 原定样本记录收费、平台净收入、权限拒绝 | 2,674,436.25 USD 并导出 Markdown；平台净收入 `no_answer` 退出 2；明细权限拒绝退出 1 |
| CLI | 零售真实试用 | 380.00 CNY，Query ID `09b06bbb0baa4b0cbcc8c882bd9e8e96` |
| FastAPI 真实 HTTP | health、ready、OpenAPI、sources | 4 项 HTTP 200，列出零售、出行、NYC |
| FastAPI 真实 HTTP | 合成零售离线、NYC 本地、真实零售 | 380.00 CNY、计价器车费 1,798,022.16 USD、380.00 CNY，均为 HTTP 200 |
| FastAPI 真实 HTTP | NYC 请求付费模式、携带本地路径参数、要求订单全部字段 | 分别 403 `model_scope_denied`、422 `invalid_request`、403 `permission_denied` |
| 自动报告 | 受控时钟 08:59 与 09:00、手动运行、重复调用 | 未到期；到期发布后同周期同 Run ID `71d83357b42d47118b0e32f0e26835ce`；历史报告环比 40.00%，带证据和告警 |
| 自动报告 | 移除 NYC 宿主绑定、恢复后重复旧周期并运行新周期 | 旧周期保持失败留档；下一周期发布金额 2,674,436.25 USD，本地 Query ID `3f3329ea323648f68a8bcebee0817950` |

三次 HTTP 成功响应逐条核对返回与审计日志的全部 Query ID、分析编号和适用的 Agent 编号。真实零售 HTTP 示例：

| 字段 | 实测 |
| --- | --- |
| Request ID | `7112bb80008f49dca73720f22ecfbc2d` |
| Analysis Run ID | `46e2ba81a9cf40eaa985411daede6ecb` |
| Agent Run ID | `e89ec6fe783b474e8764c19d601f1fc7` |
| 总量 Query ID | `13f4b708e0bf4bfc92de8ec5df7cc0c6` |
| 计划 | `net_revenue`，`total`，`[2025-02-01, 2025-05-01)`，无维度、无基期 |
| 结果 | 380.00 CNY，成功状态、同一合成快照、授权与执行指纹一致 |

NYC API 返回分析 ID 与 Query ID，`agent_run_id` 为 null。样本使用固定的本地查询，不调用 Agent。界面验收直接操作浏览器，未留存截图。API、本地 PID、流程级结果和测试原始日志位于 Git 忽略的 `logs/p5/product/`，不随提交发布。

## 真实产品试用与预算

三次供应商调用全为 HTTP 200，各 89 个输出 tokens。出行选择 `trip_revenue`、`total`、四月窗口；两次零售都选择 `net_revenue`、`total`、二月至四月完整窗口。试用沿用冻结 R1 受控计划执行及本地数值出证。只有固定合成问题、能力契约及授权 Schema 进入请求。未向模型发送 NYC 行程、真实聚合或派生结果。

| 试用路径 | 请求 | 输入 | 输出 | 缓存命中 | 峰值费率估算 USD |
| --- | ---: | ---: | ---: | ---: | ---: |
| Streamlit 出行 | 1 | 1,100 | 89 | 640 | 0.000248640 |
| HTTP 零售 | 1 | 1,335 | 89 | 640 | 0.000319140 |
| CLI 零售 | 1 | 1,335 | 89 | 1,152 | 0.000168612 |
| P5-02 合计 | 3 | 3,770 | 267 | 2,432 | 0.000736392 |
| P5 累计 | 487 | 559,576 | 69,382 | 337,792 | 0.151820352 |

最大请求体 4,508 字节，预算 8 KiB；产品分区剩 5 次，其他 150 次额度未用。峰值估算以实际 usage、Flash 输入缓存命中 US$0.006、未命中 US$0.30 及输出 US$1.20／百万 tokens 计算。供应商结算账单未核验。[DeepSeek 官方计价](https://api-docs.deepseek.com/quick_start/pricing/)

## 安装、测试与资源清理

| 命令或测试范围 | 实际结果 |
| --- | --- |
| `UV_PROJECT_ENVIRONMENT=data/p5-product-env uv sync --locked --offline --extra ui --extra api` | macOS ARM64 新环境安装 76 个包，CPython 3.12.14；项目依赖未变更 |
| `uv run --no-sync pytest`，使用真实回环 ClickHouse | 266 通过，失败 0、跳过 0、xfail 0，100.68 秒 |
| 产品专项 | 5 项通过，覆盖模式和外发边界、真实引擎及模拟 HTTP、失败入账、预算封顶、样本证据和报告 |
| 原回归覆盖 | Agent 28、R1 日期与决策 12、证据 4、DeepSeek 合计 30、NYC 4、DuckDB 67、ClickHouse 11；知识检索与工作台、API、调度均运行 |
| 独立业务金标 | DuckDB 36/36、ClickHouse 36/36 |
| 本地真实样本 | SQLite 校核后 DuckDB 8/8、ClickHouse 8/8，复用原件与抽样，不重新下载 |
| 知识检索 | 24/24 来源正确、4/4 无匹配；Hit/Recall@3 与 MRR 都为 1.0 |
| 离线评分复算 | V1 完整组 31/48，V2 优化组 45/48，配对差 +27.08 个百分点、区间 [12.50, 41.67] |
| Ruff lint、format、Git diff | 复现脚本初次 lint 发现 import 排序，修正后全量 lint、格式及差异检查通过 |
| 敏感信息扫描 | 24 个暂存文件通过文件范围、大小、密钥模式、真实凭据字节比对及本机路径检查。工作区密钥文件为 600、被忽略且未入历史，产品验收文本未匹配真实密钥 |
| 服务关闭 | Streamlit、FastAPI、ClickHouse 进程已回收，8501、8765、18123 和 19000 无本轮监听 |

自动化测试离线执行，供应商调用单独核账。Docker 仅保留配置，实际部署继续 `deferred`。未重跑 V1、V2 模型评估及 P3 性能矩阵。已看到的三个 V2 失败保留。产品模式新增的接线和试用结果未计入 V2 准确率。

## 最终状态、图表与复现

- `done` 共 18 项：P0-01～02、P1-01～04、P2-01～05、P3-01～03、P4-01～03、P5-01。
- `review` 为 P5-02。P4.5-01、P4.5-02 为 `done`，P4.5-03 保持 `deferred`。P6 属独立阶段。
- 交付入口是 [README](../README.md)、[完整技术报告](TECHNICAL_REPORT.md) 和 [使用与复现](PROJECT_GUIDE.md)。技术报告包含系统、Agent、语义 SQL、Conditional RAG、日期合同及证据图，以及双引擎性能图。原有 [V1 图](assets/p5-evaluation.svg)、[V2 图](assets/p5-v2-evaluation.svg)、[V2 错误](assets/p5-v2-errors.svg)、[RAG 配对](assets/p5-v2-rag.svg) 保持原样。
- V2 的参考日与目标月混淆、空月 null/0、意图无法仅凭证据保证正确、RAG 增益未证明、样本及生产隔离限制继续登记于 [技术报告](TECHNICAL_REPORT.md#19-已知限制与未来扩展)。
