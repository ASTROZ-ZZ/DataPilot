# DataPilot V1.0 最终产品验收记录

2026-12-17，负责人正式批准本地单用户 V1.0 产品交付：`P5-02` 标记 `done`，正式任务验收 **19/19**，F2、F5、F6 全部标记 `done`。以下完整保留各阶段原始技术交付、失败诊断与最终真实模型复验记录。

## 产品能力

CSV/XLSX/Parquet 自定义导入、字段授权、主外键与关系校验、版本化指标、受控 SQL、KPI/趋势/比较/拆解/排名、动态看板、证据和报告、真实模型自主分析、CLI、FastAPI 和自动报告均已有实现。运行环境为保留的 Python 3.12.14 项目 .venv，使用 ./start.sh。

## F2 收尾

提交 e570731 增加 AnalysisInput.required_metrics，由可信调用方明确登记必需指标，另外按注册 ID 或名称识别问题中的明确指标。计划缺项进入原有一次可修复反馈，未覆盖时不能进入 SQL 或发布完整报告。新最小单运行预算为 5 请求，仍有 2 次报告预留。未知同义词不作自动映射，覆盖检查仅针对可靠识别的要求。

复用同一冻结合成电商问题和快照，宿主登记负责人明确的购买用户与总体转化率要求。许可内容不变，仅本地有效期续至 12 月 17 日。一次真实复验 96c4832f43064879a16f48564e13efad，用 2 请求，连续计划缺项，failed/model_contract，0 SQL，无报告。没有把历史不同运行结果拼接为完成。[实际运行](../benchmarks/v1/f2-run.json) · [逐轮诊断](../benchmarks/v1/f2-trace.json)

本次 2090 输入 tokens、278 输出 tokens，估算 US$0.000697176。P5 累计 547 请求、627576 输入、81232 输出、US$0.177258144。扩展累计 60/76、剩余16，其中原13次继续保留。费用为 usage 估算。已停止真实调用。历史 F2 两份完整报告 2/2 保留，电商严格业务要求仍未通过。

## F5 真实数据

限定检索项目及同级 Data_Analysis 路径，未发现 UserBehavior/RetailHero 文件，选用留存 NYC 2025 年 1 月 100000 行无放回样本。没有重新下载。以普通 CSV 上传服务创建 custom_nyc_v1，浏览器实际上传再创建 custom_nyc_browser。未扩大外发授权，指标 disclose=false。

四指标为行程记录数、计价器车费、记录收费及平均记录收费。SQLite 独立核算为 100000 条、1798022.16 USD、2674436.25 USD、26.7443625 USD。执行 KPI、31 天趋势、按日拆解、前十排名，保存看板并按一周日期重算，持久化重读通过。[小型结果与查询 ID 摘要](../benchmarks/v1/f5-summary.json)

原始本地证据在 logs/v1/f5-results.json 和 browser-board.json，用户数据及数据库在忽略目录 data/v1-nyc。原抽样排除任一金额为负的记录，只对该合格样本有效，不能推算总体或平台净收入。真实数据未发送给模型。

浏览器完成上传、预览、字段确认、快照发布和看板保存，六页打开。快速逐项指标提交实际保存2项，另外2项通过同一发布服务补齐。没有把服务补齐计为全程界面操作。导出报告已写入本地 logs/v1/nyc-report.md，浏览器下载落盘仍未确认。完整交互和导出验收尚有缺项，F5 review。

![实际指标页面](../benchmarks/v1/metrics.jpg)

## F6 回归与交付

当前代码全量 python -I -m pytest -q --tb=short，383 passed，261.43秒，含真实本地 ClickHouse 集成。新增覆盖专项15通过。CLI analyze 实际完成零售查询，自动报告任务完成，FastAPI TestClient health、ready、OpenAPI 均200。./start.sh 使用项目 Python 启动，浏览器六页可访问。Ruff 与172文件格式检查、Git差异检查通过。

独立双引擎36题及NYC各8题最终运行结果记录于PROGRESS.md。历史V1/V2及失败记录全部保留。真实合成模型策略、本地公开数据验证和冻结评估分别按各自适用范围解释。Docker deferred。

README、TECHNICAL_REPORT、PROJECT_GUIDE、TASKS 已同步。参考及许可证沿用 references/research.md 和 docs/REFERENCES.md，DataPilot 自身许可证待负责人决定。

## 交付判断

当前具备本地单用户候选版的主要功能，尚不足以宣称完整产品验收通过。核心缺项为真实电商计划仍未覆盖全部明确指标，另外真实数据浏览器全程操作及下载确认不完整。当前失败已被覆盖门禁识别，未发布伪完整结果。负责人可按PROJECT_GUIDE使用自有数据体验，P5-02继续review。

## 最终真实模型验收（2026-12-16）

使用 `.env` 的 DeepSeek（`deepseek / deepseek-flash`，生效来源为环境变量，无工作区本地覆盖）对冻结合成电商问题复验，必需指标 `payers` 与 `purchase_rate` 由确定性计划补全保留。本轮共消耗 8 次真实 API 请求（授权上限 10 次，扩展台账累计 68/76、剩余 8 次），三次运行完整保留：
- **Run 1（浏览器，`b84786ff83cb461f9b142d43e686d9fb`）**：2 请求、4 SQL，确定性补全成功执行 `payers` 与 `purchase_rate` 总体对比，第 2 轮跟进响应格式无效触发 `model_invalid_response`（`partial`）。
- **Run 2（浏览器，`cc4613a2e37e434cac62534cf47c50a6`）**：3 请求、12 SQL，完整覆盖两项指标总体与渠道拆解共 4 个任务；报告请求触及 512 输出 tokens 截断，随后唯一预留修复请求因冗余反馈超出 6144 B 线上限在本地钩子被拒（`partial`，未发出第 4 次网络请求）。
- **局部修复与 Run 3（`367c18f721c44428b1c4b861407cae26`）**：仅对 `report_truncated` 压缩修复提示（离线回放 6044 B → 5833 B，`test_v1_completion.py` 验证通过，全量回归 `380 passed, 11 skipped`）。修复后经同一 `ApplicationService.analyst` 入口执行 Run 3 一次完成（`completed / complete`）：3 请求、12 SQL、4 事实，`autonomous_model`，结果与独立 DuckDB 核算 100% 一致（购买用户 `3 → 1`，`web 2 → 0`、`partner 1 → 1`；购买转化率 `75% → 25%`，`web 100% → 0%`、`partner 50% → 50%`）。本轮费用估算 US\$0.005443536（P5 累计 555 请求、US\$0.182701680）。证据见 [Run 3 报告](../benchmarks/v1/live-final-run3.md) 与 [运行记录](../benchmarks/v1/live-final-run3.json)。

## 负责人最终验收批准与已知限制（2026-12-17）

项目负责人审阅真实 DeepSeek 复验（`6bbc1da`）及 SaaS 产品化界面全链路检查（`629b18d`）后，确认以下三项核心功能均已通过：
1. **自然语言商业分析**：真实 DeepSeek 理解业务问题、自主规划并调用工具执行受控 SQL，数值与独立 DuckDB/SQLite 核算完全一致。
2. **多指标分析需求覆盖**：确定性需求保留与计划补全解决必需指标遗漏问题，明确要求的指标（`payers`、`purchase_rate`）及其渠道跟进均完整覆盖。
3. **Agent 自主经营诊断与有证据策略报告**：依据中间结果自主追加拆解，生成含真实查询证据、Query ID、行动建议与监控指标的策略报告，明确区分数据事实、经营判断与待验证假设。

**正式验收结论**：批准 DataPilot 作为**本地单用户 V1.0 产品**正式交付，`P5-02` 及 `F2`、`F5`、`F6` 均标记为 `done`，正式任务完成度 **19/19**。

**已确认并接受的已知限制**：
- 最终成功的真实模型运行（Run 3）在浏览器子代理配额耗尽后通过与网页端一致的 `ApplicationService.analyst` 后端服务入口完成（浏览器内真实触发的 Run 1/Run 2 历史记录原样保留）。
- 未启动本机 ClickHouse 服务时，11 项 ClickHouse 集成测试按设计跳过（`380 passed, 11 skipped`；含本机 ClickHouse 的 `383/383` 全量通过记录保留于 F6）。
- 真实大模型输出仍存在偶发格式或长度波动的可能，系统通过受控契约、预算与证据校验门禁失败关闭（降级为 `partial` 而不输出伪造或未验证的完整报告）。
- 当前交付范围为本地单用户环境（同 UID 只读查询子进程，默认本地零外发；Docker 容器实际运行保持 `deferred`；仓库开源分发许可证待负责人后续指定）。
