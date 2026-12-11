# DataPilot — 通用商业数据分析 Agent
包版本 0.1.0。已验收 17/19 项正式任务，覆盖受控查询、零售与出行分析、双引擎、知识检索、FastAPI 和自动报告。补充阶段 P4.5 的 DeepSeek 和 NYC Taxi 验证已验收。P5 综合评估与最终技术交付已获批准，正式任务状态见任务清单。[P5 执行方案](docs/P5_EXECUTION_PLAN.md) · [任务清单](docs/TASKS.md)

面向数据分析、商业分析与 AI 应用开发，提供自然语言取数、可信指标计算、分析报告和大规模数据查询。参考 JetBrains Databao Agent 与 WrenAI，独立实现，不宣称已达到企业生产标准。

## 本地开发

在项目根目录执行以下命令。P0-02 使用 macOS ARM64、uv 0.12.18 和 uv 管理的 CPython 3.12.14。首次安装需要访问 Python 下载源和 PyPI。

```bash
uv python install 3.12.14 --no-bin
uv sync --locked
uv run python -V
uv run python -c 'import datapilot; from importlib.metadata import version; print(version(datapilot.__name__))'
uv run pytest
uv run ruff check .
uv run ruff format --check .
git status
```

`uv sync --locked` 按锁文件创建并同步项目的 `.venv`，同时安装可编辑的 `datapilot` 包、数据和查询依赖以及开发工具。包导入、生成、查询演示和测试均无需 API 密钥。`.env.example` 提供后续环境变量占位。

继续开发前阅读 [AGENTS.md](AGENTS.md) 和 [任务清单](docs/TASKS.md)，每次按已批准的单个任务执行并更新 [进度](PROGRESS.md)。

## 生成零售合成数据

```bash
uv run python -m datapilot.data.retail --seed 42 --orders 128 --customers 24 \
  --start-date 2025-01-01 --end-date 2025-05-15 --as-of 2025-05-15 \
  --format both --output data/generated/retail-demo
```

输出目录须是新目录。生成数据位于 Git 忽略的 `data/` 下。命令输出 `manifest.json` 路径，可查看字段、键、行数、文件大小和 SHA-256。独立金标、完整月规则和 1 万/10 万行配置见 [零售数据使用说明](docs/RETAIL_DATA.md)。

## 运行 DuckDB 查询演示

```bash
uv sync --locked
uv run python -m datapilot.engine --dataset tests/fixtures/retail_gold \
  --database data/p1-02/retail-gold.duckdb
```

输出授权 schema、金标聚合、拒绝原因和合法 EXPLAIN。数据库目标必须是新文件。[查询引擎使用说明](docs/QUERY_ENGINE.md)

## 运行离线 Agent 演示

```bash
uv run python -m datapilot.agent
```

使用真实 LangGraph、DuckDB 与脚本模型，输出净营收结果、Query ID 及权限拒绝路径。演示无需 API Key。[Agent 接口、预算和模型配置](docs/AGENT.md)

## 运行自然语言零售分析

```bash
uv run datapilot ask --source retail_gold --as-of 2025-05-15 '最近三个完整月份的净营收是多少？'
```

CLI 离线执行授权 SQL，通过字段级证据绑定显示 380 元、真实 Query ID 和执行 SQL 指纹。它也支持完整月、线上渠道和指定单日的问题，并可演示无数据及权限拒绝。[P1-04 CLI 与数据边界](docs/NL_ANALYSIS.md)

## 启动商业分析工作台

```bash
uv run --extra ui streamlit run app/streamlit_app.py
uv run datapilot analyze --source retail_gold '最近三个完整月净营收如何变化，按渠道'
uv run datapilot analyze --source rides_gold '最近三个完整月行程收入如何变化，按出行区域'
```

工作台提供离线指标与维度分析、图表、查询证据和 Markdown 报告。[使用与配置](docs/PRODUCT_MVP.md)

## DeepSeek 模型验证

[DeepSeek 配置与验证](docs/DEEPSEEK.md) 说明如何在本机配置 `DEEPSEEK_API_KEY`、运行离线协议测试及在批准后分阶段验证真实 API。工作台与普通 CLI 默认继续离线运行。

## 运行零售规模化实验

```bash
uv run python -m datapilot.data.scaling --orders 100000 --seed 42 --output data/p3/retail-100k
```

实验记录未分区和月分区 Parquet、受限 DuckDB 物化查询、资源占用及独立对账。[规模与安全边界](docs/P3_STORAGE.md)

## 本机 ClickHouse 验证

在受控回环实例上对零售、出行运行相同的业务金标，默认 CLI 继续使用 DuckDB。[ClickHouse 启动、查询与测试](docs/P3_CLICKHOUSE_PLAN.md)

[P3 多引擎性能报告与复现实验](docs/P3_MULTI_ENGINE.md)覆盖 10 万与 100 万订单。

## 文档导航
- [产品需求](docs/PRD.md) · [技术架构](docs/ARCHITECTURE.md) · [技术选型](docs/TECH_STACK.md)
- [路线图](docs/ROADMAP.md) · [任务清单](docs/TASKS.md) · [工作流](docs/WORKFLOW.md)
- [数据规范](docs/DATA_SPEC.md) · [测试](docs/TESTING.md) · [评测](docs/BENCHMARK.md)
- [开源参考](docs/REFERENCES.md) · [P0-01 调研报告](references/research.md) · [决策](docs/DECISIONS.md) · [进度](PROGRESS.md)
- [操作提示词](prompts/PROMPTS.md)

[本地业务知识与检索复验](docs/KNOWLEDGE.md)

[本地 FastAPI、请求示例与容器配置](docs/API.md)

[定时与历史商业分析报告](docs/JOBS.md)

[NYC TLC 公开数据接入设计与受控复验](docs/NYC_TAXI.md)
