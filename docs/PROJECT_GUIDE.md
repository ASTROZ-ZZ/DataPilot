# 使用、演示和复现指南

## 新用户快速上手（推荐）

0. **首次克隆初始化**：从 GitHub 克隆仓库后，在项目根目录执行一次 `./setup.sh`（离线缓存环境可执行 `UV_CACHE_DIR="$PWD/.uv-cache" ./setup.sh --offline`），自动按 `uv.lock` 创建独立的 `.venv` 并完成依赖自检。
1. 运行 `./start.sh`，打开 `http://127.0.0.1:8501`，默认进入 **🏠 Hub · 首页总览**（展示语义资产容量、接入进度环、活跃数据源状态与内置快速体验沙盒）。
2. （可选）左侧导航「⚙️ Model Settings · API 设置」：选择服务商（DeepSeek 已验证；OpenAI-Compatible 为兼容模式，未经完整金标验证）、填写 API Key（密码框）、Base URL、Model，保存后显示掩码状态（`sk-••••••••••••••••`），并可显式点击「🔌 测试连接」（可能产生少量 API 费用）。配置优先级：工作区网页配置（`<工作区>/model_config.json`，权限 `0600`，已被 Git 忽略）> 环境变量/`.env` > 本地确定性分析（无 Key 也能完整使用）。
3. 「🚀 Quick Start · 快速接入」：可直接上传仓库随附的公开示例 [`examples/ecommerce_orders_sample.csv`](../examples/ecommerce_orders_sample.csv)（或任意自有 CSV/XLSX/Parquet）→ 自动识别字段类型与全表缺失值质量摘要 → 填写可选业务背景 → 确认主时间列与数据覆盖范围 → 发布只读快照 → 查看并编辑智能推荐指标（批量校验发布）→ 一键跳转分析工作台。疑似敏感列默认不授权。
4. 「💬 AI Analyst · 分析工作台」：输入单指标或多指标自然语言问题（提及已发布指标名称，或问「整体经营概况」）；在同一工作台查看口径识别、趋势与拆解图表、支持日期/维度筛选重算并保存的动态 BI 看板，以及区分事实/相关性/待验证行动建议的经营策略报告（What/Why/Next），并支持一键下载 `.md`/`.json` 报告。
5. 也可随时通过左侧导航进入专项工作台：「📊 Dashboard Studio · 看板」（支持命名保存、跨会话加载及全局日期/维度联动重算）、「💡 Strategy Advisor · 策略」（多指标受控诊断与策略报告导出）、「🗄️ Data Studio · 数据源」与「📐 Metric Studio · 指标中心」。工作区默认 `data/studio`，可用 `DATAPILOT_STUDIO_ROOT` 切换；服务重启后模型配置、数据源、指标与已保存看板自动恢复。
6. 问到数据中不存在的概念（利润、ROI 等）或指标重名时，系统请求澄清而不伪造结果。

## 产品环境初始化与日常启动

项目根目录 `.venv` 是负责人长期保留的产品运行环境。当前锁定 Python 3.12.14。初始化或修复时，从项目根目录执行一次以下命令，优先使用已有缓存并禁止联网。

```bash
UV_CACHE_DIR="$PWD/.uv-cache" UV_PROJECT_ENVIRONMENT="$PWD/.venv" \
  uv sync --locked --offline --extra ui --extra api --extra xlsx
```

离线同步若报告具体缺失的软件包，应先核对版本、大小和缓存，再决定联网补齐。锁文件使用 PyPI 来源，临时切换 `--default-index` 或 `--index-url` 会改变解析来源，可能触发重新解析与锁文件更新要求。日常运行使用下面的独立入口，不需要手工激活环境。

```bash
./start.sh
```

打开 `http://127.0.0.1:8501`，在终端按 Ctrl+C 停止。脚本自动定位根目录，检查项目 Python 和依赖，使用 `.venv/bin/python -I -m streamlit`，默认仅监听回环，关闭使用统计。启动不执行 uv 或安装操作；参数或依赖异常时显示修复指令。脚本不会自动读取 `.env`，模型配置沿用宿主显式环境变量和既有授权。只启动本地页面不会消耗模型额度。

维护产品环境时必须保留 `ui`、`api`、`xlsx` extras。不要在产品 `.venv` 执行省略 extras 的精确同步。若需要直接使用 uv 启动，也必须指定 `--no-sync` 和项目环境，并通过 `python -m streamlit` 确认解释器归属。

## Codex 隔离验收环境

既有 `data/p5-product-env` 与 `data/p5-isolated-env` 可继续用于验收。以下命令只作用于指定的独立测试环境，共享项目缓存。

```bash
UV_CACHE_DIR="$PWD/.uv-cache" UV_PROJECT_ENVIRONMENT="$PWD/data/p5-product-env" \
  uv sync --locked --offline --extra ui --extra api --extra xlsx
UV_CACHE_DIR="$PWD/.uv-cache" UV_PROJECT_ENVIRONMENT="$PWD/data/p5-product-env" \
  uv run --no-sync pytest
```

测试后关闭临时服务，保留产品环境、既有独立验收环境和缓存。[F4 核查及验收](F4_ENVIRONMENT.md)

合成零售和出行金标随仓库提供。生成独立的零售练习文件可使用以下命令，目标应是新目录。产品公开入口绑定独立金标，生成数据请由可信导入工具单独注册。

```bash
uv run --no-sync python -m datapilot.data.retail --seed 42 --orders 128 --customers 24 \
  --start-date 2025-01-01 --end-date 2025-05-15 --as-of 2025-05-15 \
  --format both --output data/generated/retail-demo
```

NYC 产品路径复用已有的 P4.5 合格样本。保留 `sample/manifest.json`、`sample/expected.json`、`sample/trips.csv`，本地重新对账还需要 `verification.json`。按照 [NYC 数据说明](NYC_TAXI.md) 复用已授权的原始文件或留存样本。没有样本时可以完整运行合成演示。此处复现无需重新下载月文件。申请新的下载或出站用途应独立于本地验证。将 P4.5 根目录设置给宿主：

```bash
export DATAPILOT_NYC_SAMPLE=data/public-nyc/p45
```

使用本机 ClickHouse 时先按受控回环方案恢复实例，给宿主指定已注册且与夹具匹配的物理数据库名。名称由可信导入返回，示例中的变量值由操作人替换。[ClickHouse 安装与绑定](P3_CLICKHOUSE_PLAN.md)

```bash
export DATAPILOT_CLICKHOUSE_INSTANCE=data/p3-clickhouse/your-local-instance
export DATAPILOT_CLICKHOUSE_RETAIL_GOLD_DB=your_registered_retail_database
export DATAPILOT_CLICKHOUSE_RIDES_GOLD_DB=your_registered_rides_database
```

## 四个入口

### Streamlit

```bash
./start.sh
```

1. 合成零售使用默认参考日，运行默认问题。查看净营收 380.00 CNY、趋势、渠道拆解和变化贡献。
2. 切换合成出行，离线默认窗口显示行程收入 150.00 USD。需要同比时明确写“同比”。
3. 已注册 NYC 的情况下，选择样本和“行程记录数”或“记录收费按日趋势”。参考覆盖固定 2025 年 1 月，本地数据不进入外部模型。
4. 展开证据查看 Query ID、快照和执行指纹，下载 Markdown。合成离线报告还显示本地编译 SQL。

### CLI

```bash
uv run --no-sync datapilot analyze --source retail_gold --as-of 2025-05-15 \
  '最近三个完整月净营收如何变化，按渠道'
uv run --no-sync datapilot analyze --source nyc_taxi_yellow_sample \
  --output data/nyc-report.md 'NYC 样本记录收费总额是多少？'
```

合成来源可选 `--engine clickhouse`。报告目标文件须为空闲路径。退出码 `0` 表示发布，`1` 表示权限或服务失败，`2` 表示需要澄清、超出覆盖、无答案或参数错误。原 `datapilot ask` 仍提供 P1 零售字段级证据演示。

### FastAPI

```bash
uv run --no-sync python -m datapilot.api
curl -fsS http://127.0.0.1:8765/health
curl -fsS http://127.0.0.1:8765/ready
curl -fsS http://127.0.0.1:8765/openapi.json
curl -fsS http://127.0.0.1:8765/sources
curl -fsS http://127.0.0.1:8765/analyze \
  -H 'Content-Type: application/json' \
  -d '{"source":"retail_gold","question":"最近三个完整月净营收"}'
```

响应包含请求、分析与适用的 Agent ID，查询 IDs、快照和指纹。采用正确的 `source`、`mode`、`engine` 和 `as_of`。路径、凭据和未声明字段会被拒绝。以 Ctrl+C 结束服务。[API 契约](API.md)

### 自动报告

```bash
uv run --no-sync python -m datapilot.jobs tick --job configs/retail_report_job.json \
  --now 2025-05-15T09:00:00+08:00 --store data/reports/demo
uv run --no-sync python -m datapilot.jobs run --job configs/retail_report_job.json \
  --as-of 2025-04-15 --store data/reports/demo
uv run --no-sync python -m datapilot.jobs status --store data/reports/demo
```

`tick` 是单次受控时钟检查，可交给宿主调度。报告目录以 Run ID 命名，包含 JSON、Markdown 和条件触发的 `alerts.json`。同周期相同配置返回同一 ID。终态失败保留，恢复宿主设置后可在新周期或新任务 ID 执行。NYC 本地任务支持固定样本描述，比较及异常检测返回数据不足。[配置与例子](JOBS.md)

## 自定义数据与看板

启动工作台前可为宿主设置 `DATAPILOT_STUDIO_ROOT=data/studio`。不同入口要共用同一路径才能访问相同来源、指标和看板。停止工作台后重启仍能恢复已发布版本。

1. 在 **Data Studio** 上传 CSV、Parquet 或 XLSX。XLSX 需启用 `xlsx` extra，上传后选择工作表。检查类型和质量结果，确认日期覆盖、业务时区、主键及授权字段。单表选择事实表，多表还需声明事实表与维表的键和多对一关系。发布后记录快照版本。检测到孤儿外键或重复主键时先修源文件，再发布新快照。
2. 在 **Metric Studio** 基于已授权列发布计数、去重、合计、平均或比率。配置筛选条件、单位、可用维度和日期字段。比率需明确分子分母，空分母保留未定义。AI 推荐功能需有效出站授权，确认草稿后才能发布。
3. 在 **AI Analyst** 输入问题并选择来源、模式及窗口。内置来源可执行支持的本地自然语言模板。自定义来源默认使用结构化算子和已发布指标。通过 **Strategy Advisor** 可执行单来源多步骤分析。达到预算或缺证据时查看部分结果、停止原因及已验证任务。
4. 在 **Dashboard Studio** 配置字段、指标版本、图表类型、日期范围与联动维度。授权的 AI 生成仅提交可审核草稿。点击重算后检查筛选窗口、组件状态和 Query ID；已保存看板可恢复旧版设置。筛选触发新的 SQL，去重和比率按新范围重新计算。
5. 在 **Strategy Advisor** 查看事实、待验证假设和行动建议，确认后再用于业务决策。用工作台下载看板或策略报告的 JSON。自动报告另提供 Markdown。在 **Automation & Reports** 选择保存的看板，手动生成报告或配置定时任务，成功报告可下载。对相同任务和周期重复请求会复用已有运行记录。

以下命令只做本地合成复现。首次使用一个新目录；生成脚本会保留已有验收记录。

```bash
uv run --no-sync python scripts/studio_acceptance.py data/studio-demo setup
uv run --no-sync python scripts/studio_acceptance.py data/studio-demo gold
export DATAPILOT_STUDIO_ROOT=data/studio-demo/workspace
uv run --no-sync datapilot studio sources
uv run --no-sync datapilot studio metrics custom_storefront
uv run --no-sync streamlit run app/streamlit_app.py --server.address 127.0.0.1 --browser.gatherUsageStats false
```

试用已审批的扩展真实模式前，由宿主使用 600 权限的本地策略文件。设置 `DATAPILOT_STUDIO_POLICY` 为该文件路径，并从忽略的 `.env` 注入 `DEEPSEEK_API_KEY`，设置 `DATAPILOT_ENABLE_DEEPSEEK=1`。实际出站要求策略中的来源、快照、指标与授权字段、配置签名、获批问题和失效日全部一致。策略子目录与预算台账仅在本机；应用沿用 `logs/p5/budget.sqlite`、已审批的分区硬限及单次模型、工具和查询限额。测试所生成的本地策略不能代替真实外发审批。没有有效审批、已过期或预算不足时关闭真实模式，使用本地算子即可。NYC 与用户实际数据属于本地场景。

| 现象 | 处理 |
| --- | --- |
| XLSX 未被识别 | 同步 `--extra xlsx`，上传后手工选择实际工作表。 |
| 看板恢复后部分组件失效 | 查看快照、指标版本、缺列及最新授权。若需要刷新口径，从新快照保存新版本。 |
| 留存无分母或日期不足 | 确认事件键和回访日期覆盖，未满观察窗口的周期继续保留缺失。 |
| 自主分析部分完成 | 查看单题预算或证据诊断。已有证据可供人工复核，辅助建议单独导出。 |

[实际产品复验与证据](P5_PRODUCT_EXPANSION_ACCEPTANCE.md)

## 真实模型的本机开启

在权限为 600 且被 Git 忽略的 `.env` 中配置 `DEEPSEEK_API_KEY`。以既有预算台账和明确试用授权为前提。模式保持 Flash Non-thinking，当前允许参考日 `2025-05-15`。仅下列两个问题获准出站：

| 数据源 | 问题 |
| --- | --- |
| `retail_gold` | 最近三个完整月的净营收是多少？ |
| `rides_gold` | 最近一个完整月的行程收入是多少？ |

```bash
export DATAPILOT_ENABLE_DEEPSEEK=1
uv run --no-sync --env-file .env datapilot analyze --source retail_gold \
  --mode deepseek '最近三个完整月的净营收是多少？'
```

启动工作台或 API 时也可使用 `uv run --no-sync --env-file .env …`。工作台显式选择 DeepSeek 真实试用，API 使用 `"mode":"deepseek"`，其余情况默认本地离线。服务不接受请求方指定凭据或台账路径。产品试用每次最多 1 请求、512 输出 tokens、8 KiB 请求体，所有失败尝试计数。已有 P5 台账缺失、用量不确定或额度用尽时停机。只有经批准的合成问题、注册能力、授权 Schema 与必要工具约束进入模型。样本数据不进入请求。定时任务仍离线。[模型接入细节](DEEPSEEK.md)

## 测试与历史实验复算

```bash
uv run --no-sync pytest
uv run --no-sync pytest tests/test_r1_optimization.py tests/test_evidence.py \
  tests/test_product.py tests/test_nyc_taxi.py tests/test_nyc_parquet.py
uv run --no-sync python -m datapilot.evaluation --output data/duckdb-gold.json
uv run --no-sync python -m datapilot.evaluation --clickhouse-instance "$DATAPILOT_CLICKHOUSE_INSTANCE" \
  --output data/clickhouse-gold.json
uv run --no-sync python -m datapilot.data.p5_nyc --instance "$DATAPILOT_CLICKHOUSE_INSTANCE" \
  --output data/nyc-local-verify.json
uv run --no-sync python -m datapilot.knowledge --output data/knowledge-verify.json
uv run --no-sync python scripts/replay_evaluations.py > data/p5-replayed.json
uv run --no-sync ruff check .
uv run --no-sync ruff format --check .
git diff --check
```

ClickHouse 测试依赖本机回环实例，按 [P3 测试环境](P3_CLICKHOUSE_PLAN.md) 配置实际绑定。NYC 独立对账脚本复用已留存样本，输出必须是新文件。历史复算仅读取 `benchmarks/p5/` 与 `benchmarks/p5_v2/` 的逐题脱敏记录和金标，重算严格分数、延迟、Token 和配对差异。离线图表已随库发布。完整本地测量保存在 Git 忽略的 `logs/p5/`，付费台账无需分享。P3 的样本保持原样，可用数据与截图资源见 [技术报告](TECHNICAL_REPORT.md)。

## 常见问题

| 现象 | 处理 |
| --- | --- |
| 工作台没有 NYC | 检查宿主根目录设置，确认三个文件均在 `sample/` 下。 |
| NYC 拒绝真实模式 | 选择本地离线。NYC 仅发布固定月份的样本结果。 |
| 模型配置或预算不可用 | 确认宿主开关、官方 Flash、被忽略的密钥配置以及本机既有授权台账。预算不确定时先对账。 |
| ClickHouse 选项不可用 | 检查实例路径和对应的宿主数据源绑定，确认服务在回环监听。 |
| 请求分析未发布 | 核对指标、分析范围、引擎授权和结构化错误码。证据不足时避免手工补写数字。 |
| 点击 `运行分析` 未提交 | 窄窗口中折叠侧栏后操作，离线问题也可在输入框按 Enter 提交。 |

## 策略收尾状态

Strategy Advisor 显示完整、部分及失败报告，保留实际 Query ID、任务依赖、缺失证据与停止原因。完整建议需从已核验任务提取事实，部分报告可以导出已有结果。已冻结的付费用例无需重跑即可核对其验收记录。[收尾专项与真实复验](P5_PRODUCT_EXPANSION_CLOSEOUT.md)

## 从自有文件完成一次产品流程

1. 启动本地工作台。进入 **Data Studio**，选择 CSV、XLSX 或 Parquet，点击「检查文件」，逐表核对文件预览、类型与空值。多表依次上传并预览，配置主键、一对多关联的外键和事实表粒度。只对可用于查询的字段设置 `allowed=true`，发布后记下快照与版本。
2. 在 **Metric Studio** 选该来源，设置指标的事实表、时间列、单位、逻辑和可用维度。先试算，再发布；配置可在浏览器完成。
3. 在 **AI Analyst** 选择自定义来源，用界面参数运行本地分析。在 **Strategy Advisor** 对同一来源给出业务目标和实际日期窗口，查看追加任务、Query ID、缺失证据及停止原因。日期结束日不含在查询内。
4. 在 **Dashboard Studio** 手动添加指标，或在有授权时提交 AI 看板需求。全局日期、维度、联动选择会触发重算。保存后从「恢复已有看板」加载版本。下载的 JSON 包含实际结果及证据；Automation & Reports 可生成 Markdown。
5. 在 **Strategy Advisor** 审阅已验证事实、待验证假设、负责人、行动周期及监控指标后，下载策略 JSON。部分结果可导出并按状态识别。

默认本地。数据源可查询与可出站分别授权。真实模型需要项目负责人审批后，由宿主提供权限为 600 的本地许可文件，明确当前来源、快照、版本、指标签名、允许的问题、字段、聚合和有效期；同时以环境变量注入 API Key 和启用开关。在界面只选择「真实模型」，密钥不进入浏览器。禁止把本轮合成许可或专项预算复制给用户的新数据源。具体许可结构见 [Strategy Advisor](STUDIO_ANALYST.md)。

```bash
./start.sh
```

### 策略报告中的事实与证据

在 Strategy Advisor 选择已发布来源和日期窗口，输入业务目标并启动。展开 `task_` 行查看实际结果与 Query ID。完整报告会把数字、比较期和查询引用渲染成可读内容，可以分别下载 Markdown 和 JSON。报告里的事实、模型判断、待验证假设和人工行动分节显示。部分报告仅保留已经验证的任务和事实，配合停止原因查看缺少的证据。

自有数据先在 Data Studio 核对字段授权及表关系，再在 Metric Studio 发布指标。在 Dashboard Studio 通过全局日期和维度重新计算，保存并加载指定版本。真实模型需要宿主提供当前快照、指标与问题的专用出站许可。仅有本机查询权限时，应选离线模式；真实自有数据不继承合成演示权限。

### 数据覆盖与不可计算结果

在 Data Studio 的来源 JSON 中，可以为指标时间列显式声明覆盖范围，例如 `"coverage":{"sales.day":{"start":"2025-01-01","end":"2025-05-01"}}`。这表示该区间全部数据已提供，不是数据中最早和最晚记录的推测。修改声明需要发布新来源版本。未声明的空期不会解释为零业务量。金额全部缺失、零分母及尚未观察到的留存均可能显示“不可计算”。

分析和看板中的“分析口径与数据覆盖”可核对指标定义、版本、目标、基期、筛选及覆盖状态。参考日与目标期分别查看，当前月截至参考日之前，最近 30 天从参考日前 30 日起算。遇到重要时间歧义应明确日期后再问。详见 [F3 数据规则](F3_DATA_CORRECTNESS.md)。

## V1.0 自定义样本与显式分析要求

日常使用 ./start.sh。打开 Data Studio 上传 CSV、XLSX 或 Parquet，检查预览。确认字段名、日期与金额类型、主键、allowed 和关系后发布新快照。Metric Studio 逐项发布指标，每次等待“指标版本已发布”再继续。真实自有数据保持 disclose=false。

AI Analyst 的自定义来源入口用于本地算子分析。Dashboard Studio 选择来源和指标、配置组件及时间窗口，保存后可恢复；改变全局日期或业务维度后点击重新计算。查看对应查询证据，导出报告。经营建议在 Strategy Advisor 查看完整、部分或失败状态。明确写出需要的注册指标名称，重要歧义需要澄清。应用调用 AnalysisInput.required_metrics 可以绑定明确要求，未授权指标会被拒绝。

本次独立 NYC 工作区保留在 data/v1-nyc，可用 DATAPILOT_STUDIO_ROOT=data/v1-nyc ./start.sh 回看。样本来源 data/public-nyc/p45/sample/trips.csv，四项指标为行程数、计价器车费、记录收费、平均记录收费，金额单位为分。不得把收费解释为平台净收入。未声明整段覆盖时空结果保持未知。

外部模型由宿主配置环境密钥及精确来源、快照、指标、字段和问题许可，默认关闭。现有合成许可不能用于自有真实数据。真实数据本地使用不需要 API Key。截图及当前限制见 V1_ACCEPTANCE.md。
