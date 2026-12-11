# DataPilot 商业分析工作台

在仓库根目录启动 Streamlit。服务默认只绑定回环地址，关闭 Streamlit 使用统计。演示数据由手工金标 CSV 在临时目录物化，关闭数据引擎后清理。

```bash
uv sync --locked
uv run --extra ui streamlit run app/streamlit_app.py
uv run datapilot analyze --source retail_gold '最近三个完整月净营收如何变化，按渠道'
uv run datapilot analyze --source rides_gold '最近三个完整月行程收入如何变化，按出行区域'
```

页面从可信目录切换数据源和参考日。输入零售净营收、有效订单量、客单价、退款率、付费用户数或人均付费金额，支持完整月、渠道、地区、环比及同比。品类采用独立的明细标价金额。先运行一次按渠道分析，再输入「按地区」可保留同一指标及日期的范围。需另选数据源或参考日时重新执行。已覆盖的空月份展示缺值，无同比覆盖明确提示。拒绝及未通过验证的分析不会生成可下载报告。

图表与报告取自同一 VerifiedReport。KPI 面板显示报告总值、最近完整月及其变化率。趋势、拆解和贡献共享受控指标查询。证据面板列 Query ID、状态、执行指纹及可信程序编译的本地输入 SQL。输入 SQL 可与原始指纹核对，执行 SQL 已由引擎改写，保留独立指纹。

## 第二数据源

在侧栏切换至「合成出行」。支持行程收入、完单量、平均车费和出行区域。三个完整月的行程收入为 150 USD，月度为 30、40、80 USD。零售与出行使用相同 Agent、语义编译、受限引擎和验证台账。工作台单次展示一个指标，多指标评测通过分别带证据的结构化计划组合。

## 模型配置

界面和 CLI 均运行离线确定性模式。在宿主集成中可把显式配置的 `OpenAICompatibleModel` 注入 `run_study`，其工具仍只允许触发宿主已绑定的分析请求。实际启用外部供应商前需要单独授权。沿用 `DATAPILOT_MODEL`、`DATAPILOT_MODEL_BASE_URL`、`OPENAI_API_KEY`、`DATAPILOT_MODEL_TIMEOUT_S` 和 `DATAPILOT_MODEL_MAX_OUTPUT_TOKENS`。默认 HTTP 超时 10 秒，每次输出 512 token，图的模型调用总上限 6 次和临时重试上限 1 次。SDK 内部重试关闭。结构化工具不接收源路径、任意 SQL 或数据字段。

已验证 OpenAI-compatible SDK 适配契约。启用时需确认供应商、模型、工具调用支持、费用和可发送的问题内容，确保问题不含敏感信息。当前未运行真实供应商 smoke。

## P5-02 产品交付

工作台可选择宿主已注册的合成及 NYC 样本、可用引擎和获准模型模式。纽约样本仅限本地统计，DeepSeek 真实入口支持固定合成试用。保留趋势、维度、贡献、查询证据和报告下载。[实际演示及配置](PROJECT_GUIDE.md) · [实测验收](P5_DELIVERY.md)
