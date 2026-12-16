# DataPilot V1.0 技术交付候选版

2026-12-16，P5-02 review，正式验收 18/19。F2、F5、F6 技术交付记录如下，保留负责人最终验收。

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
