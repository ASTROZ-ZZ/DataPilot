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
