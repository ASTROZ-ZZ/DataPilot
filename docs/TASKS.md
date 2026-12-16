# 任务清单
状态：todo / doing / blocked / review / done。初始全部 todo；用户确认后才能 done。每次仅执行一个 ID。依赖任务至少已验收。

| ID | 依赖 | 交付物 | 验收 | 状态 |
|---|---|---|---|---|
| P0-01 | 无 | references/research.md | 固定 commit 与许可、工具和语义源码、正常与异常调用链、DataPilot 映射、未确认事项 | done |
| P0-02 | P0-01 | 本地 Git、pyproject.toml、uv.lock、.python-version、.gitignore、.env.example、src、tests | 独立环境锁定安装、包导入、pytest smoke、Ruff lint/format、Git 忽略规则和 README 复现命令 | done |
| P1-01 | P0-02 | 零售生成器、CSV/Parquet、独立金标 fixture、运行 manifest 和 schema catalog | 固定种子和参考日、键和粒度、日期与金额验证、独立 SQL 金标、两种格式回读等价，离线生成 | done |
| P1-02 | P1-01 | Engine 接口、可信物化、DuckDB 受限执行、SQL policy、QueryEvidence、演示 | 真实 DuckDB 物化与独立金标，执行与 EXPLAIN 共用授权，IPC 指纹复算、配置锁定、20 次连续超时与进程回收 | done |
| P1-03 | P1-02 | 模型适配、真实 LangGraph 最小流程、受控工具、离线演示 | SDK 离线适配验证，真实引擎金标、证据、预算和安全终止。真实 API smoke 待单独授权 | done |
| P1-04 | P1-03 | 离线零售分析 CLI、查询证据、字段级答案绑定 | 问题→受控 SQL→真实 Query ID→有证据答案。至少 5 个独立金标场景，含时间、维度、无数据和安全拒绝 | done |
| P2-01 | P1-04 | TOML 指标与维度注册、受控 SQL 编译 | 验收 DATA_SPEC 中的六个初始指标、粒度与维度校验、JOIN 防重复、独立指标金标 | done |
| P2-02 | P2-01 | 趋势、同比环比、贡献分析 | 参考日、完整周期、空值、零基数、新增/消失维度、总额一致测试 | done |
| P2-03 | P2-02 | Evidence 与 verification | 指标版本、真实工具结果的证据引用、数字复核和无证据降级；报告可追溯 | done |
| P2-04 | P2-03 | Streamlit、Plotly、Markdown 导出 | 完成零售端到端演示，验证查询、图表、证据、报告、追问、错误提示和脱敏 | done |
| P2-05 | P2-04 | 第二业务数据源、MVP Agent 基础评测和验收记录 | 通过注册新来源和指标完成趋势任务，验证 Agent 核心复用，留存两场景基础评测 | done |
| P3-01 | P2-05 | Parquet 分区及性能脚本 | 从 10 万行开始，实测资源允许时扩至 100 万、1,000 万行，1 亿行可选；记录原始测量与跳过原因 | done |
| P3-02 | P3-01 | ClickHouse adapter、受控回环部署 | 只读账户、服务端预算与取消、跨引擎独立金标 | done |
| P3-03 | P3-02 | 多引擎 runner、原始样本、性能报告与图表 | 实测 10 万及 100 万，分存储、原生、受控、分析及 Agent 层对账 | done |
| P4-01 | P2-05 | RAG 业务文档检索 | 固定语料、引用命中、未命中和注入测试 | done |
| P4-02 | P4-01 | FastAPI、日志、Docker | health、请求校验、超时与脱敏测试 | done |
| P4-03 | P4-02 | 定时报告 job、P4 回归记录 | 可手动触发、幂等、失败记录及本地输出；记录工程化和自动化回归结果 | done |
| P5-01 | P2-05；完整对照复用 P4-01 和 P4.5 的已验收能力 | 真实模型配对评估、独立保留集与金标、消融、NYC 本地对账、预算与可续跑记录 | DeepSeek 与同一受控执行器的 Direct Text-to-SQL 对比；分别测语义层、RAG、证据验证；复核正确性、安全、延迟、Token、费用及失败；保留逐题过程与复现说明 | done · V2 优化版 45/48，负责人已最终验收 |
| P5-02 | P5-01、P4-02、P4-03 | Streamlit、CLI、FastAPI、自动报告交付；GitHub README、技术与评估报告、图表、使用与复现文档、演示、参考与许可说明 | 离线、经授权真实模型和本地公开数据实际试用；从干净环境复现并通过全量回归；记录缺陷、限制及实际测量 | done · 负责人已批准本地单用户 V1.0 最终验收（6bbc1da） |

P5 是正式项目的最后一个开发及验收阶段。当前已全部验收 19/19 项正式任务，DataPilot 本地单用户 V1.0 正式交付。[P5 详细执行方案](P5_EXECUTION_PLAN.md) · [V1.0 最终验收](V1_ACCEPTANCE.md)

### P5-01-R1 · Agent Accuracy Optimization and Independent Re-evaluation

P5-01 下的优化子任务，状态为 `done`。按冻结的独立 V2 60 题及 16 道 RAG 配对题实测，优化版可回答题严格通过 45/48，全量回归 261/261，双引擎 36/36、NYC 8/8 均通过。负责人已批准最终验收。[逐题诊断与优化方案](P5_OPTIMIZATION_PLAN.md) · [Evaluation V2](P5_EVALUATION_V2.md)

### P5-02 产品能力扩展

以下为已获开发授权的子任务，不增加原 19 项正式任务。原交付、阶段性测试及失败记录完整保留；P5-02 现已随 V1.0 最终复验通过并标记 `done`。[详细规划与审批事项](P5_PRODUCT_EXPANSION_PLAN.md) · [原交付记录](P5_DELIVERY.md) · [产品扩展复验](P5_PRODUCT_EXPANSION_ACCEPTANCE.md)

| ID | 依赖 | 补充交付及验收 | 状态 |
| --- | --- | --- | --- |
| P5-02-R1 | P5-02 技术交付基线 | 自定义 CSV/XLSX/Parquet、单表和多表；数据质量、版本、字段及指标配置 | review · 已通过导入与指标专项 |
| P5-02-R2 | R1 | 通用分析算子、能力／字段映射和独立金标 | review · 已通过通用算子专项 |
| P5-02-R3 | R1、R2 | 声明式 BI 看板、筛选联动重算、保存恢复和证据 | review · 结构与重算专项通过 |
| P5-02-R4 | R1、R2、R3 | 单 Agent 多任务及自主追加分析、带事实与假设的业务策略 | review · 自主追加已真实验证 |
| P5-02-R5 | R1～R4 | 两种结构的自定义数据源端到端验证、原回归及新模型专项；真实验证限本轮专项授权 | review · 两场景本地路径已验证，独立全自主 0/2 |
| P5-02-R5-R1 | R5 | 分阶段预算、分析完成度、策略证据 | review · 离线与全量通过，原题 0/2、新题 0/2 |

[收尾专项与真实复验](P5_PRODUCT_EXPANSION_CLOSEOUT.md) · [最终工作台验证](P5_PRODUCT_FINAL_ACCEPTANCE.md)。初始输出契约已修复，两套真实模型均达到 SQL；完整自主策略 0/2。P5-02 保持 review。

策略证据收尾已验证事实渲染与历史回归。真实同题复验完整策略 0/2，后续多工具响应失败关闭。[实际证据](P5_STRATEGY_EVIDENCE_ACCEPTANCE.md)

## Final Closeout 分批验收

执行顺序为 F4 → F1 → F3 → F2 → F5 → F6，沿用原 19 项编号计数。本轮授权 F2 收尾、F5 和 F6 连续技术交付，保留负责人最终验收。

| 子项 | 范围 | 状态 |
| --- | --- | --- |
| F4 | 长期保留的产品 .venv、离线缓存复用与 start.sh，一键启动和六页实测 | done · 负责人已验收 cb57975 |
| F1 | 受控分析批次、证据关联、顺序执行与异常终止 | done · 负责人已验收 1bf4066 |
| F3 | 日期窗口、覆盖声明、空值与业务口径 | done · 负责人已验收 adee321 [数据正确性验收](F3_DATA_CORRECTNESS.md) |
| F2 | 真实自主商业分析与策略报告复验 | done · 确定性计划补全与真实 DeepSeek 复验通过（6bbc1da）[历史复验](F2_STRATEGY_ACCEPTANCE.md) · [最终验收](V1_ACCEPTANCE.md) |
| F5 | 真实公开样本与新用户浏览器全链路验证 | done · NYC 10 万行样本与零售自定义上传、筛选重算、保存恢复及下载导出已验收（629b18d） |
| F6 | 全量回归、SaaS 界面产品化与最终技术文档交付 | done · 负责人已批准本地单用户 V1.0 最终交付（19/19） |

[F4 核查与验收](F4_ENVIRONMENT.md)

## 补充阶段 P4.5

P4 核心功能和 P4.5 补充验证已通过负责人最终验收。下列补充项不计入原 19 项正式任务。容器实际运行不属于 P4.5 或 P5 的强制验收条件。P5-02 已单独授权。[审批与验收记录](P4_5_INTEGRATION.md)

| 补充任务 | 验收交付 | 状态 |
|---|---|---|
| P4.5-01 | DeepSeek 连通性、函数和多轮协议、两业务场景的真实模型选计划与查询证据 | done · A、B1、B2 均已通过负责人最终验收 |
| P4.5-02 | NYC TLC 有界下载、采样、质量统计、独立对账与双引擎证据 | done · 负责人通过报告级验收，已复核原件、样本和证据 |
| P4.5-03 | Docker 镜像运行、回环 API、报告持久化、变量注入与服务回收 | deferred · 配置已实现，容器实际运行未验证 |

## 已验收任务 P0-01
目标：只研究两个开源项目并记录证据，不创建 DataPilot 业务代码。先读取 REFERENCES.md；检查 README、LICENSE、依赖清单、入口、工具注册、测试、指标定义与 SQL 执行路径。记录仓库 URL、commit、文件路径与代码设计；区分实际查证与推测。未经许可不运行第三方安装脚本。若无法访问网络，标 blocked，记录已知内容。产出 references/research.md，更新 PROGRESS；用户审阅。

## 已验收任务 P0-02

初始化本地 Git 和由 uv 管理的 Python 3.12 项目，按 src layout 安装最小包，锁定 pytest 与 Ruff。验收 `uv run python -V`、`uv sync --locked`、`uv run pytest`、`uv run ruff check .`、`uv run ruff format --check .`、`git status` 及敏感文件忽略规则。实际运行记录见 [PROGRESS](../PROGRESS.md)。

## 已验收任务 P1-01

交付手工零售金标和可配置模拟数据。真实回读 CSV、Parquet，核对每张表的条件、类型、约束和 manifest。P2-01 待确认人均付费金额分子和指标 ID、退款归属时间的正式口径及空结果展示规则。生成和复现命令见 [零售数据使用说明](RETAIL_DATA.md)。

## 已验收任务 P1-02

实现可信 CSV/Parquet 导入与受限 SELECT、EXPLAIN。补充安全验收覆盖执行指纹、权限边界、配置锁定和连续超时恢复。执行与复验入口见 [查询引擎使用说明](QUERY_ENGINE.md)。

## 已验收任务 P1-03

SDK 适配、确定性模型、真实 LangGraph 到 DuckDB 的离线集成及演示均已验证。最终复验 124 项通过，43 项为本阶段新增。真实外部 API smoke 未运行，待指定并授权供应商 endpoint、模型、密钥和费用范围。复现步骤见 [Agent 使用说明](AGENT.md)，实际运行记录见 [PROGRESS](../PROGRESS.md#p1-03-模型适配与-langgraph-单-agent--done)。

## 已验收任务 P1-04

五个金标场景已实际运行，覆盖净营收、完整月、渠道、无数据和安全拒绝。最终复验 150 项通过，覆盖新增的启动前超时回收及真实执行超时同步，真实供应商 API smoke 未运行。[CLI 与证据绑定](NL_ANALYSIS.md) · [进度与测试日志](../PROGRESS.md#p1-04-自然语言零售分析--done)

## 独立模型集成

DeepSeek 官方 OpenAI-compatible API 接入不占用正式任务编号。离线协议、Smoke、真实多轮工具协议和两场景自主选计划已在 P4.5-01 验收。P5 评估调用使用新的独立授权。[配置与实测记录](DEEPSEEK.md)

## 后续任务卡模板
- ID / 目标 / 依赖 / 当前状态
- 范围与非范围
- 相关文档 / 输入 / 预期修改文件
- 验收用例及命令（含失败路径）
- 实际结果 / 风险 / 用户审核
每次执行前由 Agent 将表内任务扩展为简短任务卡，不扩展需求。

### V1.0 收尾验收
- F2 done，确定性必需指标保留与截断报告修复提示压缩后，真实 DeepSeek 电商复验（`367c18f721c44428b1c4b861407cae26`）完整覆盖双指标总体与渠道拆解并生成完整证据策略报告；历史失败与部分运行记录全部保留。
- F5 done，NYC 10 万行真实样本与零售样本浏览器端到端导入、质量核验、指标推荐发布、看板筛选重算、持久化恢复及报告下载均已核验，真实数据零外发。
- F6 done，负责人正式批准本地单用户 DataPilot V1.0 交付（`P5-02` `done`，正式任务 `19/19`），接受并明确记录已知限制（详见 [V1_ACCEPTANCE.md](V1_ACCEPTANCE.md)）。
