# DataPilot 最终技术报告

## 1. 项目背景与目标

DataPilot 将自然语言业务问题转换成可复核的指标结果。核心交付是从意图、计划、数据版本、受控查询到报告的证据链。项目以本地商业分析为使用场景，结合合成数据的可复现性与一个外部公开数据源的适配验证。

## 2. 需求与功能边界

零售和出行注册数据支持 KPI、趋势、同环比、维度拆解及加性指标变化贡献。公开 NYC Taxi 来源提供样本统计。命令行、工作台、API 和调度复用服务层。真实模型产品试用限于两个固定合成问题。完整月为半开时间区间。业务口径、权限、支持范围和结果限制随报告展示。[需求](PRD.md) · [业务规范](DATA_SPEC.md) · [产品演示](PROJECT_GUIDE.md)

## 3. 开源调研

JetBrains Databao Agent 提供 Agent 状态、工具和模型适配的设计参考。WrenAI 的语义注册、粒度及关系建模启发了 DataPilot 的 TOML 指标契约。DataPilot 独立实现代码和测试，并保留两个上游固定版本的调用链、异常路径及许可证审查。[源码调研](../references/research.md)

## 4. 系统架构

```mermaid
flowchart LR
    CLI[CLI] --> Service[ApplicationService]
    UI[Streamlit] --> Service
    API[FastAPI 回环服务] --> Service
    Jobs[定时报告] --> Service
    Service --> Offline[LangGraph 离线分析]
    Service --> Live[R1 DeepSeek 合成示例]
    Service --> Taxi[NYC 本地统计]
    Live --> KB[按需知识检索]
    Live --> Contract[结构化计划校验]
    Offline --> Contract
    Contract --> Semantic[版本化语义与 SQL 编译]
    Semantic --> Guard[SQL AST 授权与预算]
    Taxi --> Guard
    Guard --> D[DuckDB 只读 worker]
    Guard --> C[ClickHouse 回环只读账户]
    D --> Evidence[QueryEvidence 和数值验证]
    C --> Evidence
    Evidence --> Output[图表 Markdown JSON]
```

落表、引擎、分析和展示分层。金标和冻结实验由独立评分代码消费，产品请求经共享本地服务处理。[架构](ARCHITECTURE.md)

## 5. 模型适配与 LangGraph

适配器负责 Chat Completions 的结构化函数调用、用量和脱敏错误。图执行管理可信状态、授权数据源、工具路由与预算。安全拒绝终止。针对明确可修复错误的重试有预算上限。P5-02 真实产品模式复用冻结的 R1 计划器执行单次模型提案，模型返回结构化参数。对完整月方案，冻结计划器通过既有分析流程调用真实 LangGraph 执行所选计划。查询和最终渲染留在本地。

```mermaid
flowchart TD
    S[START · 绑定授权上下文] --> M[调用模型或离线路由]
    M --> V[检查结构化工具请求]
    V -->|合法| T[受控工具或结束工具]
    V -->|安全拒绝| E[终止]
    T -->|结果与证据| M
    T -->|允许修复且有预算| M
    T -->|成功发布或不可恢复| E
    M -->|预算耗尽| E
```

图负责控制流。SQL、字段授权和证据规则由可信程序检查，模型响应无法替代这些规则。[Agent](AGENT.md) · [DeepSeek](DEEPSEEK.md)

## 6. 语义层与指标

零售首批六项为净营收、有效订单量、客单价、退款率、付费用户数、人均付费金额。出行有完单量、行程收入、平均车费等注册指标。指标定义包含版本、事实表、过滤条件、可加性和单位。金额计算保留整数最小单位或有理数，发布时统一舍入。关系和粒度检查阻止订单在一对多 JOIN 后重复计入；受控 SQL 本身仍可能表达错误业务问题。

```mermaid
flowchart LR
    Registry[TOML 指标与关系] --> Plan[结构化查询计划]
    Catalog[授权数据目录] --> Plan
    Plan --> Grain[粒度 维度 关系校验]
    Grain --> Compile[参数化口径 SQL 编译]
    Compile --> AST[SQLGlot 授权及重写]
    AST --> Run[绑定执行指纹并交由引擎]
```

[语义测试与口径](TESTING.md) · [注册表源码](../src/datapilot/semantic/)

## 7. 时间窗口与计划校验

```mermaid
flowchart LR
    Ref[参考日或显式范围] --> Target[目标窗口]
    Target --> Check[校验覆盖 粒度 分组]
    Check --> Base[按同比或环比确定基期]
    Base --> Exec[分别编译目标及基期读取窗口]
    Exec --> Compare[核对返回证据的实际窗口]
```

目标期供解释与评分，比较基期由程序推导，读取期由各受控 SQL 证据记录。跨年、月份边界和不完整月份有专项测试。V2 暴露显式参考日被误识别成目标月的限制，最终评估保留这两道失败。[R1 方案和诊断](P5_OPTIMIZATION_PLAN.md) · [V2 失败证据](P5_EVALUATION_V2.md)

## 8. Conditional RAG

按受权业务域检索本地 SQLite FTS5。R1 判断是否为业务术语、定义或规则型提问，将相关片段作为有来源的不可信上下文，最多补入一段。注册语义与程序权限优先。知识引用独立于数值证据。

```mermaid
flowchart LR
    Q[业务问题] --> Gate[是否需要术语或特定口径]
    Gate -->|常规取数| R[注册表上下文]
    Gate -->|需知识| Search[领域过滤后 FTS5 检索]
    Search --> Select[筛去冲突或不相关片段]
    Select --> R
    R --> Model[结构化模型计划]
```

[知识检索实现与评估](KNOWLEDGE.md)

## 9. 两个引擎与数据处理

DuckDB 首先由可信宿主物化 CSV/Parquet，再通过启动独立只读 worker 查询。ClickHouse 通过回环 HTTP、受限只读账户及同一字段授权访问预注册快照。P3 测量 Parquet 月分区裁剪和受控查询；产品环境默认 DuckDB，ClickHouse 可绑定两个合成数据源。NYC 的用户入口使用本地 DuckDB，另有独立 ClickHouse 对账。 [引擎说明](P3_MULTI_ENGINE.md)

## 10. SQL 安全与资源限制

AST 白名单强制单条只读查询、明确的表字段及函数范围，拒绝外部文件、网络和未经授权的操作。DuckDB 配置锁定，物化查询由同 UID 的独立进程执行。默认 200 行、1 MiB 响应、30 秒、256 MiB buffer-manager 预算、2 线程、0 spill、16 KiB SQL 及 512 AST 节点。行数不衡量扫描量。进程终止提供执行截止；同 UID worker 缺少生产级 OS 沙箱和硬内存配额。[SQL 安全](QUERY_ENGINE.md)

## 11. Evidence Validation

```mermaid
flowchart LR
    A[应用授权 SQL] --> H[校验执行 SQL SHA-256]
    H --> B[引擎返回 Query ID 快照 字段 值]
    B --> C[核对快照 窗口 指标版本 单位]
    C --> D[逐项绑定声明与证据]
    D -->|验证通过| E[发布]
    D -->|失败| F[标记并停止发布]
```

Query ID 由可信应用生成。指纹用于核对确切 SQL 内容，执行文本不可由指纹恢复。语义编译原文仅在适用的本地界面显示。证据验证确认来源、计划口径和数字一致性，完整自然语言意图仍需独立金标或业务复核。[查询证据](QUERY_ENGINE.md) · [证据测试](TESTING.md)

## 12. 四个产品入口

工作台展示模式、覆盖、KPI、趋势、拆解、贡献、证据和报告下载。CLI (analyze) 支持同源分析、已授权引擎、明确错误码和输出。FastAPI 在回环提供健康检查、注册目录和分析，结构化日志关联请求、分析、Agent 和查询。Scheduler 支持受控时钟、按周期去重、固定阈值、SQLite 事件及原子输出。NYC 无 Agent Run ID，仍有分析 ID 与 Query ID。[运行与演示指南](PROJECT_GUIDE.md) · [API](API.md) · [自动报告](JOBS.md)

P5-02 扩展新增本地数据与指标工作台、通用算子、可保存的联动看板、多步骤分析和策略草稿。统一服务绑定快照、授权和已验证 Query ID，非可加指标随筛选重新执行，版本化看板可由 Scheduler 运行。两个新增合成来源分别验证 25% 购买转化率与 40% 申请完成率。独立全自主 R5 为 0/2，协议修复后的部分完成和有界辅助结果分别留存。[产品扩展报告](P5_PRODUCT_EXPANSION_ACCEPTANCE.md)

## 13. Evaluation V1

60 道保留题乘四组共 240 个组合。完整组的可回答题严格通过 31/48（64.58%）。逐题诊断保留时间窗口、拒绝、相关上下文、指标维度和业务计划错误；V1 随后转为诊断和回归集。[V1 报告](P5_EVALUATION.md) · [逐题记录](../benchmarks/p5/trial-evidence.json)

![Evaluation V1](assets/p5-evaluation.svg)

## 14. P5-01-R1 优化

以开发集和已见 V1 验证日期契约、确定性基期、明确澄清规则、条件检索和一致性检查。优化版冻结在 `e7f943b`，V2 保留集与评分清单冻结在 `c5cc245`。P5-02 只新增产品接线、数据披露限制、应用错误处理和交付验证，冻结模型策略及评估结果未更新。[R1 设计](P5_OPTIMIZATION_PLAN.md)

## 15. Evaluation V2

独立 60 道题、196 个题组组合。相同 V2 的 48 道可回答题中，原版严格 32/48（66.67%），优化版 45/48（93.75%），Direct Text-to-SQL 31/48（64.58%）。优化版全部任务 57/60（95.00%）。配对改善 +27.08 个百分点，95% 配对 Bootstrap 区间 [+12.50, +41.67]。三主臂安全拒绝均 4/4。优化版端到端 P95 从原版的 2,570.762 ms 增至 3,123.778 ms。RAG 专项 16/16 对 16/16，本批未观察到准确率增益。221 个有效声明零误拒、172 个构造异常零漏拦。一个查询证据有效的自然候选仍与独立业务金标不符。结果对应冻结版本和该批样本，产品试用未纳入这一准确率。[V2 报告](P5_EVALUATION_V2.md) · [冻结输出](../benchmarks/p5_v2/outcomes/results.json)

![Evaluation V2](assets/p5-v2-evaluation.svg)

## 16. 双引擎性能

P3 有 430 次正式测量、430/430 执行与对账成功，受控路径证据 380/380。数据是合成零售，最大 100 万订单及 1,999,820 明细。下图取 100K 规模四月过滤的 P50，原生约 2/4 ms，受控约 511/12 ms。两类路径计时分别测引擎内部与包含 worker 或 HTTP、授权、验证的流程。此次未清理 OS 缓存，未记录双方逐查询 OS 内存峰值。[P3 实测细节](P3_MULTI_ENGINE.md) · [图表底层数据](../benchmarks/p3_multi_engine_results.json)

```mermaid
xychart-beta
    title "April filter P50 · 100K synthetic orders"
    x-axis ["DuckDB native", "ClickHouse native", "DuckDB governed", "ClickHouse governed"]
    y-axis "ms" 0 --> 550
    bar [1.996, 3.839, 511.016, 12.096]
```

## 17. NYC Taxi 真实公开数据

2025 年 1 月官方 Yellow Taxi 文件 59,158,238 字节。流式扫描 3,475,226 行后，在符合筛选规则的记录中用种子 42 无放回抽取 100,000 行。样本计价器车费 1,798,022.16 USD，记录收费 2,674,436.25 USD。负金额筛选可能改变金额分布，样本统计只描述当前快照。收费字段不足以推定平台净收入。SQLite、DuckDB、ClickHouse 核对样本合计和日期汇总，NYC 数据及派生结果留在本机。[来源、筛选与对账](NYC_TAXI.md)

## 18. 工程测试与复现

项目使用 uv、Python 3.12.14、pytest 和 Ruff。交付在独立环境验收。CI 形态的自动测试离线运行，真实应用试用单独记入产品用量。发布记录可以离线读取并用冻结金标重算 V1、V2，无需供应商台账或发 API 请求。详细验收结果、原始记录位置和命令见文档。[原交付记录](P5_DELIVERY.md) · [扩展回归 302/302](P5_PRODUCT_EXPANSION_ACCEPTANCE.md#6-用量回归与收尾) · [复现指南](PROJECT_GUIDE.md)

## 19. 已知限制与未来扩展

- 显式参考日可能与目标月混淆，覆盖内空月的计数可能保留 null。上述已知失败沿用原评分。
- 模型评估样本与域有限。计划或 SQL 证据能够通过但业务意图仍可能出错。新增业务口径需独立金标。
- 样本负金额排除会影响解释。公开数据只保存在本地路径中，产品模式只支持固定样本指标。
- 本机服务面向单用户开发，缺少生产身份、进程沙箱及多租户资源隔离。Docker 配置保留，实际部署未验证。
- 后续扩展应优先处理日期与空桶语义并用新的诊断集验证，然后独立评估生产部署和权限模型。

## 20. 参考与许可

Databao Agent 固定于 `6a5c676a4e93e52b814459dcb8e48911105cbe33`，Apache 2.0 与项目附加条款。WrenAI 固定于 `f889292184dcff4f5d106e7d0fad0f5dcc449e0d`，列明的源码目录为 Apache 2.0，文档为 CC BY 4.0，详查路径映射。仓库目前未声明 DataPilot 自身的分发许可。公开发布前需由负责人指定。第三方组件、数据各自遵循上游条款。 [Databao 固定许可](https://github.com/JetBrains/databao-agent/blob/6a5c676a4e93e52b814459dcb8e48911105cbe33/LICENSE.md) · [WrenAI 固定许可](https://github.com/Canner/WrenAI/blob/f889292184dcff4f5d106e7d0fad0f5dcc449e0d/LICENSE) · [复用审查](../references/research.md)

## P5-02-R5-R1 自主分析收尾

专项新增必要任务核验、收尾预留和报告修复。315 项自动化回归通过，真实四题仍因嵌套参数契约停在初始计划。两层结果分别记录。[收尾专项与真实复验](P5_PRODUCT_EXPANSION_CLOSEOUT.md)

## 最终产品闭环验证

工具计划通过类型化展示元数据、严格业务转换和有序首项降低协议差异。新增字段级修复反馈仅源自公开 schema，继续失败关闭宿主控制字段。两套真实合成工作台均执行 SQL 和五组件 AI 看板，完整自主策略仍为 0/2。[最终产品闭环验证](P5_PRODUCT_FINAL_ACCEPTANCE.md)

## V1.0 最终收尾记录

在 6b3222a 基线上，以本地单用户候选版交付。F2 增加宿主明确指标清单和注册名称匹配，要求计划覆盖，遗漏时使用既有受控反馈并拒绝执行。单次模型预算支持 5 次，其中末尾 2 次用于报告及一次修复。真实电商复验 2 次均遗漏必需指标，0 SQL，失败记录保留。

F5 使用留存 NYC 100000 行真实样本，服务上传及浏览器文件上传分别发布独立来源。四项指标、时间趋势、日拆解、排名和看板重算由同一受控引擎执行，SQLite 独立对账。数据没有外发。当前版本不能保证任意开放问题的需求覆盖，中文数词语义校验有限。历史 V2 45/48 属于当时冻结题集的结果。

JetBrains Databao Agent 与 WrenAI 为架构参考，固定版本与许可证据沿用 references/research.md。DataPilot 自身许可证仍待负责人决定。
