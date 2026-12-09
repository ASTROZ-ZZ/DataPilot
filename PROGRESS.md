# 项目进度 / 会话交接

更新日期：2026-12-09。P0-01、P0-02 和 P1-01 均为 `done`。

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

**下一建议。** 待 P1-01 验收后再授权 P1-02。用可信导入脚本将 manifest 中登记的表物化到项目 DuckDB，以同一策略验证查询和 EXPLAIN 的授权、结果限制与真实取消。先用独立金标验证空结果和订单明细扇出。
