# 项目进度 / 会话交接

更新日期：2026-12-17。正式任务已全部验收 **19/19**，`P5-02` 及 `F2`、`F5`、`F6` 均已获负责人批准标记为 `done`，DataPilot 本地单用户 V1.0 产品正式交付（全部历史实验、失败记录、真实执行轨迹、截图和预算台账完整保留）。

## P0-01 最终验收 · done

项目负责人批准验收。已复查两个固定提交及许可和源码链接、正常与异常调用链、后续任务映射、未运行测试及未确认事项。开工前文件基线仅含 16 份 Markdown，未发现第三方源码引入。调研报告原样保留。上一轮通过 GitHub 只读接口获取提交、完整文件树与固定 ref 文件，静态核验 268 条固定链接和 138 处行号引用。上游测试、真实数据库、模型 API 和性能验证仍为未运行。外部制品许可和 Wren 私有运行时细节仍待对应集成前核查。[调研报告](references/research.md)

## P0-02 环境与仓库 · done

项目负责人批准验收。复验 `uv sync --locked`、项目包导入、pytest（1 passed）、Ruff lint 和格式检查均通过。确认实际解释器来自项目 `.venv`，并复核了文件清单及忽略规则。

- **环境。** macOS 15.0 ARM64，uv 0.12.18，uv 管理的 CPython 3.12.14 和项目专用 `.venv`。采用相同版本的 uv_build 作为构建后端。DataPilot 0.1.0 可编辑安装，运行时无第三方依赖。锁定的开发工具为 pytest 9.2.0 和 Ruff 0.17.6。本机安装的传递依赖为 iniconfig 2.3.1、packaging 26.4、pluggy 1.7.0、Pygments 2.21.0。Windows 条件依赖 colorama 0.4.6 只在锁文件中。
- **Git。** P0-02 初始化了本地 `main`。本轮复验后，按授权检查 23 个候选文件和暂存内容，保存唯一初始提交 `4e8ada1f0bf208bebef18fe3aea0ac50ebfe5237`（`chore: initialize DataPilot project and specifications`）。无远程，P1-01 的变更未暂存。上一阶段对 23 个应忽略路径和 6 个应保留路径运行了 `git check-ignore -q --no-index`，本轮重新抽查并确认实际生成目录被忽略。
- **新建。** `.gitignore`、`.env.example`、`.python-version`、`pyproject.toml`、`uv.lock`、`src/datapilot/__init__.py`、`tests/test_smoke.py`。Git 和 uv 分别创建本地 `.git/` 与 `.venv/`。
- **修改。** `README.md`、`PROGRESS.md`、`docs/ARCHITECTURE.md`、`docs/BENCHMARK.md`、`docs/DATA_SPEC.md`、`docs/DECISIONS.md`、`docs/PRD.md`、`docs/ROADMAP.md`、`docs/TASKS.md`、`docs/TECH_STACK.md`、`docs/TESTING.md`。
- **决策同步。** 已同步 ADR-009 至 ADR-015，登记 ADR-016 与 ADR-017。P5-01 现在依赖 P2-05，P3/P4 的已有成果按可用性纳入汇总。人均付费金额暂列候选计算口径，公式及金标由 P2-01 确认。[技术决策](docs/DECISIONS.md)

### 实际运行

| 命令 | 结果 |
|---|---|
| `git init -b main` | 沙盒内写入 .git 被拒（1）；用用户已授权的沙盒外执行后成功（0） |
| `uv python install 3.12 --no-bin` | uv 安装 CPython 3.12.14 ARM64（0），未更改系统或 Anaconda 的 Python 命令 |
| `UV_CACHE_DIR="$PWD/.uv-cache" uv lock` | 首次网络 DNS 失败（2），获准联网重试后解析 8 个锁定包（0） |
| `uv run python -V` | Python 3.12.14（0） |
| `uv sync --locked` | 首次创建 .venv 并安装本项目与开发工具，锁定同步复跑通过（均为 0） |
| `uv run pytest` | 1 passed（0），验证安装包可导入，且包元数据版本与项目配置一致 |
| `uv run ruff check .` | All checks passed（0） |
| `uv run ruff format --check .` | 18 files already formatted（0） |
| `uv run python -c 'import datapilot; from importlib.metadata import version; print(version(datapilot.__name__))'` | 包版本 0.1.0（0），另核对解释器位于 .venv、架构为 arm64，模块来自 src/datapilot |
| `git status` | main 上无提交，工程文件未暂存（0）。`git remote -v` 无输出，`git log -1 --oneline` 因分支尚无提交返回 128 |

沙盒内默认用户缓存访问受限，验收命令使用 `UV_CACHE_DIR="$PWD/.uv-cache"`。P0-02 验收覆盖工程环境，数据库和 LLM 集成、规模性能与其他平台兼容性未纳入该阶段测试。

## P1-01 零售测试数据 · done

项目负责人已验收。最终复跑确认锁定环境、15 项测试、Ruff 检查和格式、Git diff 检查全部通过。五表类型和键、固定种子、CSV/Parquet 回读及 SQLite 独立金标由真实测试验证，380 元的订单粒度净营收与 560 元的扇出结果均可复现。

已检查 Git diff 和 21 个暂存文件的路径、大小与常见敏感内容匹配，并创建授权的本地提交 `377d1eb4d217d32170578724f7dde79cc923b33d`，提交信息为 `feat: add reproducible retail datasets and independent golden fixtures`。生成数据、数据库和缓存均被排除。

- **范围。** 交付手工金标 `retail_gold` 和可配置生成器 `demo_retail`，维持四张核心表的列和粒度。零售合成源通过原有 `product_id` 关联补充维表 `products`，提供商品类别。`manifest.json` 记录来源、合成标记、配置、版本、字段、键、粒度、行数、订单日期范围、文件大小和 SHA-256。
- **新建。** `docs/RETAIL_DATA.md`、`src/datapilot/data/{__init__,schema,retail,export}.py`、`tests/fixtures/retail_gold/` 中的五张 CSV 和 `expected.json`、`tests/test_retail_gold.py` 及 `tests/test_retail_generator.py`。
- **修改。** `pyproject.toml`、`uv.lock`、`README.md`、`docs/DATA_SPEC.md`、`docs/TECH_STACK.md`、`docs/TESTING.md`、`docs/TASKS.md`、`PROGRESS.md`。
- **依赖。** 用 `uv add 'pyarrow>=23,<25'` 安装并锁定 PyArrow 24.0.0。安装制品声明 Apache-2.0，实际运行环境为 macOS ARM64、CPython 3.12.14，确认可用 Snappy、Arrow CSV 和 Parquet 读写。金标基于标准库 SQLite、整数分和精确分数。
- **口径。** 参考日 2025-05-15（UTC），最近三个完整月为 `[2025-02-01, 2025-05-01)`。仅按演示订单日期归属退款。人均付费金额分子、退款正式归属和缺数展示在 P2-01/02 明确。未实施 P1-02 查询引擎、真实模型集成或大规模性能评测。[数据使用说明](docs/RETAIL_DATA.md)

### 实际生成

`uv run python -m datapilot.data.retail --seed 42 --orders 128 --customers 24 --start-date 2025-01-01 --end-date 2025-05-15 --as-of 2025-05-15 --format both --output data/generated/p1-01-retail-128` 成功，实际订单日期从 2025-01-04 到 2025-05-14。以下字节数来自已落盘文件。

| 表 | 行数 | CSV 字节 | Parquet 字节 |
|---|---:|---:|---:|
| customers | 24 | 546 | 1,230 |
| channels | 3 | 53 | 768 |
| products | 6 | 188 | 1,156 |
| orders | 128 | 4,642 | 4,444 |
| order_items | 261 | 3,960 | 4,217 |

数据文件与 manifest 共 27,304 字节。逐表回读两种格式后业务记录一致，实际文件 SHA-256 与 manifest 一致。相同参数在临时目录再次生成，`cmp` 确认 10 个数据文件和 manifest 均逐字节相同。1 万行和 10 万行是预留配置，本轮未运行。

### 实际检查

| 命令或检查 | 结果 |
|---|---|
| P0-02 锁定安装、包导入、pytest、Ruff、忽略规则复验 | 通过。原始 smoke 1 passed，23 个暂存文件经过文件类型、规模和敏感内容候选扫描 |
| `uv sync --locked` | 0，检查 8 个已安装包 |
| `uv run pytest tests/test_retail_gold.py` | 8 passed（0），在生成器实现之前独立通过 |
| `uv run pytest` | 15 passed（0），包含金标和真实文件集成 |
| `uv run ruff check .` | 0 |
| `uv run ruff format --check .` | 首次报告 4 个文件需格式化（1），定向运行 Ruff formatter 后全量复跑通过（0） |
| 数据生成、CSV/Parquet 回读、校验和与重复输出对比 | 通过（0）。一次回读出现 macOS 沙盒限制 PyArrow 读取 CPU 特征的提示，校验完成 |
| `git diff --check`、`git status` 和 `git check-ignore` | 通过。P1-01 尚未暂存或提交，真实生成目录被排除 |

### 2026-12-09 复验

- `uv sync --locked`、项目包导入、`uv run pytest`（15 passed）、`uv run ruff check .`、`uv run ruff format --check .`（25 个文件）及 `git diff --check` 均通过。
- 用相同参数重新执行生成命令，将复验数据写入临时目录。五张表的 CSV 与 Parquet 回读等价，10 个数据文件及 manifest 与既有产物一致，合计 27,304 字节。
- 复核初始提交的 23 个文件、常见敏感内容匹配、Git 忽略规则和任务状态。仓库只有初始提交，暂存区无变更，未配置远程。P1-01 仍为 `review`。

## P1-02 DuckDB 受限查询 · done

项目负责人已最终验收。复核了授权和执行指纹、SELECT 与 EXPLAIN 篡改测试、81 项全量及 66 项引擎测试记录、连续 20 次超时回收日志，并确认只读配置、权限错误不可重试、同 UID worker 和指纹的安全边界均符合批准范围。本地提交为 `c8bfad706624ec1df35449988d14934df460753a`。提交前后核对了差异和 19 个预期文件，排除了本地日志、数据库、生成数据、密钥、缓存及无关源码。

- **交付。** 新增 `src/datapilot/engine/{__init__,__main__,_worker,catalog,duckdb_engine,ingest,models,sql_policy}.py`、`tests/test_duckdb_engine.py` 和 `docs/QUERY_ENGINE.md`。修改 `README.md`、`pyproject.toml`、`uv.lock`、`PROGRESS.md` 及 `docs/{ARCHITECTURE,DECISIONS,TASKS,TECH_STACK,TESTING}.md`。新增实现决策 ADR-018 和 ADR-019。
- **版本。** DuckDB 1.5.6 与 SQLGlot 29.0.1 已锁定。在 Python 3.12.14、macOS ARM64 环境读取了 DuckDB 安装包的 connect、extract_statements、fetchmany 文档和许可，以及 SQLGlot 安装包的作用域、限定列和备用语法日志实现。Arrow 批次导入及两种格式回读使用既有 PyArrow 24.0.0。
- **链路。** 可信导入校验五表文件和 schema，创建 PK/FK 后原子发布新库。执行和 EXPLAIN 共用 AST 授权及逐表列投影。工作进程只读、禁外部访问和扩展自动加载，配置锁定。成功、拒绝、超时、取消和执行故障可通过应用生成的 Query ID 与结构化证据关联。证据保存 SQL 指纹及固定错误说明。
- **实测。** 128 笔订单的小型源用于资源测试。截止时间设为 1.6 秒的一次探针在 1,603.536 ms 返回超时，工作进程已进入执行，退出码 -9，后续查询返回 128。集成测试另验证该 PID 不存在、显式取消后可继续执行，以及 4 MiB 下真正触发 DuckDB 内存超限。返回上限、字节和 AST/SQL 长度预算均验证。
- **限制。** 进程隔离提供生命周期控制，尚未测进程级内存额度或操作系统沙箱。结果限制不能代表扫描量。Query ID 证明输入与结果关联，JOIN 产生的 560 元仍需业务语义层识别。未运行大规模压力、跨平台、模型、LangGraph 或 ClickHouse 测试。[查询引擎说明](docs/QUERY_ENGINE.md)

### 实际运行

| 命令或检查 | 结果 |
|---|---|
| P1-01 `uv sync --locked`、pytest、Ruff 检查、格式与提交扫描 | 15 项测试通过，21 个候选及暂存文件通过检查 |
| `uv add 'duckdb>=1.5,<1.6' 'sqlglot>=29,<30'` 与 `uv add --offline 'sqlglot==29.0.1' 'duckdb==1.5.6'` | 实际安装后固定为已验证版本 |
| `uv sync --locked` | 0，核对 10 个已安装包 |
| `uv run pytest` | 59 passed，0 failed，0 skipped，其中 44 项为 P1-02 |
| `uv run ruff check .` 与 `uv run ruff format --check .` | 均通过 |
| `uv run python -m datapilot.engine --dataset tests/fixtures/retail_gold --database data/p1-02/check.0XQvqy/gold.duckdb` | 五表物化，有效订单 6、付费用户 3，支付、退款和净营收分别为 44,000、6,000、38,000 分。普通 EXPLAIN 返回 physical_plan，通配查询按策略拒绝 |
| 同一入口调用 `--dataset data/generated/p1-01-retail-128 --source-id demo_retail --format parquet --database data/p1-02/check.0XQvqy/demo.duckdb` | 五表物化、合法聚合、拒绝示例和普通 EXPLAIN 全部成功 |
| `git status`、`git diff --check`、Git 忽略和提交历史核对 | 通过。两个授权的本地提交，P1-02 未暂存或提交，生成和数据库目录被忽略 |

早期运行探针发现 CSV 的 Arrow 读取结果带可空标记，改由 DuckDB 的 NOT NULL 约束验证，保留实际字段类型。DuckDB 只读连接在关闭外部访问时拒绝修改 temp_directory，改用 0 字节 spill 配额，并复验实际只读查询与资源超限。沙盒限制 PyArrow 探测部分 CPU 特征的提示未影响导入和测试。

### 2026-12-09 最终安全补充验收

- **SQL 与证据。** 父进程对原始文本计算严格 UTF-8 的 SHA-256，再对授权改写后的精确语句计算授权指纹。worker 在原生类型检查和执行前对收到的同一文本复算。SELECT 和 EXPLAIN 的真实 IPC 测试都将 SQL A 换成 B 并保留 A 的指纹，均在执行前拒绝。清晰区分原始、授权和执行指纹，拒绝错误可序列化为 `retryable=false`。SHA-256 仅用于内容完整性比对。
- **策略覆盖。** 新增 21 项安全测试，包括 16 个 SQL 拒绝用例、两个 SELECT/EXPLAIN 精确指纹用例、两个实际进程的替换拒绝用例和一个 worker 配置/UID 探针。另新增一项重复超时测试。现有作用域与原生配置测试也扩展了未授权嵌套引用和配置重新启用的断言。
- **真实配置。** worker UID/EUID 与父进程均为 501。实际 DuckDB 连接为 `read_only`，external access、扩展自动安装和加载均为 false，lock_configuration 为 true，内存 `256.0 MiB`，线程数 2，spill `0 bytes`，disabled_filesystems 为空。配置锁定经过原生连接实测。进程使用 Popen，保持宿主身份与文件权限，无独立 OS 沙箱或 cgroup 硬额度。
- **重复执行。** 额外使用 `uv run pytest tests/test_duckdb_engine.py -vv -s -k 'twenty_consecutive or explicit_cancel or worker_observes'`，3 项全过。1.6 秒预算下连续 20 次超时均进入执行路径，退出码均为 -9，实测 1,602.122–1,604.129 ms。逐个使用 waitpid 与 PID 探测确认进程已回收、无僵尸，文件集合无新增。恢复查询返回 128。显式取消退出码为 -9，回收后恢复查询返回 1。
- **命令输出。** `uv sync --locked`、`uv run pytest --collect-only -q`（81 项）、引擎详细测试（66 项通过）、全量 `uv run pytest`（81 项通过）、额外重复测试、Ruff 检查和格式、`git diff --check` 与 `git status --short` 均记录在 [本地验收日志](logs/p1-02-final-2026-12-09.7dfWeh/)。失败 0、跳过 0。未运行跨平台、生产环境资源压力测试及 OS 沙箱/进程硬额度验证。
- **文件。** 本次修改 `src/datapilot/engine/{_worker,duckdb_engine,models,sql_policy}.py`、`tests/test_duckdb_engine.py`、`docs/{QUERY_ENGINE,TESTING,DECISIONS,TASKS}.md` 与 `PROGRESS.md`。日志由 Git 忽略。P1-02 保持 `review`，未暂存或提交，P1-03 仍为 `todo`。

## P1-03 模型适配与 LangGraph 单 Agent · done

- **交付。** 新增 `src/datapilot/llm/{__init__,models,adapter}.py`、`src/datapilot/agent/{__init__,__main__,graph,nodes,state,tools}.py`、`tests/{test_agent_offline,test_model_adapter}.py` 和 `docs/AGENT.md`。更新 `.env.example`、`pyproject.toml`、`uv.lock`、`README.md`、`PROGRESS.md` 及 `docs/{ARCHITECTURE,DECISIONS,TASKS,TECH_STACK,TESTING}.md`。
- **版本。** macOS ARM64、Python 3.12.14。锁定 LangGraph 1.3.0、OpenAI 2.54.0、Pydantic 2.14.4、LangSmith 0.16.10、开发测试依赖 HTTPX 0.29.0。LangChain Core 1.9.2 由 LangGraph 传递引入。核对了已安装库的状态图、工具请求和 tracing 实现。
- **运行边界。** 受控工具只访问 P1-02 Engine。应用绑定授权源和预算、保留本地查询行和计划、验证同一请求的成功 SELECT 引用。模型只得到有限的授权 schema、结果元数据和固定错误码。临时模型错误可重试一次，SQL 解析错误最多修复两次。权限、指纹、来源、超时及资源超限终止当前执行。远程 tracing 显式关闭。

| 命令或检查 | 实际结果 |
|---|---|
| `uv sync --locked` | 成功，锁文件解析 52 个包，核对当前环境 50 个包 |
| `uv run pytest --collect-only -q` | 收集 124 项 |
| `uv run pytest tests/test_agent_offline.py tests/test_model_adapter.py` | 43 项通过，其中 28 项覆盖 Agent，15 项覆盖模型及 SDK |
| `uv run pytest` | 124 项通过，0 失败，0 跳过，45.60 秒 |
| `uv run ruff check .`、`uv run ruff format --check .` | 全部通过，47 个文件格式合规 |
| `git diff --check`、`git status --short` | 差异检查通过，P1-03 保留为未暂存改动 |
| `uv run python -m datapilot.agent` | 正常路径返回净营收 38,000 分，真实 Query ID 为 `281a32bb54164cb084bc9d2f2a0f3932`。拒绝路径为 `permission_denied`，模型调用与引擎工具调用各 1 次 |

实测输出保存在 [本地验收日志](logs/p1-03/final.LxkfX5/)，由 Git 忽略。供应商真实 API smoke 单独列为 1 项未运行，须另获 endpoint、模型、密钥和费用范围授权。真实供应商工具调用、usage 和自然语言能力尚未验证。模型可见摘要当前仅含元数据，通用执行错误保守终止，图状态仅保留在单次运行中。

**最终复验。** 已核对任务卡、真实 StateGraph、授权来源、结构化工具、不可修复的安全错误、SDK 零内部重试、循环预算及本次运行 Query ID 引用。重新执行锁定同步、收集、全量 pytest、Ruff 检查和格式、Git 差异检查、工作区检查及离线演示。124 项收集并通过，0 失败、0 跳过，45.80 秒。演示实际返回 38,000 分，拒绝路径只调用模型一次。真实外部 API smoke 为未验证，待另行授权。[最终验收日志](logs/p1-03-accept.mmQbp1/)

**本地版本。** 已审查 22 个暂存文件，P1-03 保存为 `032644e9a29aa0b76b9660aa2a2cb314e7d9ee54`。

## P1-04 自然语言零售分析 · done

- **交付。** 新增 `src/datapilot/cli.py`、`src/datapilot/agent/analysis.py`、`tests/test_nl_analysis.py`、`docs/NL_ANALYSIS.md`。修改 `pyproject.toml`、`src/datapilot/agent/{graph,nodes,state,tools}.py`、`src/datapilot/llm/{adapter,models}.py`、`README.md`、`PROGRESS.md` 和 `docs/{AGENT,ARCHITECTURE,DECISIONS,TASKS,TECH_STACK,TESTING}.md`。新增 CLI entry point，依赖锁定版本不变。
- **发布边界。** 原有 Engine 做 SQL 授权与受限执行。业务答案只取本次成功的预审订单粒度查询、有效 Query ID 和匹配的实际字段。模型只看到已批准的单个聚合值，输出由应用精确换算分到元。应用展示执行 SQL 指纹。完整实际执行 SQL 未保留，界面标明原因。
- **实测金标。** 最近三个完整月 380 元，附 6 笔有效订单、3 位付费用户、440 元支付及 60 元退款的集成测试证据。实际 CLI Query ID 为 `4fa62c7404ab4b83b0b2ba9af740b9e5`。最近一个完整月 140 元，线上渠道 230 元，2025-03-03 无数据且保留 null 证据。通配字段请求被拒绝，`retryable=false`、未执行、无业务声明。测试另证明技术上可成功执行的扇出查询得到 560 元时无法成为当前问题的答案。
- **限制。** OpenAI-compatible adapter contract 已验证，但真实供应商模型能力未验证。外部 API smoke 1 项未运行。CLI 仅支持有限的预审零售问题。SQL 解析错误可修复，预算默认 2 次。通用语义、数据覆盖度、跨查询数字复核与真实供应商输出质量待后续评估。

| 实际命令或检查 | 结果 |
|---|---|
| `uv sync --locked`、`uv run pytest --collect-only -q` | 同步成功，收集 149 项 |
| `uv run pytest tests/test_nl_analysis.py -q` | 25 项通过，14.03 秒 |
| 首次 `uv run pytest` | 148 项通过、1 项失败，43.87 秒。既有连续超时测试首次 worker 在标记执行开始前达到 1.6 秒截止 |
| 复跑 `uv run pytest` | 149 项通过，其中 124 项为回归。0 失败、0 跳过、0 xfailed，73.57 秒。保持引擎预算与原有断言 |
| `uv run ruff check .`、`uv run ruff format --check .`、`git diff --check` | 全部通过，51 个文件格式合规 |
| `git status --short` | P1-04 未暂存，HEAD 为已批准的 P1-03 提交 |
| 五条 `uv run datapilot ask` | 四条业务命令退出 0，拒绝命令按契约退出 1 |

复现命令见 [自然语言 CLI](docs/NL_ANALYSIS.md)。原始输出见 [首次验证日志](logs/p1-04-final.nCBlyQ/) 和 [最终复验日志](logs/p1-04-accept.g7CnlM/)，均由 Git 忽略。验收后建议确认 P2-01 的指标口径、JOIN 基数和批准出模字段。

**2026-12-10 最终验收。** 原 149 项全部通过，新增 1 项执行前超时回收测试，共 150 项通过，33.52 秒。20 次真实执行超时保留 worker 回收、指纹与连续查询断言。重复测试改用 worker STARTED 后 0.2 秒的执行子预算，总查询截止独立保留。五条 CLI 复验维持四个业务结果及一个安全拒绝。真实外部 API 单列未验证，不阻塞 P2。[实际验收日志](logs/p1-04-accept-final.1bZkQe/)

P1-04 本地提交为 `39c067e1f614688acbcc9936a398426f6e13dab2`。

## P2-01 业务语义层 · done

TOML 与 Pydantic 注册六个零售指标、日期、地区、渠道和订单粒度。编译器核对引擎授权 Schema 中的字段类型、PK 和 FK。实际金标净营收为 380 元，560 元的明细扇出结果不能进入指标发布路径。ARPPU 使用毛支付，退款归属订单日期。空计数为 0，聚合金额和零分母比率保留 null。登记 ADR-023/024。无新增依赖。

`uv run pytest tests/test_semantic.py tests/test_nl_analysis.py -q` 通过 36 项（11 项新增、25 项回归），15.31 秒。真实 API 未运行。[运行日志](logs/p2-01-tests.log)

## P2-02 商业分析 · done

复用受控语义查询得到 KPI、完整月趋势、环比/同比、渠道与地区拆解。品类使用单独的明细标价金额，避免误归因订单净营收。按可加指标核对维度变化与总变化完全一致，处理新增、消失、负值、零基期和总变化为零。异常变化为不小于 20% 的描述性规则。2025 年 4 月对 3 月总变化为 0 元，线上 −30 元、门店 −60 元、合作渠道 +90 元。同比基期未覆盖时明确缺失。

联合验证 `uv run pytest tests/test_business_analysis.py tests/test_semantic.py -q` 共 16 项通过，14.05 秒。首次测试发现共享 fixture 未注册，迁移到 conftest 后复验通过。[测试日志](logs/p2-02-recheck.log)

## P2-03 证据与结果验证 · done

应用维护单次运行结果台账。指标、版本、时窗和角色都与编译请求核对，拒绝历史、缺失、冲突或错误单位的引用。事实及确定性计算分别标注，贡献同时绑定分组、总量和基期记录。金额与百分比在发布时使用精确有理数半入舍入，Markdown 保留证据 ID、Query ID、快照和执行指纹。模型解释与未验证假设不作为事实发布。

`uv run pytest tests/test_evidence.py tests/test_business_analysis.py -q` 通过 9 项，其中 4 项新增。无新增依赖，真实供应商未运行。[测试日志](logs/p2-03-final.log)

## P2-04 商业分析工作台 · done

Streamlit 提供数据源与参考日、离线业务问题、KPI、趋势、维度及贡献图、证据和 Markdown 下载。用户可接着输入「按地区」沿用指标与日期。工作台和 CLI 都通过原 LangGraph 的受控语义工具调用，应用编译 SQL、发布证据并保持模型无数据库连接。实际零售演示返回 380 元和 7 个查询证据。

Streamlit 1.68.0 和 Plotly 6.9.0 独立放入 ui extra。官方制品下载出现 TLS EOF，使用设备已配置的 PyPI 镜像并按锁定哈希安装后，`uv sync --locked --extra ui` 验证通过。真实本地 Streamlit 服务器健康检查与首页均返回 200，验证后停止服务。AppTest 验证金额、三张图、报告、按地区追问及错误提示。带界面回归共 36 项通过，29.26 秒。真实 API 尚未运行。[界面测试日志](logs/p2-04-final.log) · [启动指南](docs/PRODUCT_MVP.md)

## P2-05 合成出行和阶段基线 · done

沿用 PRD 冻结的合成出行收入场景。新增真实 PK/FK 数据源、三个指标、手写 CSV 与独立预期。通过原 Agent、语义编译、DuckDB 引擎和证据台账执行两个场景。CLI 三个完整月实测零售 380 CNY，出行 150 USD；出行月度为 30、40、80 USD，4 月同比基期 35 USD。真实 Streamlit 本地 HTTP 健康和首页返回 200，AppTest 切换两个业务源并校验图表、下载和空窗反馈。验证后停止本地服务。

`uv sync --locked` 与 `uv sync --locked --extra ui`、Ruff 检查与格式、Git 差异检查通过。最终全量 pytest 收集与通过 178 项，0 失败、0 跳过，72.41 秒。基线 36/36，执行、数值、证据各 33/33，安全拒绝 2/2，另验扇出结果不可发布。P50 为 792.096 ms，P95 为 2684.075 ms，模型及工具各 34 次，86 次引擎请求、0 次修复。真实供应商 API 与大规模数据性能未验证。模型计数为确定性路由。

[阶段原始输出](logs/p2-final.D1wGxU/) · [产品使用](docs/PRODUCT_MVP.md) · [评测口径](docs/BENCHMARK.md)

## DeepSeek 独立模型集成 · 离线已验证 / 真实 API 未验证

2026-12-10。DeepSeek profile 复用 OpenAI SDK，固定官方 endpoint，默认 Flash，显式 Non-thinking，使用 `max_tokens`。后继轮按真实工具 ID 回传最新工具调用及已投影结果。新增显式付费入口和全局请求上限。默认 CLI、Streamlit、查询引擎、P3 状态和依赖保持原样。

定向验收共 31 项通过，其中 16 项为 DeepSeek 新增测试。真实 LangGraph 与 DuckDB 使用内存 HTTP transport 复核三完整月 380 元、一完整月 140 元及渠道聚合 230/90/60 元，并验证权限拒绝、错误响应和请求预算。全量收集及通过 194 项，0 失败、0 跳过，187.15 秒。Ruff 检查、格式及 Git 差异检查通过。加窄真实验证入口的 Schema 授权后，DeepSeek 定向 16 项亦通过。

用户仅批准一次 Flash Smoke，输出上限 32 Token，费用预算 US$0.001。当前本机 `.env` 未加载可用 `DEEPSEEK_API_KEY`。真实调用和费用均为 0，未验证认证和真实用量。真实 Agent 仍待单独授权。P4 收尾新增可实测两业务场景的模型选计划入口和 8 KiB DeepSeek 请求体预算。定向复验 32 项通过，含 17 项 DeepSeek；仍未检测到可用本机凭据，真实请求为 0。

[配置与验收命令](docs/DEEPSEEK.md) · [离线运行日志](logs/deepseek-offline.So3o8T/)

## P3-01 Parquet 与规模化处理 · done

当前 HEAD 基线为 P2-05 的 21678e0，工作区另含 16 项未提交的 DeepSeek 测试。开工前基线 194 项通过，P2 独立用例 36/36。阶段测试与评估均使用离线模型。

固定种子 42 完成 10 万和 100 万笔订单的双布局实验，实际明细为 200,405 和 1,999,820 行。4 月宿主解码行数由 100,000 降至 6,237、由 1,000,000 降至 61,816，独立净营收与 SQL 一致。两种 Parquet 只通过可信流程物化后提供给受限 DuckDB。宿主峰值为 215,203,840 B 和 301,121,536 B。按运行护栏停在 100 万行，1,000 万行及可选 1 亿行未执行。

最终全量复验 201 项通过，P2 独立用例 36/36，锁定同步、Ruff 和 Git 差异检查通过。不包含真实 API 或 ClickHouse 请求。[阶段验收日志](logs/p3-01-accept.fdeoso/) · [实际规模与安全边界](docs/P3_STORAGE.md)

## P3-02 双引擎适配 · done

2026-12-10。用户批准本机原生 ClickHouse，已校验 26.11.14.9 发布包并启动回环服务。可信 ArrowStream 导入复用小型零售、出行金标和现有 10 万订单快照。真实只读、资源测试和按 ID 取消均通过。

全量回归 212 passed in 123.41s (0:02:03)。两引擎各通过 36/36 独立金标，净营收各为 380 元。真实模型请求 0 次。金标与 CLI 日志位于 data/p3-clickhouse/accept-1796911823，恢复全量验收位于 logs/p3-02-resume.WJehxi。

[部署、验收命令与限制](docs/P3_CLICKHOUSE_PLAN.md)

## P3-02 / P3-03 开发断点

P3-02 本地提交为 `1a13a4a32c33c33c27be5c416dd5f45a6be5ba0e`。中断前完成了真实适配器和 36 个双引擎金标，核心回归 209 通过、3 个 UI 跳过。恢复后沿用原临时实例及三个金标快照，核对行数和只读账户，按锁定摘要及文件清单从本地缓存恢复 UI 环境。定向 17 项和全量 212 项通过。Git 仅沿用上个提交的作者身份完成本地提交。

P3-03 复用 P3-01 已有的 10 万及 100 万订单快照，各导入 ClickHouse 一次并保留绑定。新增固定工作负载、逐样本 runner 和实际性能报告。实际监听进程为启动进程的子进程，修改护栏覆盖整个进程树。此前仅父进程的 RSS 记录未用于性能报告。两个规模完成 474 次采样，430 次正式样本均匹配，380 次受控样本证据均有效。最终继续使用已导入的快照验收，两个引擎各 36/36。全量复验 214 passed in 119.72s (0:01:59)，Ruff 及 Git 差异检查通过。真实模型请求 0 次。临时 ClickHouse 服务已关闭。P3-03 进入 review，P4 / P5 尚未开始。提交前 HEAD 为 `1a13a4a`。下一步由用户验收 P3-02 / P3-03 和性能报告。

[性能数据与方法](docs/P3_MULTI_ENGINE.md) · [恢复与最终验收本地输出](logs/p3-03-bench.79DF0k/)

## P3 最终验收 · done

2026-12-10 用户正式验收 P3-01、P3-02、P3-03，开发提交分别为 5b526c4、1a13a4a、d5023de。已核对保留日志与测量样本。全量 214/214，双引擎各 36/36，430/430 次正式测量及 380/380 证据通过，最大为 100 万订单、1,999,820 条明细。接受千万级、严格冷缓存及逐查询峰值内存未测。临时服务此前已回收。当前开始 Phase A 离线模型收尾及 P4 基线，付费模型验证独立记录。

## P4-01 本地业务知识检索 · review

SQLite FTS5、双语词项和 BM25 索引支持语料更新、域过滤及带指纹引用。新增 knowledge 模块、独立评估及 LangGraph 受控工具。24 个问题，Recall@3、Hit Rate@3、MRR 均 1.0，4/4 正确空返回。三项专项通过，全量 218/218（130.95 秒），两引擎各 36/36，Ruff 和 Git 差异检查通过。基线提交 c32c85d，临时服务已退出。下一步用同一应用服务接入 API 与可观测性。[检索方法](docs/KNOWLEDGE.md) · [本地验收日志](logs/p4/rag/)

## P4-02 API、日志与容器配置 · review

基于 68104cb 新增 ApplicationService、FastAPI 本地接口、结构化关联日志及容器配方。真实 127.0.0.1 HTTP 验证健康、就绪、OpenAPI、DuckDB 零售 380 CNY 和 ClickHouse 出行 150 USD。专项覆盖授权、脱敏、请求上限、并发、超时和取消信号。全量 223/223（147.80 秒），两引擎各 36/36，锁定依赖、Ruff 和 Git 差异检查通过。容器构建与运行尚未验证，本机缺少 Docker。回环服务已回收。下一步接入任务状态、定时执行和验证报告。[API 指南](docs/API.md) · [本机验收输出](logs/p4/api/) · [HTTP 日志](logs/p4/api-http-events.log)

## P4-03 自动化报告 · review

已实现一次性时钟检查、SQLite 运行台账、受控重试和原子报告。定向五项通过。真实演示已产生 4 月 140.00 CNY，重复运行复用同一 Run ID。3 月历史报告按 40.00% 环比触发本地告警。当前基线为 d1dccd7。双引擎各 36/36，全量 228/228（161.52 秒），锁定依赖、Ruff 和 Git 差异检查通过，临时服务已退出。用户已选择 Docker 待验证，并批准限制在 10,000 行和 10 MiB 内的 NYC 公开样本。下一步接入已获批准的公开样本。日志在 logs/p4/jobs。

## P4 最终复验 · review

P4-01、P4-02、P4-03 本地提交分别为 68104cb、d1dccd7、9f9d9f5。最终基线由 Desktop 上的 macOS ARM64/Python 3.12.14 环境运行，锁定 79 包、实际核对 76 包，230/230 测试通过（142.41 秒），无失败和跳过。两个引擎各通过 36/36 独立金标。实际回环 Uvicorn 返回健康、就绪、OpenAPI，并得到 DuckDB 零售 380 CNY 和 ClickHouse 出行 150 USD。Ruff、格式、Git 差异检查通过。回环服务结束后核对无监听与残留进程。

补充 NYC 数据接入包括字段投影、样本上限、正式与合成来源区分、独立 SQLite 对账。NYC Open Data 行级接口仍返回 403，TLC 发布文件仅完成文件尾元数据读取，最小行组超过授权上限。两项合成验证通过，实际真实数据注册 0 行。Docker 等待已有运行时验证。DeepSeek 真实 API 未检测到凭据，未调用付费 API。下一步由用户验收 P4，再决定独立的真实 API、容器及公开样本复验。P5 尚未开始。

[阶段日志](logs/p4/final/) · [NYC 数据接入设计](docs/NYC_TAXI.md)

## P4 核心验收与 P4.5 规划断点 · 2026-12-11

负责人确认 P4 核心功能通过，P4-01、P4-02、P4-03 的已验收核心范围标记 done。复核基线 HEAD 为 `273c290`，开工前工作区干净。现有证据为 230 项通过、双引擎各 36/36。容器运行、DeepSeek 真实 API、NYC 真实数据验证转入独立补充阶段 P4.5。

规划检查确认本机 Apple M1、macOS 15.0、8 GB RAM、工作盘约 49 GiB 可用及 Homebrew 已存在。PATH 未检测到 Docker、Colima 或 Podman。官方纽约 2025 年 1 月 Yellow Taxi 文件 HEAD 返回 59,158,238 B，ETag 与留存文件尾一致，文件尾验证整月 3,475,226 行。三项执行均待审批，本轮只核对代码、历史日志、公开文档及 HEAD 元数据。没有发起付费请求、获取业务数据行、安装工具、下载镜像、启动服务或提交 Git。

变更为 `docs/P4_5_INTEGRATION.md`、`docs/TASKS.md`、`docs/ROADMAP.md`、`CONTEXT.md` 及本记录。后续先取得分项授权，再复用现有验证入口并保存实际证据。P5 保持暂停。[完整审批稿](docs/P4_5_INTEGRATION.md)

## P4.5 执行断点 · 2026-12-11

负责人批准 P4.5-01 的 A、B1、B2，累计 12 次、5,664 输出 tokens、US$0.04，并批准单月 NYC 整月下载与本机流式扫描，保留原件与最多 100,000 条样本。配置已实现，容器实际运行未验证，因本机存储资源限制暂缓。容器运行不再是 P4.5 或 P5 强制验收条件。

基线 HEAD 273c290。DeepSeek 专用预算模块、验证入口、NYC Parquet 抽样与对账模块及专项测试已完成初版。专项 42 项通过。已确认 .env Git 忽略且未曾按该路径提交，文件权限调整为 600。最近一次安全加载仍显示 DeepSeek 变量缺失，真实请求 0 次。官方文件 HTTP 200，实际下载 59,158,238 B；已重复扫描验证 100,000 条样本。下一步完成双引擎对账，并在收到正确凭据后运行一次受控 DeepSeek 验证。

P4.5-01 实际验收断点。用户在本机修正环境变量后已成功加载，.env 权限 600，忽略且无跟踪历史。官方 Flash 真实 A 和 B1 通过。B2 首次返回 select_plan 但应用未接受，按闸门停止。累计 9 次、7,808 输入及 530 输出 tokens，估算 US$0.0020376。B2 工具契约和诊断已加强并复验离线测试。独立提交记录已有验证，但 B2 仍 blocked，现有余量三次低于计划所需四次。后续只申请 B2 补测。[实际输出](docs/DEEPSEEK.md)

P4.5-02 真实样本验收断点。P4.5-01 独立提交 e3740be。复核 NYC 官方下载、两次遍历一致的 100,000 行样本及 118.3 MiB 抽样峰值。独立 SQLite 与 DuckDB、ClickHouse 对全样本及 31 个自然日逐项一致，双引擎证据绑定同一快照。保留原件、样本及业务报告。全量 238 项通过，两个引擎各 36/36；B2 离线修订后另复验 42 项。临时 ClickHouse 已回收。P4.5-02 进入 review，P4.5-01 仍待 B2 新授权。P5 尚未启动。[NYC 样本验收](docs/NYC_TAXI.md) · [全量回归日志](logs/p45/pytest.log)

## P4.5 最终补测断点 · 2026-12-11

起点 HEAD `3c9f689`，工作区干净。负责人验收 A、B1 和 NYC，并独立授权 B2 最多 4 次、2,048 输出 tokens、US$0.015。核对 `.env` 权限 `600`、Git 忽略、没有该路径的跟踪历史，并从该文件加载了官方 Flash 配置。B2 的计划字段及失败诊断在 `llm/deepseek_verify.py`，独立预算在 `llm/deepseek_budget.py`。首次专项回归 32 项通过。NYC 保留文件摘要、manifest、报告和双引擎快照核对通过，本轮下载与抽样 0 次。此断点尚未发送 B2 请求或启动临时服务。下一步复验独立预算后，以全新审计文件执行一次 B2 入口。

B2 已完成。最终专项 34 项通过（DeepSeek 30 项、NYC 4 项），新增独立预算测试锁定第五次拒绝、费用预留及认证失败后停止。真实 B2 仅执行一次，四次请求均 HTTP 200。两场景的计划参数均合规，真实 DuckDB 查询和证据均成功，结果分别为 380 CNY 和 80 USD。本轮 1,903 输入、267 输出 tokens，估算 US$0.000778404，历次合计 13 次。同步 `DEEPSEEK`、`NYC_TAXI`、`P4_5_INTEGRATION`、`DECISIONS` 及 `TASKS`。P4.5-01 进入 review，P4.5-02 已验收为 done。此断点仍在全量回归，ClickHouse 仅作为临时回环服务启动，回归结束后查验回收。当前 HEAD 仍为 `3c9f689`，下一步保存全量结果、核对暂存范围并独立提交。[补测台账](logs/p45/b2-retest.jsonl)

最终回归断点。`uv sync --locked --offline --extra ui --extra api` 成功。`uv run --no-sync pytest` 245 项收集、245 通过、0 失败、0 跳过，耗时 92.56 秒。独立金标脚本真实验证 DuckDB、ClickHouse 各 36/36。`ruff check .`、`ruff format --check .` 和 `git diff --check` 通过。临时 ClickHouse 进程已退出并回收。待提交范围为上述文档、`PROGRESS.md`、两个 DeepSeek 运行模块及两个专项测试文件。下一步等待负责人对 P4.5-01 的最终验收，P5 保持暂停。Docker 运行未验证，未重做 NYC 下载与抽样。[全量日志](logs/p45/b2-final/pytest.log) · [双引擎金标](logs/p45/b2-final/gold.log)

## P4.5 最终验收与 P5 规划断点 · 2026-12-11

负责人批准 P4.5 最终验收。P4.5-01、P4.5-02 为 `done`，Docker 运行保持 `deferred`。复用 HEAD `2252b1b` 的 B2 证据和 `3c9f689` 的 NYC 交付，已有 245 项测试和双引擎各 36/36。P5 是正式项目最后两个任务，当前 17/19，P5-01 与 P5-02 待方案审核。求职成果移出项目交付，路线图登记后续独立阶段。

本轮仅整理规划文档：`PROGRESS.md`、`README.md`、`docs/TASKS.md`、`docs/ROADMAP.md`、`docs/PRD.md`、`docs/DECISIONS.md`、`docs/BENCHMARK.md`、`docs/P4_5_INTEGRATION.md`、`docs/DEEPSEEK.md`、`prompts/PROMPTS.md` 及新增 `docs/P5_EXECUTION_PLAN.md`。核对任务计数、预算计算、引用文件和 Git 差异。未修改代码，未重跑业务测试，正式实验与付费 API 调用 0 次，未启动临时服务。下一步等待负责人审批方案及独立费用授权。[执行方案](docs/P5_EXECUTION_PLAN.md)

## P5-01 预实验断点 · 2026-12-11

独立规划提交 `2358919`。复用了 P4.5 的 245 项与双引擎各 36/36 基线。新增 `scripts/p5_gold.py`、`benchmarks/p5/`、`llm/p5_budget.py`、`llm/p5_planner.py`、`p5_evaluation.py` 与专项测试。4 项离线专项通过，覆盖真实 DuckDB、权限拒绝、证据回放、使用量统计和台账续跑。未启动外部服务。

12 道真实开发题已运行，每组三题，四组各有至少一个正确业务结果。全体 11/12。Direct 组的趋势 SQL 被引擎策略拒绝，失败记录完整保留。预实验共 12 次请求，13,213 输入 tokens（4,992 缓存命中）、1,518 输出 tokens，按官方峰值估算 US$0.004317852。保留 470 次，满足主矩阵 420 次和 8 次产品试用，即使保留 42 次可选复跑也在上限内。正式冻结前只在原受控 SQL 边界内改进月初表达式提示，并补充逐题用量。下一步冻结保留集、运行正式矩阵，另复核 NYC 8 项本地对账。[预实验记录](logs/p5/pilot.json)

正式冻结断点。真实模型矩阵独立运行，冻结信息和每次发送前记录保存在 `logs/p5/budget.sqlite`，完成进度可查 `logs/p5/formal-console.log`。已在保留的 100,000 行 TLC 样本上通过 DuckDB 与 ClickHouse 各 8/8 项本地检查，独立对账复用 SQLite，临时库和回环进程退出。没有新增下载或向模型发送 NYC 数据。[NYC 逐项证据](logs/p5/nyc.json)

正式评估断点。60 题四组共 240 槽位均完成。Direct、Full、无语义层、无 RAG 分别匹配 38/60、42/60、43/60、47/60。Full 可回答题严格匹配 31/48（64.6%），低于方案的 80% 目标，已请求负责人决定是否按实测验收。所有组权限题 4/4。固定候选中 156 个构造证据异常均未放行，201 个真实声明复验零误拒；真实证据门禁仍放行 8 个与独立金标不符的合法查询候选。P5 累计实际请求 262 次，293,392 输入及 40,333 输出 tokens，官方峰值费用估算 US$0.079592880。无可选复跑或产品请求。[评估报告](docs/P5_EVALUATION.md)

P5-01 回归与交付断点。锁定同步及全量 pytest 249/249（91.78 秒），双引擎独立金标各 36/36，知识检索 24 题引用正确且 4/4 无答案预期，独立 Python 环境专项 41/41。NYC 快照绑定加强后双引擎复验仍各 8/8。Ruff、Git 差异、合成评估账目及图表 XML 检查通过。ClickHouse 已回收，未启动 FastAPI。Full 严格分数低于门槛，P5-01 的实际交付进入 review，P5-02 的入口开发和产品试用尚未开始。现有 HEAD 基线为 `2358919`。下一步等待负责人决定按实测验收或在新保留集验证改进。[全量回归](logs/p5/regression/pytest.log) · [逐题结果](benchmarks/p5/trial-evidence.json) · [NYC 最终复验](logs/p5/nyc-final.json)

## P5-01-R1 诊断与优化规划断点 · 2026-12-11

负责人认可实验记录的真实性与可复现性，因 Full 可回答题严格 31/48（64.6%）未批准 P5-01 最终验收。将 `b00477d` 对应结果定名 Evaluation V1，原数据、金标、240 个实验组合、脱敏证据、消融、NYC 双引擎各 8/8 和 249 项回归全部保留。P5-02 和 P6 继续暂停，Docker deferred。

本轮只修改 `docs/P5_OPTIMIZATION_PLAN.md`、`docs/TASKS.md` 和本进度。比对 240 组仓库证据与本地记录，检查 262 次请求用量，逐题分析 17 道可回答失败及 1 道应澄清失败。本地重放 60 道 RAG 命中和结构化计划推导，未重执业务 SQL 或额外真实 API。明确 8 个证据已通过的错误候选中有 6 个数值正确但目标窗不符，2 个误把基期作为目标。完成 V2 独立构建、矩阵、预算和验收设计。未变更代码或台账，未重跑测试，无临时服务。HEAD 仍为 `b00477d`。下一步等待方案审核和单独预算授权。[R1 逐题诊断及预算申请](docs/P5_OPTIMIZATION_PLAN.md)

## P5-01-R1 优化断点 · 2026-12-11

规划独立提交 `83c2d39`。V1 报告、结果、题集及旧版核心均与 `b00477d` 一致。新增 `llm/r1_intent.py`、`llm/r1_planner.py`、`llm/r1_budget.py`、`r1_evaluation.py` 和专项测试，分离目标期/基期/实际日期谓词，加入授权语义能力卡、确定性事实校验、按需单段检索和定向修复原因。既有 SQL AST、权限、证据验证及合成数据出站限制复用。官方费率复核一致，R1 跨阶段门禁保留 642 次累计、原实际 Token 与 US$1.50，独立预留产品 8 次。首次专项暴露两个比较表达式解析问题，已修复。此断点尚无 R1 真实请求，无临时服务。下一步先验证专项，再在原开发集与 V1 诊断集试跑。

优化冻结前断点。原 12 道开发题真实通过 11/12，使用 10 次请求（两道权限题在本地拒绝）。首次实现的完成状态别名误把收费改成计数，已改为须有计数单位或数量意图，并补专项测试。修正后 12/12 专项通过，预登记 V1 已见诊断题真实 12/12，12 次请求。保留原开发失败和诊断日志。累计 284 次、321,218 输入和 42,371 输出 tokens，峰值费率估算 US$0.086547816。诊断请求返回标识均为 deepseek-flash。无临时服务，尚未构建 V2，下一步独立提交代码冻结点，再建立 V2 试卷与 SQLite 金标。

V2 冻结断点。优化代码先以 `e7f943b` 冻结，再构建 60 道新题、两份新合成快照、SQLite 金标及 16 道 RAG 配对题。生成器在独立目录复现逐文件相同字节。已加载两个快照验证授权表结构，未以 V2 试题运行模型或改动优化代码。正式上限为 332 次，另隔离产品 8 次，预检通过。下一步用 `e7f943b` 固定优化代码，按四臂预登记分块顺序执行 V2。

复验断点。V2 输入冻结提交 `c5cc245`，正式评估记录追加到同一 P5 台账的 R1 分区。独立环境锁定同步通过，pytest **261/261**（98.48 秒），DuckDB 和 ClickHouse 独立金标各 **36/36**，NYC 留存样本本地各 **8/8**，知识检索 24 题引用正确、4/4 无匹配预期。Ruff 与格式检查通过。回环 ClickHouse 已回收，FastAPI 未启动。正式评估仍在运行，下一步读取完整矩阵后再生成独立 V2 报告，保持冻结输入与输出目录分离。[回归日志](logs/p5/r1-regression/pytest.log) · [NYC 复验](logs/p5/r1-nyc.json)

R1 最终交付断点。V2 四臂共 196 个题组组合全部完成。优化版可回答题 45/48，原版 32/48、Direct 31/48，同题差 +27.08 个百分点。安全题各主臂 4/4，RAG 配对两臂 16/16。1 个证据有效候选的空月计数不符，另 2 题参考日被误作目标而触发覆盖拒绝，保留全部失败且未再调参。验证 221 个真实声明、172 个本地构造异常，分别零误拒、零误放。R1 新增 222 次请求、262,414 输入和 28,782 输出 tokens，估算 US$0.071491080。P5 累计 484 次、555,806 输入、69,115 输出，估算 US$0.151083960。产品请求 0 次，额度保留 8 次。当前 P5-01 和 R1 为 review，P5-02 和 P6 继续暂停，Docker deferred。V1 和 V2 冻结产物均核对完毕，报告与逐题证据独立保存。下一步等待负责人验收。[V2 报告](docs/P5_EVALUATION_V2.md)

中断恢复从 `c5cc245` 开始，暂存区为空。发现 7 个待交付文件，均属于报告与结果整理，没有冻结后业务代码修改。逐题核对 196 个槽位、独立评分、候选证据与 484 条请求明细，复用冻结版本的 261 项测试、双引擎与 NYC 日志。收尾新增错误类型和 RAG 配对图，补齐结果口径与剩余失败的证据说明，新增真实请求 0 次。已核对 Ruff、格式、Git 差异及回环端口，无临时服务。下一步仅完成 P5-01-R1 本地提交并等待验收，项目保持 17/19。[最终复验](docs/P5_EVALUATION_V2.md)

## P5-01 正式验收 · 2026-12-11

负责人正式验收 P5-01 和 R1，已将任务状态更新为 done，正式项目达到 18/19。核对 `b00477d`、`e7f943b`、`c5cc245`、`c86a5ed` 与 196 个 V2 记录。优化组 45/48、全题 57/60。验收复用 261 项回归、双引擎各 36/36 及 NYC 各 8/8。台账累计 484 次。本次验收不重跑实验。P5-02 获明确开发授权，Docker 继续 deferred。

## P5-02 产品集成断点 · 2026-12-11

- 基线 `066f592`。实际缺口是产品入口未注册 NYC，Streamlit 和 API 只能选择离线模式，CLI 的产品分析命令缺少引擎和报告输出选项。复用 `ApplicationService`、R1 计划器、P5 台账、P4.5 NYC 查询以及既有调度。修改 `service.py`、`product.py`、`product_budget.py`、三个交互入口、`jobs.py`、环境示例和 `test_product.py`。隔离环境 `data/p5-product-env` 锁定安装成功，专项 5/5。早期专项失败为测试夹具断言误判，补齐真实查询证据数量检查后通过。
- 实际浏览器：零售 380.00 CNY（趋势、拆解、贡献、报告），出行离线 150.00 USD，NYC 本地 100,000 条，出行 DeepSeek 单月 80.00 USD，已查看实际快照、SQL 指纹和 Query ID。CLI 和真实 HTTP 分别得到 380.00 CNY 的真实模型结果。HTTP 验证了 NYC 样本、模型模式拒绝、结构化错误，以及三个成功运行逐查询与结构化日志的关联。基线 HEAD 未变。临时 FastAPI/Streamlit 与 ClickHouse 回归运行中。下一步核对自动报告、完成全量回归和技术文档后回收服务。

- 最终断点。全量 266/266（100.68 秒），双引擎独立金标各 36/36、NYC 各 8/8、检索 24/24 及 4/4 无匹配通过。定时和手动任务持久化成功，重复周期复用 Run ID，40% 阈值告警带证据，终态失败留档后验证下一周期恢复。历史 V1/V2 从已留存逐题资料离线复算通过。P5-02 使用 3 次真实请求，3,770 输入 / 267 输出 tokens，估算 US$0.000736392。累计 487 次，估算 US$0.151820352。临时 Streamlit、FastAPI、ClickHouse 及四个端口已回收，Docker deferred。交付代码基于 `066f592`，冻结实验不变。P5-02 标记 review，下一步仅等负责人最终产品验收。[最终交付](docs/P5_DELIVERY.md)


## P5-02 产品扩展规划断点 · 2026-12-11

按负责人要求暂缓最终产品验收。起点 HEAD `2a2da16`，工作区干净，P5-01 验收提交 `066f592`。从留存日志核对 266/266 项、双引擎各 36/36 与 NYC 各 8/8；V2 结果仍为 45/48，原版 32/48。只读查询 P5 SQLite 台账为 487 次、559,576 输入和 69,382 输出 tokens，峰值估算 US$0.151820352。

本轮经既有隔离环境执行 `uv run --no-sync pytest -q tests/test_semantic.py tests/test_business_analysis.py tests/test_evidence.py tests/test_product.py tests/test_streamlit.py`，29 通过、0 失败、0 跳过（40.55 秒）。未重跑全量、双引擎及 NYC。文件变化限 `CONTEXT.md`、`PROGRESS.md`、PRD、架构、任务、路线图、ADR 和新增产品扩展方案。无新代码、依赖、临时服务或真实 API 调用。V1/V2 评估与原交付文档保持原样。Docker deferred，正式进度 18/19。下一步由负责人审核 R1～R5、XLSX/资源取舍与独立出站预算。获批前不启动补充实现或 P6。[产品扩展规划](docs/P5_PRODUCT_EXPANSION_PLAN.md)

## P5-02 R1～R5 实施启动

负责人批准五项补充开发，不改变正式验收进度。已复核 `2a2da16` 和原未提交规划。首项为 R1 数据导入、语义注册、Data Studio 与 Metric Studio，之后按 R2 → R3 → R4 → R5。专项真实模型分区上限 76 次、622,592 输入预留、38,912 输出和 US$0.24，旧产品及其他分区隔离。在通过脱敏及线级预算专项前不调用真实模型。原始基线 487 次，当前新增 0 次。无临时服务。

### P5-02-R1 断点

实测 Apple M1 8 GB，磁盘可用约 48 GiB。规划本地提交 `fa60d13`。复用隔离环境，锁定 openpyxl 3.1.5、defusedxml 0.7.1、et-xmlfile 2.0.0。新增 `studio/` 的导入、目录、版本与指标契约，接入工作台、CLI 和 REST 注册。首次离线专项含既有 UI/API 共 11 通过，1 项 ClickHouse API 绑定因未启动实例跳过。业务快照与模型出站分开。新增真实 API 0 次，专项仍剩 76 次。下一项 R2 实现结构化通用算子及独立金标。[数据与指标配置](docs/STUDIO_DATA.md)

R1 第二组指标与导入回归 15/15，通过版本恢复和撤权复验。Ruff、格式及差异检查通过。下一断点执行 R2，沿用 `StudioStore` 与 `verified_query`。

### P5-02-R2 断点

R1 本地提交 `5c3e219`。实现结构化诊断、KPI、三类时间分桶、单／双维、排名与帕累托、同比环比、加性贡献、事件或里程碑的顺序漏斗、回访留存和阈值异常。使用真实 DuckDB 及 SQLite/手算对账 10/10，覆盖并列顺序、转化去重、早于入组的事件、留存右截尾和缺样本。接入 ApplicationService、工作台、CLI 与 REST。新增真实 API 0 次，专项 76 次未用。下一步 R3 保存声明式看板及重新查询组件。[算子与复现](docs/STUDIO_OPERATORS.md)

R2 工作台与 API 回归 18 通过，1 项 ClickHouse 绑定因本轮未起服务跳过。Ruff、格式通过。

### P5-02-R3 断点

R2 本地提交 `f79bd5d`。完成声明式看板契约、版本恢复、联动筛选重新执行、组件证据、JSON 导出、Plotly 展示和受校验的 AI 草稿入口。看板专项及既有 API/工作台 10 通过、1 项 ClickHouse 绑定未运行。真实看板生成预留给 R4/R5 验收，目前新增真实调用 0 次。下一步接入真实外发门禁和多步骤 Agent。[看板与接口](docs/STUDIO_DASHBOARD.md)

### P5-02-R4 断点

R3 本地提交 `9de876e`。新增按快照和口径签名授权、只发送已许可合成上下文、专项台账、真实模型驱动的单 Agent 图及带事实引用的策略。专项回归 6/6，随后仓库执行了真实电商调试，模型先请求 `compare(payers)`，看到 3→1 后追加 `dimension_compare`（依据 `task_1`）。Web 2→0、伙伴持平，使用 3 次模型和 6 次真实查询。另成功执行指标推荐、生成并运行 5 组件看板。专项总计 5 次，4,916 输入、759 输出、峰值估算 US$0.002009280，剩 71 次。具体落盘在 Git 忽略的 `data/studio-acceptance-v1`。本轮未调用 NYC、其他项目或用户原始数据。综合验收下一步先冻结新用例与样本，后运行独立真实问题、浏览器和全量回归。[多步策略与外发](docs/STUDIO_ANALYST.md)

### P5-02-R5 中断恢复断点 · 2026-12-11

恢复时 HEAD `692d171`，暂存区为空。未提交变更为 `scripts/studio_acceptance.py`、`studio/analyst_service.py`、`studio/egress.py` 及 `tests/test_studio_workflow.py` 的协议修补及验收辅助。正式 R1～R4 提交分别为 `5c3e219`、`f79bd5d`、`9de876e`、`692d171`。已确认 R4 自主追加与策略报告有持久证据，复用该案例。三份合成数据 SHA-256 与冻结清单相符。

真实扩展台账只读核对已有 18 次、19,567 输入、2,601 输出、峰值估算 US$0.006018372，均有 reported usage。专项剩 58 次、输入余 603,025、输出余 36,311、费用余 US$0.233981628。其中独立验收分区已用 11/12，其他旧产品分区未挪用。累计 P5 正式台账 505 次。首轮两道题在第二次响应均出现 2 个并列工具调用，应用拒绝批次。已落盘的同题修补复验不重跑：电商完成渠道追加，后续耗尽该次上限；服务完成分类追加，策略文本因未核实证据条件被拦。一次独立辅助策略生成因模型数字门禁拒绝，已有用量仍计入。无原始多调用内容或供应商会话可重建，仅有响应标签、用量、首条真实 SQL 和持久化应用结果。保持原始和复验文件不变。

回环 8501 与 8765 为本轮旧服务，ClickHouse 已回收。已有回归 287/287、双引擎各 36/36、NYC 各 8/8，变更后仍需最后复验。下一步使用固定的单响应工具契约和 MockTransport 完成协议专项，再在既有结果上补齐必要的策略交付。不会重新运行 R4 或第一轮/修补轮的既有付费步骤。

R5 协议最终修补断点。DeepSeek 官方文档确认 Chat Completions 忽略 `parallel_tool_calls`。扩展适配器只声明并指定一个函数。后续决策将“分析／收尾”封闭在 `choose_next` 一个参数契约中；回复仍验证恰好一项、ID、工具名和 JSON。历史适配器保持原样。离线 MockTransport 及图工作流复验 68/68，覆盖两个合法、混合越权、非法参数、重复 ID、超量、缺证据、查询失败、授权变化、超时和防重复记账。R4 持久成果不重跑。接下来只对两个已知复验结果提供有界的辅助策略输出，不再重跑首个或追加的模型任务，首轮及之前修补记录保持原样。出站仍使用原合成许可。持久账本仍为 18/76，剩 58。

R5 产品运行断点。实际启动回环 FastAPI，电商转化 25%、服务完成率 40%，均返回真实 Query ID。Streamlit 实际 HTTP 上传及 WebSocket 会话完成 CSV 预览、发布 `custom_browsercheck` 和自定义指标，并恢复服务场景看板、重算 5 个组件。临时桌面浏览器工具连接超时，未取得画面截图。调度 Run ID `e25ff2dd0c054ec1b3f605b761345f14` 生成 Markdown，再次运行确认同 ID。独立进程实测导入最大 RSS 199,917,568 B，分析 168,116,224 B，测量工作区占用 2,184 KiB。

R5 辅助输出断点。协议修复已独立提交 `a882514`。电商已成功保存受约束行动草稿，其后运行器打印处误将手动辅助任务当作自主任务读取依据字段。已修正打印逻辑。电商真实请求不重跑。台账此时专项 19 次、20,300 输入、2,702 输出、峰值估算 US$0.006359472，余 57 次。下一步仅执行尚未生成的服务申请辅助草稿，保持两次独立案例的部分完成状态与原记录。

R5 两个复验均保留。电商第二轮完成渠道比较，四次真实请求后停在单题预算；服务追加分类拆解，第三次请求后因证据校验未发布策略。未复跑 R4 的完整自主电商案例。恢复补充两份辅助草稿，分别从已独立对账的合成总体与分组事实出发，每场景一次策略请求，均产出有证据且需人工审核的建议。辅助结果独立保存。原独立验收全自主 0/2。独立验收分区仅余 1 次，不能支持重新运行两道多轮题。

R5 产品与全量回归断点。回环 Streamlit 验证六页会话、CSV HTTP 204 上传、来源和指标发布，实跑恢复 5 组件。回环 FastAPI 200 返回 25% 和 40%，CLI 及自动报告验证通过，重复周期复用 Run ID。未获得浏览器视觉截图。`uv sync --locked --offline --extra ui --extra api --extra xlsx`、全量 pytest 302/302（176.93 秒）、DuckDB 与 ClickHouse 各 36/36、NYC 各 8/8、知识引用 24/24 和无匹配 4/4、Ruff 与 Git 差异检查通过。ClickHouse、Streamlit、FastAPI 与相关端口已回收。协议基线 `a882514`，本条随独立 R5 交付提交。最新台账 20/76 次、21,032 输入、2,805 输出、估算 US$0.006589776，余 56 次、601,560 输入、36,107 输出及 US$0.233410224；累计 P5 507 次。正式 18/19，P5-02 保持 `review`。下一步由负责人使用工作台复核交付与自主路径的剩余限制。Docker 暂缓，P6 未启动。[验收报告](docs/P5_PRODUCT_EXPANSION_ACCEPTANCE.md) · [脱敏证据](benchmarks/p5_studio/acceptance-summary.json)

## P5-02-R5-R1 自主分析收尾断点

基线 `e5714db`，开工时工作区干净。原文件、三个夹具摘要、首轮／复验／辅助结果继续隔离。台账确认扩展已用 20 次、21,032 输入、2,805 输出，累计 P5 507 次。原电商同题复验已有单工具比较、渠道追加和两项拆解，四次上网后第五次被单题上限拦截，报告没有保留预算。服务复验已有趋势及单期分类，没有基期；第三次响应后因 `unverified_evidence` 被拒，当时只落盘通用错误码，无法区分未知引用与报告中数字。未执行的后续任务未留原始供应商参数。本轮先落实声明式必要任务、按阶段预留和结构化拒绝原因，再做离线复验。新分区 `closeout_dev/recheck/holdout/retry` 分别 6/20/12/2，合计最多 40；历史 20 次计入原 76，总体至少留 16 次。当前本轮真实请求 0 次。

R5-R1 离线闸门通过。按必要任务集合检查已授权指标、维度、目标期、比较证据、后续来源及缺失任务。模型调用分为规划／分析、收尾及至多一次结构修复，预留两次，已用完的分析步不能侵占收尾。应用发出 JSON 草稿前核对当前任务引用与监控指标，失败可查看字段级诊断。专项与协议、既有 Agent 及模型回归 81/81，R4 离线重放 3 个模型决策和 6 个真实 SQL，聚合与原记录一致。新题金标由独立计数与有理数公式核对，题目／金标／提示代码哈希登记在 `benchmarks/p5_studio/closeout-sha256.txt`，正式请求前提交。浏览器已恢复并重算原服务看板。双引擎金标及 NYC 均通过，全量仍在执行。下一步按原题两项后新题两项的顺序执行，复用同源签名与私人策略，总额不变。

R5-R1 真实用例断点 · cart-recheck failed model_contract 2 0 da4a491936a73687e29756538459707d。详见持久化运行与预算台账。

R5-R1 真实用例断点 · service-recheck failed model_contract 2 0 bf804fecdb19973b998e9e60939c346b。详见持久化运行与预算台账。

R5-R1 真实用例断点 · cart-traffic failed model_contract 2 0 da9b22596d9d0f9bcd599cfc5d118788。详见持久化运行与预算台账。

R5-R1 真实用例断点 · service-quality failed model_contract 2 0 a6fb1ff2b788452a7c2bba921ebe965d。详见持久化运行与预算台账。

R5-R1 完成一次真实复验后停止。原题 0/2、新题 0/2。四题各 2 次单工具 HTTP 200，均因必要任务嵌套对象出现未许可的 reason/title 而未执行 SQL。收尾实现与 13 项新增专项通过，最终全量 315/315、双引擎各 36/36、NYC 各 8/8。真实浏览器确认上传预览及看板恢复重算。专项用量 8 次、9,854 输入、1,697 输出、US$0.002998104；扩展累计 28 次，余 48 次，P5 累计 515 次。代码及题集冻结于 `33673cb`，本报告所在提交保存脱敏逐运行记录。P5-02 保持 review，18/19。下一步等待项目负责人决定是否接受剩余边界。Docker 与 P6 暂缓。[专项报告](docs/P5_PRODUCT_EXPANSION_CLOSEOUT.md)

## P5-02 最终产品闭环修复

开工基线 `ccd9c78`，工作区干净。持久台账核对扩展 28/76 次、30,886 输入、4,502 输出，P5 515 次、峰值费率估算 US$0.161408232。历史保存了八条字段诊断、HTTP 和单工具响应标签；未保存原始模型参数内容。离线将逐运行证据中的实际字段路径复现进严格测试夹具，标记为已知形状回放。预算新分区 `product_final_dev=8`、`product_final_live=24`，仍保留最后 16 次。先离线、提交，再从浏览器真实验证。

闭环修复离线闸门通过。按旧逐轮记录的八组字段路径回放四道用例。reason/title 被声明为限长展示元数据，移除后再严格验证业务子对象；受保护的宿主字段仍直接拒绝，其他格式错误只将安全路径、字段、类型和枚举返给模型。专项和协议回归 42/42，真实 SQL 测试含六条有证查询。新服务问题与数值判断标准在 `benchmarks/p5_studio/product-final-cases.json` 登记，独立核对 50%→40%，标准类 100%→100/3%，增强类 0%→50%。企业模型出站仍按两套合成快照范围，专项消耗 0 次。下一步提交修复，再从实际浏览器按两个来源验证。全量回归正在运行。

闭环首次浏览器断点（`06c40d2`）。服务和电商各消耗一次 HTTP 200，两个方案的嵌套必要任务均合法，分别使用 fulfillment_rate 和 payers。重复的顶层首步指标却未填写，旧首步权限校验随即失败，SQL 0 条。实际脱敏回执已保存，预算累计 30/76。将计划契约去除重复首步，采用模型明确排序的首个必做总体任务，在同一产品验证批次分别允许一次工程纠正后的重试。先跑离线专项，不更改原题或指标。

有序首项契约已通过专项和协议回归 42/42。直接回放两条真实浏览器运行持久化的合法任务列表，均可解析首项指标（fulfillment_rate、payers）。首项必须为无维度、无条件的总体任务，继续验证指标、权限及证据；后续工具仍须根据真实结果自行决定。此前两条失败记录保留，不因重试覆盖。

闭环实际产品断点（最终有序计划提交 `4b6275e`）。两道真实工作台重试均进入 SQL。电商 4 次模型、6 条查询，购买用户 3→1，Web 2→0，伙伴 1→1；报告生成和一次修复均触发数字正文门禁，保留部分结果。服务 3 次模型、2 条查询，完成率 50%→40%；后续工具先提交无法校验的引用，后改用指标名而非 task ID，分组未执行、部分结果可下载。两张 AI 看板独立生成，均保存 5 组件 v1，可按类别或渠道重算和恢复。浏览器还实际上传预览 7 行 Parquet，并在不外发的本地来源发布指标 v1。专项 11 次，共 12,022 输入、2,566 输出，峰值估算 US$0.005180520。扩展累计 39/76；不再发起模型调用。初版全量 326/326；最终提交全量正在执行，双引擎及 NYC 已通过。

最终闭环交付断点。最新代码 `4b6275e` 全量 326/326，0 失败、0 跳过，240.48 秒。DuckDB 与 ClickHouse 各 36/36、NYC 各 8/8、知识引用 24/24。Ruff、格式、Git 差异与敏感信息扫描通过。浏览器新保存两张 v1 五组件看板，完成筛选重算，验收截图来自实际窗口；未得到完整策略。Streamlit 和 ClickHouse 已关闭。最后提交保存专项报告和脱敏记录，历史记录保留。P5-02 继续 review（18/19），本轮不再做付费验证。Docker deferred，P6 未启动。[最终闭环验收](docs/P5_PRODUCT_FINAL_ACCEPTANCE.md)

## P5-02 策略事实引用与渲染收尾

基线 `a2dc4a1`，工作区干净。持久台账扩展 39/76（42,908 输入、7,068 输出、US$0.014768400），P5 累计 526 次、估算 US$0.166588752。历史电商已完成两项事实但报告自由文本含数字，服务第二轮将指标 ID 当作 task ID。保留历史仅有的结构诊断。新专项通过宿主分区至多 24 次、扩展总计不超过 63 次，保留至少 13 次。离线验证前真实请求 0 次。

策略引用离线闸门：专项及协议 51/51。历史电商数字拒绝、服务指标引用错误按实际脱敏形状回放；事实注册携带窗口、单位、指标版本、维度及真实证据，派生相对变化按绝对基期计算并记录零基期或缺值。当前可披露事实才进入工具引用集合，单一事实由宿主绑定，跨运行／快照或未授权引用拒绝。验证 Markdown 确定性显示已核实数字；原 R4 离线重放 6 条 SQL 和输出一致。专项硬上限检查确认第 64 笔扩展请求拒绝，保留 13 次。真实请求仍为零。下一步提交后在实际浏览器用已获准两个旧问题复验。

策略证据真实复验已完成一次并停止。浏览器两个同题场景各 2 次 HTTP 200、2 条 SQL。服务总体完成率 50%→40%，电商购买用户 3→1。服务／电商第二轮分别返回 3／2 个工具，单工具门禁拒绝整批。两个报告均为 partial，完整 0/2。已在从同轮持久台账保留查询证据、事实和模型请求摘要。最新全量 335/335，双引擎各 36/36、NYC 各 8/8。专项消耗 4 次，4,000 入／998 出，US$0.001833120；扩展 43/76、余 33，P5 530 次。实现 `19dac5d`，报告所在提交保存验收证据。P5-02 review、18/19。Docker deferred，P6 未启动。[专项验收](docs/P5_STRATEGY_EVIDENCE_ACCEPTANCE.md)

## Final Closeout · F4 产品环境与一键启动 · done

2026-12-12，基线 `791a253`，开工工作区干净。已确认四个既有独立验收环境仍存在，完整 UI 在 data/p5-product-env；根目录原缺 29 个可选包。项目缓存 .uv-cache 930 MiB 与用户缓存均保留，未查询到确切的历史 UI 卸载命令；只读预演确认不带 extras 同步会移除可选依赖。普通 Shell 的 streamlit 指向 Anaconda，其 shebang 也指向 Anaconda，项目缺入口导致 PATH 继续查找。镜像临时切换会触发不同来源解析，本轮原锁离线同步一致。

使用 UV_PROJECT_ENVIRONMENT=.venv、UV_CACHE_DIR=.uv-cache 完成 locked/offline/ui/api/xlsx 同步，新增下载 0 字节。保留旧环境，锁文件不变；产品 .venv 约 519 MiB。新增 start.sh 固定项目解释器并预检导入，从项目外目录、Anaconda 优先的 PATH 启动成功，宿主健康 ok，实际浏览器六页打开成功。UI、产品及 smoke 专项 10/10，11.76 秒；Ruff、格式与 Git 差异通过。AGENTS 和使用指南记录产品长期保留及测试隔离要求。负责人已验收 F4（cb57975），P5-02 review、18/19。[F4 详情](docs/F4_ENVIRONMENT.md)

## Final Closeout · F1 工具调用协议 · done

2026-12-12，从 cb57975 核对 R5 首轮及 791a253 记录。历史只有计数，无逐项原文。新增分析批次预检、串行队列、关联回传和中断保护。首轮离线既有专项 91/91，新测试 21/21。复用原合成快照，隔离复制元数据库，R4 重新执行 6 条 SQL，结果和已存策略一致。服务三项重建 8 条 SQL 完成，电商两项重建 10 条 SQL 时缺转化率比较，追加比较后 12 条完成。均为离线脚本，未改变原验收结果。下一步核对协议边界并执行全量回归。

F1 最终断点，隔离环境 data/p5-product-env 运行 python -I -m pytest -q --tb=short，359 项中 348 通过、11 项未配置 ClickHouse 跳过（225.65 秒）。用既有实例和绑定补跑该 11 项，11 通过（4.45 秒），临时服务已回收。合计 359/359，含 F1 新增 24 项。Ruff、格式、Git 差异和暂存扫描通过。产品 .venv 可导入全部 extras，./start.sh 实测 127.0.0.1:8501 健康 ok 后停止。未同步依赖。真实请求新增 0，扩展 43/76，余 33；P5 累计 530。未重跑付费验收、性能实验或双引擎大批评估。保留历史报告。详见 [F1 协议和离线记录](docs/F1_TOOL_BATCHES.md)。P5-02 review，18/19，Docker deferred，等待 F1 审核。

## Final Closeout · F3 数据正确性 · done

2026-12-12，HEAD 1bf4066，开工工作区干净，负责人已验收 F1。原三个 V2 问题均定位到现存路径。参考日注记误入目标月份、每个完整月一行未识别、已覆盖缺月计数补 NULL。本地原冻结数据及独立金标复核后得到零售 9/9/9、出行 8/8/8、2024-05 至 07 出行 0/8/8。独立记录 benchmarks/f3-regressions.json，历史实验保持。新增自定义可选覆盖声明、空值状态与口径展示。早期检查发现日周补齐兼容问题，已收窄修复，针对性 63/63。全量回归进行中，下一步补核 ClickHouse 集成、产品环境和敏感信息。没有启动模型或付费调用，临时服务尚未启动。

F3 验证断点，新增专项 18 项；历史三题真实离线结果已保存。首轮全量 365 通过、1 个新增看板夹具缺 metric_version 失败、11 跳过；修正配置后专项及产品 27/27。报告覆盖提示、事实及 F1 批次 33/33，协议工作流 18/18；双引擎各 36/36、ClickHouse 依赖集成 11/11。start.sh 的项目 Python 3.12.14 启动及健康 ok，服务已回收。HEAD 仍 1bf4066，当前复用原本地 ClickHouse 执行最终全量，完成后停止服务。无付费请求，下一步保存全量最终结果和独立提交。

F3 最终断点，修正后的当前代码全量 377/377（203.80 秒，0 失败、0 跳过），含原 359 基线及新增 18 项。双引擎各 36/36，真实 ClickHouse 集成已纳入最终全量。Ruff、167 文件格式、Git 差异及 15 文件暂存敏感扫描通过。服务已回收，产品 .venv 和缓存保留，无依赖下载。预算仍为 P5 530 次、扩展 43/76、余 33，本轮真实调用 0。实现与报告将独立提交。F3 review，F1/F4 done，P5-02 review、18/19。下一步仅等待负责人验收，不启动 F2。详见 [F3 验收](docs/F3_DATA_CORRECTNESS.md)。

## Final Closeout · F2 真实自主策略验收 · done

2026-12-13，负责人验收 F3 adee321。开工干净。P5 530 请求、扩展 43/76、策略 4/24，台账无未决记录。两套冻结授权、快照签名、20 次容量校验通过。离线 SDK 实测电商 2990/3597/4514/5099 B，服务 3005/3974 B 后趋势日期未授权，8 条 SQL 后拒绝报告。服务三项可披露追加的对照轨迹 3005/3970/5734 B。仅收窄授权不含任何日期键时的策略工具声明，不改变实际权限。下一步专项回归再按场景各至多 10 次验收。

F2 专项 84/84。电商首次 837c37f3d59948a09aef632ff21626c1，5 请求、18 SQL、4 事实，partial/query_budget。第 2 轮两项已执行，但第 3 轮起 missing 仍指向已完成的分组任务，实际缺少条件判定的总体比较。保留首次输出，暂停该场景调用，先基于原始状态修正反馈并测试。剩余专项最多 15 次。

电商失败轨迹本地重放定位到跨指标 decline 前置条件。修正后只反馈缺少的同口径整体比较，纳入必引证据。离线电商 12 SQL、4 事实、完整报告 5191 B。F2 新测试 3/3。扩展 48/76，策略剩余 15 次，电商复验最多 8 次，服务最多 7 次。并行回归发现一次脚本报告用例失败，待定位和单独复核，不放宽超时。

专项失败夹具在第 4 次查询时 query_timeout，未调预算，同一测试单独重跑 1/1。服务首次 3daf23f9b2b344ac927c1c17ad223249，3 请求、6 SQL、2 事实。报告请求 4395 B，finish_reason=length，512 输出 tokens，submit_strategy.arguments 不是完整 JSON，partial。原适配器没有将截断送入已有的一次修复。修正该分支，拒绝拼接残片。剩余 12 次分为两场景各最多 6 次，不使用预留 13 次。

F2 复验停止付费调用。截断用例修复前失败、修复后专项 27/27。Mock HTTP 复现 length，丢弃片段后使用一次修复，电商 5580 B、服务 4771 B，均完成。真实电商 0c60fe7555064cc7b533a6008a697b9a 3 请求 6 SQL complete，核对总体、渠道购买用户，未执行总体转化率。服务 3ce1d9d1c6474504aebd8b4a7be7793f 4 请求 6 SQL complete，第 3 轮 issue.text 数字门禁拦截，第 4 轮一次修复通过。F2 共 15 请求、扩展 58/76、余 18；独立核算完成，原始结果和脱敏轨迹已保存。首次全量 379 通过不覆盖最后修正，最终代码正在独立全量回归。下一步执行工作台回看和导出核验。

F2 最终断点。固定版本全量 381/381，295.35 秒。实际浏览器回看两场景 complete 和 partial，浏览器下载未确认，AppTest 验证 4 份 JSON 和 2 份 Markdown 导出。两场景真实完整自主报告 2/2，严格业务覆盖 1/2，电商未计算总体转化率。15 次实际请求、19,002 输入、3,506 输出，估算 US$0.008139096；P5 545 次，扩展余 18 次。代码涉及 studio/egress、completion、workflow，测试 test_f2_egress，四次结果和截图见 benchmarks/p5_studio/f2 及 [F2 报告](docs/F2_STRATEGY_ACCEPTANCE.md)。临时服务停止，环境未同步。F3、F1、F4 done，F2 与 P5-02 review，正式 18/19，等待人工审核。

## V1.0 · F2 覆盖收尾 · done
2026-12-16，基线 6b3222a，工作区干净。增加注册指标名称的显式匹配及宿主 required_metrics 清单，计划遗漏时拒绝执行并反馈合法指标 ID。模型调用下限允许 5，仍保留最后 2 次报告预算。专项 15/15。沿用原问题、快照和同范围许可（仅延长本地有效日），真实同题复验 96c4832f43064879a16f48564e13efad，2 请求、0 SQL，连续计划遗漏必需项，失败关闭。未生成完整报告，不继续重复调用。记录 benchmarks/v1/f2-run.json、f2-trace.json。下一步 F5 本地 NYC 自定义来源验收。

## V1.0 · F5 真实公开样本 · done
2026-12-16，F2 提交 e570731。项目目录内及同级数据分析目录未发现淘宝/X5 文件，采用留存 NYC 100000 行样本。自定义上传服务新来源 custom_nyc_v1，4 指标、KPI、日趋势、日拆解、排名、持久化看板及周窗口重算完成。SQLite 独立总计 100000 条、179802216 车费分、267443625 记录收费分，平均 2674.43625 分。结果保留 logs/v1。真实浏览器使用 ./start.sh 上传同一 CSV、预览、确认字段、发布 custom_nyc_browser；指标页面快速提交仅实际保存 2 项，另外 2 项经同一发布服务补齐，不能声称 4 项全部经 UI 发布。浏览器保存 nyc_browser v1，后端重读并按两个窗口重算。截图 logs/v1/metrics.jpg。真实数据无模型调用。导出报告已本地生成，客户端完整下载链仍未验证。下一步 F6 全量及最终文档，保留该体验限制。

## V1.0 · F6 最终交付 · done
2026-12-16，F2 e570731、F5 19d5b98。最终全量383/383，261.43秒，0失败0跳过。独立DuckDB/ClickHouse各36/36，NYC各8/8，真实本地服务复用后回收。CLI实际分析完成、FastAPI TestClient三接口200、自动报告completed。Ruff和172文件格式、Git差异通过。没有同步环境或下载依赖。README、技术报告、使用指南、任务清单、V1_ACCEPTANCE.md同步，小型回归摘要与实际截图已保存。

本轮真实请求2次，输入2090、输出278，估算US$0.000697176。累计P5 547次、US$0.177258144，扩展60/76余16，原保留13次未用。完整自主报告历史2/2保留，本轮电商覆盖复验failed、0SQL，不能宣布全部核心验收通过。真实公开样本已走自定义上传及浏览器部分操作，全程UI及下载确认仍有缺项。F2/F5/F6/P5-02保持review，18/19，Docker deferred。停止后等待负责人验收，无后续自动任务。

## 最终产品交付接管 · 检查点 A（工程交接与 Quick Start 新用户流程）

2026-12-16，基于 `9d24851` 接管剩余产品交付。未修改 `.venv`、`uv.lock` 或历史实验产物，新增真实 API 调用 0 次（扩展台账保持 60/76、剩余 16 次不变）。

- **A1 模型设置（`src/datapilot/studio/model_config.py`）**：提供网页端模型配置、连接测试、修改、启停及删除入口。支持已验证的 DeepSeek 官方配置及标注为兼容待测的 OpenAI-Compatible 接口；明确并实现三级配置优先级（工作区 `0600` 本地文件 > 宿主环境变量/`.env` > 本地确定性分析模式），完整保留 `.env` 兼容性。密码框输入、不回显明文、权限异常失败关闭、错误消息严格脱敏；连接测试仅由用户显式触发并标注潜在 API 费用。
- **A2 Quick Start 快速开始 & A3 指标推荐（`src/datapilot/studio/onboarding.py`、`src/datapilot/studio/ui.py`）**：首页与侧栏新增快速开始向导，串联模型状态确认、CSV/XLSX/Parquet 上传、字段类型自动识别、隐私敏感列默认隔离、全表行数与缺失值质量核验、受控引擎实测时间覆盖查询、可选业务背景持久化、基于已授权字段的业务指标推荐与批量编辑发布，并一键跳转至分析工作台。推荐器严格从已授权表结构推导，不伪造不存在的收入、利润或转化指标，不向外部模型发送业务数据。
- **A4 统一商业分析入口（`src/datapilot/studio/nl_workbench.py`、`app/streamlit_app.py`）**：打通内置数据源与用户自定义数据源的自然语言商业分析工作台，一次分析同时输出业务口径理解、受控 SQL 查询结果与经营图表、可交互调节并持久化保存的 BI 看板、以及区分事实/相关性/待验证假设/行动建议的经营诊断报告（如实标记 `local_deterministic` 与 `autonomous_model` 来源），支持浏览器下载及本地工作区 `exports/` 落盘导出。保留全部原有专业 Studio 页面。
- **专项测试与静态检查**：新增 `tests/test_quickstart_product.py`，联合既有 `tests/test_streamlit.py`、`tests/test_studio.py`、`tests/test_product.py` 共 18 项通过；`ruff check .` 与 `ruff format --check .`（177 个文件）通过。剩余事项：执行检查点 B（Agent 多指标覆盖与计划补全可靠性修复）及检查点 C（全新工作区浏览器端到端验收与全量回归）。

## 最终产品交付接管 · 检查点 B（Agent 必需指标覆盖与计划补全可靠性修复）

2026-12-16，基于检查点 A 提交 `6a5af2c`。未触发真实 API 请求（扩展台账保持 60/76、剩余 16 次不变），不降低任何 SQL 权限、预算或证据校验门禁。

- **确定性必需指标保留与通用计划补全（`src/datapilot/studio/completion.py`、`src/datapilot/studio/workflow.py`）**：
  - 将必需指标解析升级为按长度优先的非重叠字面匹配（避免如“平均记录收费”误触发子串“记录收费”），合并宿主 `required_metrics` 与问题中的明确指标。
  - 当模型初始 `plan` 仅规划部分必需指标或仅返回分组/条件跟进项时，不再通过反复打回要求模型重写整份计划，而是由宿主确定性补齐缺失必需指标的无条件总体基线任务、规范化带维度的 `compare -> dimension_compare`、剔除指标自身固定等值过滤列的冗余分组维度及被同维度比较覆盖的重复拆解，并在首轮队列中执行已识别必需指标的总体基线查询，允许模型在第二轮看到真实基线事实后自主决定渠道/分组跟进分析及最终策略报告。
  - 对存在重复业务标签歧义或问题明确要求数据源未定义指标概念（如利润、ROI、退款等不存在字段）的情形，在调用模型或执行 SQL 前直接返回 `clarification`（0 SQL）；对未授权指标继续 `permission_denied` 失败关闭；未完成跟进或报告时严格保持 `partial`，绝不标为 `complete`。
- **历史失败形状离线回放与专项验证（`tests/test_v1_completion.py`）**：直接读取 `benchmarks/v1/f2-trace.json` 中记录的两次真实电商失败计划结构（Turn 1 单指标遗漏 `purchase_rate` 及跟进项、Turn 2 全维度无总体项），通过 `ExpansionLedger` + `GovernedModel` + `httpx.MockTransport` + 真实 DuckDB 快照完成线级离线验证：单轮请求体均 `<= 6144 B`，各仅用 3 次模型请求（5 次预算内保留 2 次报告预算），完整覆盖 `payers`（3 → 1）、`purchase_rate`（75% → 25%）及渠道拆解并产出完整证据策略报告。专项 `test_v1_completion.py`、`test_studio_batches.py`、`test_studio_completion.py`、`test_studio_fact_strategy.py`、`test_studio_product_contract.py`、`test_studio_workflow.py`、`test_f2_egress.py` 共 77 项全部通过；Ruff 检查通过。剩余事项：全新工作区浏览器端到端验收、独立对账及最终全量回归。

## 最终产品验收（全新工作区 data/v1-final-e2e）

2026-12-16，基线 `61f3450`。真实 API 调用 0 次（扩展 60/76 不变），仅用回环本地模拟接口测试连接。
- **浏览器（./start.sh，真实页面操作）通过**：Quick Start 上传 10 万行 NYC 样本 CSV、字段识别（date/integer）与质量（0 缺失）、业务背景、快照发布、5 项指标推荐并批量发布、自然语言双指标分析（含 31 日趋势图）、看板改窗口至 1/1–1/8 重算并保存 `board_nyc_trips_100k` v1、诊断报告（What/Why/Next 与因果边界声明）、导出 .md/.json 落盘及 .md 下载（5,765 B）。
- **独立 SQLite 对账一致**：全窗口 total 267,443,625 / fare 179,802,216（100,000 行）；1/1–1/8 为 49,971,178 / 34,060,529。
- **模型设置**：浏览器内保存配置成功；首次「测试连接」失败系回环模拟接口被沙箱拦截，非产品缺陷（保留该失败记录）。沙箱外重启后，用同一已保存配置的后端复测成功（10 tokens），配置文件权限 0600，重启后配置、数据源、看板、导出文件均保留。
- **未在浏览器内完成（子代理额度耗尽）**：重启后界面内测试连接、界面内加载并重算已保存看板，仅做后端层验证。浏览器内的数据分析走本地确定性模式；真实模型验收（含 required_metrics 复验）尚待授权，Checkpoint B 仅为离线回放验证。
- **全量回归**：379 passed、11 skipped（未启动 ClickHouse 的集成用例，沿用此前 381/383 含 ClickHouse 的记录）；Ruff 与格式、git diff 检查通过。
- 限制：自然语言须提及已发布指标名；OpenAI-Compatible 仅验证基础连通；单表快速导入，多表请用 Data Studio。正式验收仍 18/19，P5-02 review，等待负责人验收。

## 产品化 SaaS UI/UX 全面整改与浏览器 14 项全链路复验

2026-12-16，基于 `b126716`。未改动底层查询/语义/Agent 架构，未修改 `.venv`、`uv.lock` 或历史缓存，未消耗真实付费 API 配额（真实调用新增 0 次，扩展台账保持 60/76、剩余 16 次）。

- **SaaS 视觉设计与交互统一（`.streamlit/config.toml`、`src/datapilot/studio/theme.py`、`src/datapilot/studio/ui.py`、`app/streamlit_app.py`）**：
  - 建立现代浅色 SaaS 设计体系（画布 `#F7F9FC`、纯白悬浮卡片 `#FFFFFF`、轻边框 `#E8EDF3`、主色绿 `#37C99A` / 蓝 `#4DA3FF` / 紫 `#8B7CFF` / 橙 `#FFB84D`，Inter + 系统中文无衬线字体栈，无外部大型字体下载）。
  - 新增 **Hub（首页总览）** Bento 仪表盘（语义资产分段容量条、新用户主线 SVG 环形进度、活跃数据源状态流、受控引擎半环仪表 + 内置快速体验沙盒），升级左侧胶囊式导航栏、5 阶段动画进度条、圆角柱状图/平滑面积曲线 Plotly 主题，并支持 `@media (prefers-reduced-motion: reduce)` 无障碍低动态偏好。
  - 统一整改 `Hub`、`Quick Start`、`Model Settings`、`AI Analyst`、`Dashboard Studio`、`Strategy Advisor`、`Data Studio`、`Metric Studio`、`Automation & Reports` 页面布局与交互；为 `Strategy Advisor` 离线模式补齐基于真实查询证据的 `local_deterministic` What/Why/Next 策略报告与 `.md` 导出能力；为 `Dashboard Studio` 增加独立看板标识输入框。
- **浏览器发现并修复的局部阻塞**：
  1. 首页 Bento HTML 模板中空行后的 4 空格缩进被 CommonMark 解析为 `<pre><code>` 代码块：在 `theme.py` 增加 `_clean_html()` 统一剥离行首缩进与空行，复验 4 张 Bento 卡片正常渲染（`preCount=0`）。
  2. 首次加载侧栏默认折叠：在 `st.set_page_config` 显式声明 `initial_sidebar_state="expanded"`，复验桌面端默认展开。
  3. `Dashboard Studio` 保存命名看板需展开高级 JSON：新增内联「看板标识」输入框，支持直接命名保存与加载。
- **独立工作区（`data/v1-ui-acceptance`）14 项真实浏览器全链路验收与独立 SQL 对账**：
  - 通过 `./start.sh` 启动并全程在桌面浏览器（`1440x960`）实测通过：API 配置保存与 `0600` 权限掩码回显（`sk-••••••••••••••••`）、回环模拟接口「🔌 测试连接」通过（254.0 ms，10 tokens）、上传 128 行 `retail_orders.csv`、字段与 0 缺失质量摘要、7 项业务指标推荐与批量发布、AI Analyst 三指标自然语言并行分析、Dashboard Studio 生成看板并命名保存 `retail_exec_board` v1、加载已存看板并按 `retail_orders.status=paid` 触发受控 SQL 筛选重算（平均实付由 `103,379.81` 变为 `125,821.38` 分，平均退款由 `15,317.02` 变为 `0` 分）、Strategy Advisor 三指标离线策略报告生成及 `custom_retail_orders-strategy-report.md`（5,723 B）浏览器下载、以及 `./start.sh` 服务重启后配置/掩码密钥/数据源/7 项指标/已保存看板跨会话完整恢复。
  - 独立 DuckDB SQL 对账结果 `(128, 13232616, 1960579, 103379.81, 15317.02, 24, 125821.38, 0.0, 24)` 与界面展示数字 100% 一致。
  - 全量自动化回归：`data/p5-product-env/bin/python -I -m pytest -q` 为 `379 passed, 11 skipped`（258.06s，跳过项为未启动本地 ClickHouse 服务的 11 项集成测试）；`ruff check .`、`ruff format --check .`（178 个文件）与 `git diff --check` 全部通过。
  - 真实付费外部模型在线推理本轮按约束未调用（标记离线通过/真实付费模型未新增调用）。正式任务状态保持 18/19，`P5-02` 保持 `review`。

## V1.0 最终真实模型验收（DeepSeek，合成电商，同一冻结快照）

2026-12-16，基线 `629b18d`。使用 `.env` 中 deepseek / deepseek-flash（工作区无 model_config.json，生效来源为环境变量），沿用原合成电商问题与快照 `ba1bdf59…`，宿主许可仅延长有效日（副本 logs/v1/final-live-policy.json，0600，已被 Git 忽略）。本轮真实请求 8 次（授权上限 10，剩余 2），台账扩展 68/76，剩余 8。

- **Run 1（浏览器，b84786ff…）**：2 请求、4 SQL，必需指标 payers、purchase_rate 总体任务均由确定性补全执行；第 2 轮模型响应无效，`model_invalid_response`，partial，无报告（保留 logs/v1 审计包）。
- **Run 2（浏览器，cc4613a2…）**：3 请求、12 SQL、4 任务全部覆盖（总体 + 渠道，两个指标），事实与独立核算一致；报告请求输出触及 512 tokens 被截断，随后唯一预留的报告修复请求在本地被 6144 B 线上限拒绝（修复请求估算 >6144 B，该次未发出、无费用），状态 partial，未冒充完整。
- **阻塞问题与修复**：截断后修复反馈过长（原 ≈356 B）。仅在 `report_truncated` 时压缩反馈（`workflow.py`），不改变 6144 B 上限、预算或证据校验。离线回放（`tests/test_v1_completion.py` 新增截断参数用例）：修复请求 6044 B→5833 B，完整报告。
- **Run 3（367c18f7…，修复后，status completed / report complete）**：3 请求、12 SQL、4 事实、autonomous_model。独立 DuckDB 核算一致：购买用户 3→1（web 2→0，partner 1→1）；转化率 75%→25%（web 100%→0，partner 50%→50%）。模型在看到总体结果后自主追加渠道拆解，报告含发现/判断/待验证假设/行动（负责人、频率、优先级、监控指标）/数据限制，查询 ID 均可追溯。结果保存 benchmarks/v1/live-final-run3.json、.md。
- **用量**：本轮 8 请求，11,268 输入、2,566 输出 tokens，估算 US$0.005443536；P5 累计 555 请求、638,844 输入、83,798 输出、估算 US$0.182701680。
- **全量回归与静态检查**：修复后在隔离环境 `data/p5-product-env` 执行全量 `python -I -m pytest -q` 为 `380 passed, 11 skipped`（311.08s，跳过项为未启动本地 ClickHouse 的 11 项集成测试）；`ruff check .`、`ruff format --check .` 与 `git diff --check` 全部通过。
- **限制与最终验收申请**：Run 3 因浏览器子代理额度耗尽，经与 Strategy Advisor 相同的 `ApplicationService.analyst` 入口执行，未在浏览器内展示（浏览器内真实模型运行为 Run 1/2，均为 partial）；单个合成场景、小样本，策略为描述性建议不证明因果；真实模型单次通过不外推任意场景 100% 稳定。三项核心功能（自然语言商业分析、多指标必需项完整覆盖、自主经营诊断与带证据策略报告）均已通过真实 DeepSeek 验证，正式提交 DataPilot V1.0（P5-02）最终验收申请（负责人审核确认前状态保持 `review`、18/19）。

## P5-02 & DataPilot V1.0 最终验收批准 · done

2026-12-17，基于提交 `6bbc1da`，项目负责人正式批准 DataPilot V1.0 最终验收：
- **状态更新**：`P5-02` 标记为 `done`，正式任务验收更新为 **19/19**；`F2`、`F5`、`F6` 同步标记为 `done`。
- **验收依据**：新用户 SaaS 工作台 14 项浏览器全链路检查通过（`629b18d`），以及使用 `.env` 真实 DeepSeek API 的自然语言商业分析、多指标必需项确定性覆盖、Agent 自主追加渠道诊断与有真实 Query ID 证据的策略报告验证通过（`6bbc1da`，Run 3 `367c18f721c44428b1c4b861407cae26`，独立 DuckDB 核算一致）。
- **已确认并记录的已知限制**：最终成功运行（Run 3）通过与前端一致的 `ApplicationService.analyst` 后端入口完成；未启动本机 ClickHouse 时 11 项集成测试跳过（`380 passed, 11 skipped`）；真实外部模型仍存在偶发格式或长度波动的可能，由受控契约与证据门禁失败关闭为 `partial`；交付定位为本地单用户 V1.0 产品（Docker 保持 `deferred`）。
- **收尾归档**：保留全部历史实验、失败记录、真实执行轨迹、截图、预算台账（扩展 `68/76`，P5 累计 `555` 请求）、产品 `.venv`、缓存与数据工作区。不启动 P6，DataPilot V1.0 开发正式结束。

## DataPilot V1.0 GitHub 发布准备与干净环境安装验证

2026-12-17，基于提交 `ebe415b`。未新增业务功能、未修改 UI/架构、未触发付费 API 请求，完整保留本地 `.venv`、`.uv-cache`、`data/`、`logs/` 与全部历史实验记录。

- **GitHub 主页与双语文档**：完善英文主页 `README.md` 并新增完整中文版 `README_CN.md`，涵盖项目定位、Databao Agent 与 WrenAI 设计参考及 100% 独立实现声明、产品演示动图（`docs/assets/datapilot-demo.gif`）与 6 张脱敏高清截图（`docs/assets/screenshots/01-hub.png`～`06-strategy-advisor.png`）、Mermaid 系统架构图、安装启动、网页端 API 配置、内置示例 CSV 流程、实测评测数据、目录树、FAQ 与已知限制；同步更新 `docs/PROJECT_GUIDE.md`。
- **首次安装脚本、配置模板与公开示例数据**：新增 `setup.sh`（自动隔离外部 Python/Conda 变量、检查 `uv` 与锁定 Python `3.12.14`、按 `uv.lock` 创建项目 `.venv` 并自检 15 个核心模块，支持 `--offline` 与 `--dev`），保留 `./start.sh` 为日常启动入口并更新未初始化提示；完善 `.env.example`（仅含占位符与三级配置说明）与 `.gitignore`（补充 `policy.json` / `*-policy.json`）；新增 180 行公开合成电商示例 `examples/ecommerce_orders_sample.csv`（10.8 KB）与 `examples/README.md`。
- **安全、Git 历史、体积与许可证核查**：扫描全部跟踪文件与全量可达 Git 历史对象，确认 0 真实 API Key、0 `.env` / `model_config.json` / `budget.sqlite` / `.duckdb`、0 个人绝对路径（仅最近本地提交作者元数据含本机主机名 `astroz@AstroZdeMacBook-Air.local`，未擅自改写 Git 历史）；发布跟踪文件总计约 5.0 MiB（最大单文件为演示 GIF 约 753 KB）；核查锁定环境中 78 个第三方依赖均为 `MIT` / `Apache-2.0` / `BSD` / `PSF-2.0` / `MPL-2.0` 兼容许可，无 GPL/AGPL 依赖，未擅自添加仓库根 `LICENSE`。
- **干净临时目录新用户实装验证**：将纯仓库文件导出至 `/tmp/datapilot-github-clean-test`（无 `.env`、`.venv`、`data/`、`logs/`），以缓存辅助模式（`UV_CACHE_DIR=... ./setup.sh --offline`）完成首次初始化（安装 74 个锁定包并通过模块自检），启动该目录 `./start.sh` 并经真实浏览器实测通过：免密钥开箱、`Model Settings` 保存/掩码回显/删除、上传 `ecommerce_orders_sample.csv`（180 行、0 缺失）、7 项指标批量发布、三指标自然语言分析（`180` / `2,690,094 分` / `265,134 分`，与独立 Python 对账 100% 一致）、保存看板 `ecommerce_exec_board` v1、生成并下载策略报告 `custom_ecommerce_sample-strategy-report.md`（4,733 B）。测试后已关闭临时服务并清理 `/tmp` 临时目录。
- **正式发布收尾（2026-12-17）**：经项目负责人批准，添加根目录 `LICENSE`（Apache License 2.0）与 `NOTICE`（第三方依赖与架构参考归属声明），将 `README.md` 与 `README_CN.md` 仓库地址更新为 `https://github.com/ASTROZ-ZZ/DataPilot.git`，配置 `origin` 并推送 `main` 分支及 `V1.0.0` 标签。
