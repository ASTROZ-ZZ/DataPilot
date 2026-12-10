# 技术选型
| 层 | MVP | 后续 | 理由 |
|---|---|---|---|
| 环境 | uv 管理的 Python 3.12、pyproject.toml、uv.lock | Docker/CI | 项目使用独立 .venv，解释器补丁版本由 .python-version 固定 |
| Agent | LangGraph、LangChain 必要组件 | MCP | 显式状态与工具循环，避免多 Agent 过早复杂化 |
| LLM | OpenAI-compatible API，结构化输出 | 多模型 | 配置化供应商，不绑定单模型 |
| 数据 | DuckDB、Parquet | ClickHouse、可选 Spark | 先本地分析，后扩展仓库 |
| 语义 | YAML、Pydantic | 检索/RAG | 口径先结构化，不依赖向量库完成确定性计算 |
| 安全 | SQLGlot、引擎限制、隔离 | 更细权限 | AST 解析不能替代运行隔离 |
| 分析 | SQL、NumPy/Pandas/SciPy 按需 | 预测 | 仅受限聚合结果进入 Python |
| UI | Streamlit、Plotly | FastAPI | 优先完成产品闭环 |
| 测试 | pytest、Ruff | CI、追踪 | 可重复验收 |

P0-02 的运行时依赖为空。uv_build 用于从 `src/` 打包并可编辑安装项目，pytest 和 Ruff 仅放在开发依赖组。用 `uv sync --locked` 同步锁定环境，用 `uv run pytest`、`uv run ruff check .` 和 `uv run ruff format --check .` 验收。数据库、Agent 和 UI 依赖在对应任务按实际契约和测试结果引入。[实际运行记录](../PROGRESS.md)

P1-01 增加 PyArrow 24.0.0（Apache-2.0，安装制品元数据已检查），用同一套日期、整数和字符串类型分批写 CSV、Parquet，并验证两种格式回读等价。在 macOS ARM64、CPython 3.12.14 的锁定环境实际验证。SQLite 独立金标仅用 Python 标准库。

P1-02 锁定 DuckDB 1.5.6（MIT，安装包核心许可）和 SQLGlot 29.0.1（MIT），均在 Python 3.12.14、macOS ARM64 实际验证。DuckDB 用于 Arrow 批次物化、只读执行与原生语句分类，SQLGlot 用于 DuckDB 方言 AST、作用域绑定和受限表投影。SQLGlot 备用语法日志抑制点属于版本相关接口，升级时需要复验。[查询引擎使用说明](QUERY_ENGINE.md)

P1-03 在 Python 3.12.14、macOS ARM64 验证 LangGraph 1.3.0、OpenAI SDK 2.54.0、Pydantic 2.14.4。LangChain Core 1.9.2 是 LangGraph 的传递依赖。现有传递依赖 LangSmith 0.16.10 用于显式关闭 tracing，HTTPX 0.29.0 作为测试依赖提供内存 transport。SDK 配置和错误映射有离线证据，真实模型 API 待授权。[状态图与模型配置](AGENT.md)

P1-04 使用标准库 argparse 注册 `datapilot ask`，以整数执行金额单位转换。沿用锁定版本的 LangGraph、Pydantic、SQLGlot 和 DuckDB，未新增运行依赖。[离线分析](NL_ANALYSIS.md)

P2-04 的可选 `ui` 依赖锁定 Streamlit 1.68.0 和 Plotly 6.9.0。前者提供本地交互和 AppTest，后者渲染趋势、维度及贡献。核心 CLI 可以只安装基础依赖。

P3-01 沿用 PyArrow 24.0.0、DuckDB 1.5.6。用 Snappy 和固定订单 row group，比对未分区与月分区布局。未引入新依赖。[执行记录](P3_STORAGE.md)

P3-02 验证 ClickHouse 26.11.14.9 原生 macOS ARM64 制品，HTTP 客户端使用 Python 标准库，数据批次沿用 PyArrow，方言转换复用 SQLGlot。Python 依赖与锁文件保持原样。[部署与复现](P3_CLICKHOUSE_PLAN.md)

P4-01 使用 Python 自带的 SQLite FTS5 建立本地知识索引，采用中文双字词组、英文词项与 BM25。使用现有 Python 环境，无新增依赖。[检索基线](KNOWLEDGE.md)

P4-02 锁定 FastAPI 0.166.0 和 Uvicorn 0.56.0，使用已有 Pydantic 构建响应契约、标准 logging 发布结构化事件。Uvicorn 与 UI 使用同一锁定版本。Docker 配置等待真实运行时验证。[API 与部署](API.md)

P4-03 使用 Python 标准库的 sqlite3、zoneinfo 和 Unix 文件锁，执行每日、每周或每月单次时钟检查。本地持久化避免引入常驻服务或新的调度依赖。[任务复现](JOBS.md)
