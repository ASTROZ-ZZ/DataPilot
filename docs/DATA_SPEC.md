# 数据与指标规范

## 数据集策略
- MVP：固定种子生成小型商业数据（customers、orders、order_items、channels），可人为植入异动；金标由独立 SQL/手算生成。
- 核心扩展：TPC-DS（https://www.tpc.org/tpcds/），从小 scale factor 开始；核实生成工具及条款。为模拟决策支持数据，不是真实企业交易；不把自定义测试称官方 TPC-DS 成绩。
- 第二业务使用手工出行金标。后续真实性验证可参考 NYC TLC https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page ，按年月下载 Parquet，字段随版本可能变化；核实数据字典。真实行程记录不是企业财务净收入。
- X5 / 淘宝 UserBehavior 可选回归测试，不作为主体。未经授权不发送原始业务数据到模型 API。

## MVP schema（设计契约）
customers(customer_id PK, signup_date, region)；channels(channel_id PK, name)；orders(order_id PK, customer_id FK, channel_id FK, order_date, status, paid_amount_cents, refund_amount_cents)；order_items(order_id FK, line_id, product_id, quantity, unit_price_cents；复合主键 order_id,line_id)。一行 orders 对应一笔订单；不得连接明细后重复累加订单金额。金额使用整数分；日期按数据源明确时区，默认演示 UTC，区间左闭右开。

P1-01 的零售源补充商品查找维表 `products(product_id PK, name, category)`，由核心表现有的 `order_items.product_id` 关联。核心四表的列和粒度保持原定义。商品类别用于明细标价金额（数量乘以单位标价）。订单净营收按订单粒度计算，未定义订单收入向商品明细的分摊。实际字段类型与关系见 [零售数据使用说明](RETAIL_DATA.md)。

## 首批商业指标与验收

P2-01 验收以下六项。表中沿用已有零售演示口径。支付总额 `gross_paid` 保留为派生计算输入，取有效订单的 `SUM(paid_amount_cents) / 100`。

| ID | 指标 | 计算定义与约束 |
|---|---|---|
| net_revenue | 净营收 | 有效订单的 `SUM(paid_amount_cents - refund_amount_cents) / 100`。MVP 按订单日期归属退款，当前数据不含独立退款时间 |
| paid_orders | 有效订单量 | 按 `order_id` 去重，状态为 `paid` 或 `refunded`，包含全退订单 |
| avg_order_value | 客单价 | `gross_paid / paid_orders`，分母为零返回 null，聚合后计算 |
| refund_rate | 退款率 | 有效订单退款金额除以支付金额，分母为零返回 null，聚合后计算 |
| paying_customers | 付费用户数 | 有效订单按 `customer_id` 去重，跨分组汇总须重新去重 |
| avg_paid_per_customer | 人均付费金额 | MVP 使用 `gross_paid / paying_customers`，分母为零返回 null。支付分子包含后续退款前毛额 |

可按 order_date、channel、customer region 分组，拒绝未声明的明细维度。退款金额非负且不超过支付。P1-01 为固定种子样本明确参考日和边界输入，P2-01/02 确认每个指标的粒度、空结果的 null/0 行为、退款归属、完整统计周期和基期，并建立独立金标以验收 JOIN 扇出、去重和零分母。同比/环比使用完整可比周期，基期为零时显示不可计算。

P1-01 演示的分析参考日是 2025-05-15（UTC）。完整月的结束边界不得晚于参考日所在月的第一天，且整个月应被所配置的来源区间覆盖。演示最近三个完整月为 `[2025-02-01, 2025-05-01)`，保留五月订单以复核排除未结束月份的行为。演示用例对空组保留计数 0、SUM 和比率 null，P2 保留这一展示规则。

## 指标注册

[零售指标定义](../src/datapilot/semantic/retail_gold.toml) 使用 TOML 声明事实粒度、日期、状态、维度、指标版本、金额单位及聚合运算。Pydantic 校验结构，编译器核对引擎允许的字段类型及真实 PK/FK。查询计划只接受注册指标、维度、日期和过滤值。比率保留整数分子与分母，使用精确有理数计算。支付用户与比率必须在所需粒度重新聚合。

## 合成出行数据

`rides_gold` 是小型手工出行金标。每笔行程一行，`trip_id` 为主键，`market_id` 关联出行市场维表。完单按 UTC 行程日期和 `completed` 状态计入。行程收入取收费分之和，币种 USD；平均车费按完单数除，零分母返回 null。收入表示所记录的行程收费，不代表平台净收入。合成覆盖区域为 `[2024-04-01, 2025-05-15)`，参考日 `2025-05-15`。覆盖期内无匹配数据保留空值或计数 0。

[独立金标](../tests/fixtures/rides_gold/expected.json) · [出行指标定义](../src/datapilot/semantic/rides_gold.toml)

## 大数据生成与权限
从 10 万行开始，根据实测资源消耗决定是否继续 100 万和 1,000 万行，1 亿行可选。生成采用分批写 Parquet。记录 seed、行数、文件大小、schema、生成版本及校验摘要。大规模下载或生成前确认磁盘和内存预算，保留无法扩大规模的原因。默认只展示聚合数据，原始数据目录不提交 Git。

P3-01 规模按零售 `orders` 行数定义，明细由固定种子生成。月分区只拆分订单事实，保持 P2 的订单粒度、外键及日期口径。[实际表行数和字节数](P3_STORAGE.md)

P4.5-02 将 NYC TLC 2025 年 1 月实际抽样登记为独立的 `nyc_taxi_yellow_sample`，采用接客日期、文件内记录定位和整数分金额。其统计单位为通过质量条件的样本记录。计价器车费与乘客记录收费分别验证，样本字段不足以计算平台净收入。合成出行数据的原有口径保持不变。[实际采样与对账](NYC_TAXI.md)
