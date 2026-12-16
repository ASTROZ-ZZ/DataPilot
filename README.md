# DataPilot V1.0 · 可复核的商业分析 Agent

DataPilot 将自然语言问题转成受控 SQL、可核对的商业指标和报告。它提供 Streamlit 工作台、CLI、FastAPI 与定时报告，默认离线运行。已最终验收 18/19 项正式任务，P5-02 等待产品验收。[任务状态](docs/TASKS.md) · [最终技术报告](docs/TECHNICAL_REPORT.md) · [P5-02 原交付](docs/P5_DELIVERY.md) · [产品扩展复验](docs/P5_PRODUCT_EXPANSION_ACCEPTANCE.md)

- **分析。** KPI、趋势、同比／环比、维度拆解及变化贡献。输出包含指标、口径版本、数据快照、查询指纹和 Query ID。
- **数据与工作台。** 自助导入 CSV、XLSX 和 Parquet，配置单表或多表关系和版本化指标，创建可联动重算的看板，输出带证据的策略草稿和定时报告。内置零售和出行金标，支持本地 NYC Yellow Taxi 公开样本。
- **架构。** Python、LangGraph、TOML 语义注册表、SQLite FTS5、SQLGlot、DuckDB 与可配置 ClickHouse。展示层使用 Streamlit、Plotly、FastAPI。查询层负责授权和预算，证据层复核数字和数据来源。

## 快速启动

从项目根目录运行，使用 uv 管理 Python 3.12.14 和锁定依赖。

```bash
# 首次初始化，优先复用已有缓存
UV_CACHE_DIR="$PWD/.uv-cache" UV_PROJECT_ENVIRONMENT="$PWD/.venv" \
  uv sync --locked --offline --extra ui --extra api --extra xlsx
# 日常启动
./start.sh
```

打开工作台（`http://127.0.0.1:8501`）后默认进入现代 SaaS 风格 **Hub（首页总览）**，可一键查看语义资产容量、接入进度、活跃数据源及安全态势。新用户从左侧导航栏「🚀 Quick Start · 快速接入」进入：配置 API 模型（可选）→ 上传 CSV/XLSX/Parquet → 字段识别与质量核验 → 智能推荐并发布指标 → 进入「💬 AI Analyst · 分析工作台」一站式完成自然语言多指标分析、动态 BI 看板联动重算与经营策略报告导出。详见[新用户上手](docs/PROJECT_GUIDE.md#新用户快速上手推荐)。内置零售演示：在首页快速体验沙盒直接点击「运行分析」，即可用证据折叠区核查 Query ID、快照与编译 SQL，并下载 Markdown。

| 入口 | 使用方式 |
| --- | --- |
| CLI | `uv run --no-sync datapilot analyze --source retail_gold '最近三个完整月净营收如何变化，按渠道'` |
| FastAPI | `uv run --no-sync python -m datapilot.api`，在本机访问 `http://127.0.0.1:8765/docs` |
| 自动报告 | `uv run --no-sync python -m datapilot.jobs run --job configs/retail_report_job.json --as-of 2025-04-15` |
| NYC Taxi | 使用已有样本，宿主设置 `DATAPILOT_NYC_SAMPLE=data/public-nyc/p45`。选择样本的本地聚合指标。 |
| DeepSeek 真机试用 | 宿主设置 `DATAPILOT_ENABLE_DEEPSEEK=1`，从本机环境加载 `DEEPSEEK_API_KEY`。使用同一 P5 预算台账与两个获准合成问题。 |

真实模型和 NYC 样本权限分开。密钥通过本机环境读取。对 NYC 或未获准问题启用外发会被拒绝。合成源可绑定回环 ClickHouse。安装、四种入口、配置、合成数据生成、金标验证、历史实验离线复算详见同一个使用指南。[使用与复现](docs/PROJECT_GUIDE.md) · [环境变量示例](.env.example)

扩展工作台默认本地运行。打开 Data Studio 上传自有文件，进入 Metric Studio 发布指标，再使用分析、看板和报告页面。两套新场景的本地分析、看板与辅助策略已复验；最新实际结果与版本交付限制见 [V1.0 验收](docs/V1_ACCEPTANCE.md)。[扩展使用指南](docs/PROJECT_GUIDE.md#自定义数据与看板) · [结果及限制](docs/P5_PRODUCT_EXPANSION_ACCEPTANCE.md)

最终工作台实测两套合成来源均能进入真实 SQL，并生成、筛选和保存 AI 看板。两套真实完整策略已生成，电商必需指标覆盖仍有验收缺口。[最终产品闭环验证](docs/P5_PRODUCT_FINAL_ACCEPTANCE.md) · [从自有文件开始](docs/PROJECT_GUIDE.md#从自有文件完成一次产品流程)

## V1.0 产品验收

本地单用户候选版已具备自定义导入、版本化指标、受控分析和可保存看板。真实合成场景策略完整生成 2/2，追加的电商指标覆盖复验失败并被门禁拒绝。真实 NYC 样本完成本地自定义发布与独立核算。最终验收仍为 18/19，P5-02 review。[验收记录](docs/V1_ACCEPTANCE.md)

![工作台指标配置](benchmarks/v1/metrics.jpg)

## 实验结果

| 验证 | 实测 |
| --- | --- |
| V1 全量矩阵 | 240 个题组组合，完整组可回答题 31/48。 [V1 报告](docs/P5_EVALUATION.md) |
| V2 同题比较 | 196 个组合，原版 32/48、优化版 45/48（93.75%），+27.08 个百分点。优化版全题 57/60（95.00%），端到端 P95 从 2.57 s 增至 3.12 s。 [V2 报告](docs/P5_EVALUATION_V2.md) |
| RAG 与证据 | 预登记 RAG 两臂均 16/16，本批未观察到准确率增益。221 个有效声明零误拒，172 个构造异常零漏拦。 [V2 配对及回放](docs/P5_EVALUATION_V2.md#同题配对与-rag) |
| 性能 | 同一合成快照下正式测量 430/430，最大 100 万订单，分别报告原生、受控和分析耗时。 [P3 基准](docs/P3_MULTI_ENGINE.md) |
| NYC | 100,000 行公开样本，SQLite 独立对账，两个引擎各 8/8 本地验证。 [样本与口径](docs/NYC_TAXI.md) |

## 安全、限制与许可

SQL 默认只读、单条查询、授权字段及 AST 白名单，执行还受时间、内存、行数和响应大小限制。证据核对授权及执行指纹、来源、时间窗口和业务数字。合法查询和真实数字仍可能对应错误意图。当前本地服务、同 UID worker 与合成评估的适用范围有限。日期和空月历史缺陷已在 F3 修复，当前限制包括明确指标覆盖可能失败、中文数词核验有限，以及 Docker 实际容器运行暂缓。NYC 样本无法代表整月总体或平台净收入。[安全与证据](docs/QUERY_ENGINE.md) · [完整局限](docs/TECHNICAL_REPORT.md#19-已知限制与未来扩展)

本项目参考 JetBrains Databao Agent 和 WrenAI 的架构，代码独立实现。Databao 固定版本包含 Apache 2.0 与附加条款，WrenAI 固定版本按路径分别列出 Apache 2.0 与 CC BY 4.0。DataPilot 仓库当前未声明自身分发许可。[固定版本与许可审查](references/research.md) · [开源参考](docs/REFERENCES.md)
