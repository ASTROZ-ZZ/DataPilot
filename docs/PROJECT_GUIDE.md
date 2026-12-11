# 使用、演示和复现指南

## 隔离安装

从仓库根目录操作。首次安装需要访问 Python 和 PyPI 的分发源。已有包缓存时可使用 `--offline`。

```bash
uv python install 3.12.14 --no-bin
export UV_PROJECT_ENVIRONMENT="$PWD/data/repro-env"
uv sync --locked --extra ui --extra api
uv run --no-sync python -V
uv run --no-sync python -c 'import datapilot'
```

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
uv run --no-sync streamlit run app/streamlit_app.py \
  --server.address 127.0.0.1 --browser.gatherUsageStats false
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
