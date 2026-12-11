# NYC TLC 公开出行样本

候选数据来自纽约市出租车与豪华轿车委员会的 Yellow Taxi Trip Records。官方开放数据政策要求保留出处、版本及修改记录，公开数据可能被修订，且机构不保证完整性、准确性或适用性。全月 2025 年 1 月 Parquet 据第三方下载记录约 59 MB，本次批准范围为官方开放数据 API 的同月子集，最多 10,000 行及 10 MiB。采用归档响应和内容摘要来复核动态源。[官方数据目录](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page) · [2025 Yellow Taxi 官方数据集](https://data.cityofnewyork.us/Transportation/2025-Yellow-Taxi-Trip-Data/irx2-vgm4) · [开放数据政策](https://cityofnewyork.github.io/opendatatsm/publicpolicies.html) · [NYC.gov 使用条款](https://www.nyc.gov/main/terms-of-use) · [整月体积参考](https://builder.aws.com/content/3MLs3Z5jhQBK5J6D26GISuRUxOl/34-million-nyc-taxi-trips-zero-servers-building-an-iceberg-lakehouse-on-aws)

| 发布字段 | 物化字段 | 类型 |
|---|---|---|
| 接客日期，API 日期降精度 | pickup_date | DATE，纽约当地日历日期 |
| fare_amount | fare_cents | BIGINT，USD 分 |
| total_amount | total_cents | BIGINT，USD 分 |
| API 返回顺序内的本地序号 | sample_row | BIGINT，本地样本主键 |

数据源 `nyc_taxi_yellow_sample` 使用独立的已授权查询注册对象，本地样本与两个合成金标分离。使用固定的 JSON 字段投影，拒绝额外字段，核对日期半开窗口、字段缺失、金额有限性、分位精度、范围和符号。排除原因计数并保留原始响应供本机复核。API 顺序截取可能偏向部分日期或车辆报告顺序，不能外推到纽约全月。缺少发布行的稳定业务主键，不能断言业务行去重，注册表主键只表示这个样本的本地记录身份。

独立指标为有效样本记录数、计价器车费合计和已记录乘客收费合计。按官方定义，现金小费未进入总额，已记录收费不能用于推定平台净收入。样本汇总通过受控 DuckDB 执行并用独立 SQLite 聚合核对。未向模型提供原始样本。[官方黄色出租车数据字典](https://www.nyc.gov/assets/tlc/downloads/pdf/data_dictionary_trip_records_yellow.pdf)

```bash
mkdir -p data/public-nyc
uv run python -m datapilot.data.nyc_taxi --fetch-approved \
  --sample data/public-nyc/yellow-2025-01-sample.json \
  --output data/public-nyc/verification.json
```

复核保留的样本时省略 `--fetch-approved`。网络下载由显式 CLI 完成，受控 SQL 查询只访问物化数据库。

## 本轮实际验证

用户批准了 10,000 行和 10 MiB 限额。Python HTTPS 初次请求在本机 TLS 证书链校验失败，系统 HTTPS 客户端验证后，NYC Open Data 行级 API 返回 HTTP 403。随后从 TLC 官方分发地址读取 65,536 B 的文件尾并解析 Parquet 元数据。原文件为 59,158,238 B，四个行组分别包含 1,048,576、1,048,576、1,048,576 和 329,498 条记录。按完整行组读取会超过行数授权，因此停止在元数据核验。实际导入的真实数据行数为 0，真实样本业务汇总未验证。两个合成构造样本测试通过，覆盖日期和负金额排除、SQLite 对账、真实 DuckDB 查询证据和超范围字段拒绝。后续可从可访问的官方 API 保存已获批准的有界投影，再通过本地命令复验。

## P4.5-02 真实数据验收 · 2026-12-11

获得扩大范围授权后，从 TLC 官方发布地址一次下载 59,158,238 B（HTTP 200），与核验的长度和 ETag 一致。本地 SHA-256 为 `9af277e4c0d3f9deb30644da822981e1e7df6af58313170fd3aa8a474485488a`。使用 PyArrow 只扫描三列，固定种子 42 做蓄水池抽样。两次独立执行生成一致的选择、质量统计和日期分布，最终保留单份 100,000 行样本。抽样进程测得 RSS 高水位 124,076,032 B（约 118.3 MiB）。[官方月度文件](https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_2025-01.parquet)

| 质量项目 | 实际行数 |
|---|---:|
| 全文件扫描 | 3,475,226 |
| 符合条件的抽样总体 | 3,330,764 |
| 排除总数 | 144,462 |
| 负金额 | 144,439 |
| 窗口外 | 22 |
| 金额超范围 | 1 |
| 缺日期、缺金额、非有限金额、精度异常 | 各 0 |
| 金额为零且保留在合格总体 | 1,109 |

进入抽样前，只要 `fare_amount` 或 `total_amount` 任一有限金额小于零，就排除该行，影响 144,439 条源记录。零金额符合其余条件时保留。数据缺少能为这些负金额归因的凭据，因此不能确定它们是冲正、退款还是其他调整，也不能从样本估算其规模或冲减影响。样本仅描述符合筛选规则的入样记录，金额不得解释为整月总体统计或平台净收入。

样本 SHA-256 为 `f7df27793d7b8ce674dc0fab3d2760daea66d02954118315f9f2fc5e535a6bfe`。SQLite、DuckDB 与 ClickHouse 的全样本及 31 个接客日分组逐项一致。样本计价器车费 **1,798,022.16 USD**，记录收费 **2,674,436.25 USD**，平均记录收费 **26.74 USD**。结果不外推至总体。快照标识为 `5af1b522037eb4d4d0ec97be3434b3eca86f6bc8ac2d2e5432d2006521e4fe89`。全样本 DuckDB Query ID `a2ff6aa84b284b8e94f77336b65f5e2d`，ClickHouse Query ID `ea93cd5db8344645b55a265f397ef25a`；两边写入验证均在执行前拒绝。

本机忽略目录 `data/public-nyc/p45/` 保留原件、下载记录、样本、manifest、DuckDB 库、逐日对账 JSON 和 Markdown 分析。原始数据没有发给模型。ClickHouse 验证只清理本次创建的临时样本数据库，并停止本轮回环服务。复验入口为 `python -m datapilot.data.nyc_parquet sample` 和 `python -m datapilot.data.nyc_parquet verify`。复验时使用新的本地输出目录，以已保存的 `download.json` 和原件为输入，下载无需重复。双引擎验证需已启动的回环实例以及 `--clickhouse-instance`。

负责人通过报告级验收，P4.5-02 标记为 `done`。复核了交付提交 `3c9f689`、原件与样本各自 SHA-256、manifest、分析报告以及双引擎总计和逐日证据。复核直接使用本地留存，下载及重新抽样各 0 次。
