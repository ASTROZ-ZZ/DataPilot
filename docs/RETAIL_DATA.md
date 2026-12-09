# P1-01 零售合成数据

| 数据源 | 内容 | 用途 |
|---|---|---|
| `retail_gold` | 手写的 5 张 CSV 小表和手算 `expected.json`，保存在 `tests/fixtures/retail_gold/` | 独立复核退款、时间边界、渠道差额和 JOIN 扇出 |
| `demo_retail` | 固定种子生成的 5 张 CSV 或 Parquet 表及 `manifest.json`，默认输出到 `data/generated/` | 复现规模可调的输入，供后续可信数据导入和查询测试 |

两套数据均为合成数据。金标与生成器独立维护，金标测试只用 Python 标准库 SQLite 和精确分数。

## 运行与配置

```bash
uv sync --locked
uv run python -m datapilot.data.retail --seed 42 --orders 128 --customers 24 \
  --start-date 2025-01-01 --end-date 2025-05-15 --as-of 2025-05-15 \
  --format both --output data/generated/retail-demo
uv run pytest tests/test_retail_gold.py tests/test_retail_generator.py
```

`--orders` 指订单行数，允许为 0。`--customers` 须为正整数。`--format` 可选 `csv`、`parquet` 或 `both`。输出目录须为新目录，建议放在 Git 忽略的 `data/` 或仓库之外。只将存在 `manifest.json` 的目录视为生成完成。首次同步依赖后，生成和测试可离线运行。

日期使用 ISO 年月日和演示时区 UTC。订单在 `[start-date, end-date)` 内，`end-date` 不晚于分析参考日。完整月采用半开区间，整月要落在数据源配置区间内，结束边界不得晚于参考日所在月的第一天。示例参考日为 2025-05-15，最近三个完整月是 `[2025-02-01, 2025-05-01)`，五月记录保留供边界测试。

1 万和 10 万订单的可选运行配置如下，本轮只实际跑了小规模验证。所有规模均使用相同生成入口。

```bash
uv run python -m datapilot.data.retail --seed 42 --orders 10000 --customers 1000 \
  --format parquet --output data/generated/retail-10k
uv run python -m datapilot.data.retail --seed 42 --orders 100000 --customers 10000 \
  --format parquet --output data/generated/retail-100k
```

## 表和关系

| 表 | 一行的含义 | 字段与真实文件类型 | 键 |
|---|---|---|---|
| `customers` | 一位合成客户 | `customer_id` int64、`signup_date` date32、`region` string | PK `customer_id` |
| `channels` | 一个销售渠道 | `channel_id` int64、`name` string | PK `channel_id` |
| `products` | 一个合成商品 | `product_id` int64、`name` string、`category` string | PK `product_id` |
| `orders` | 一笔订单 | `order_id` int64、`customer_id` int64、`channel_id` int64、`order_date` date32、`status` string、`paid_amount_cents` int64、`refund_amount_cents` int64 | PK `order_id`，FK `customer_id` 与 `channel_id` |
| `order_items` | 订单中的一条明细 | `order_id` int64、`line_id` int64、`product_id` int64、`quantity` int64、`unit_price_cents` int64 | 复合 PK `(order_id, line_id)`，FK `order_id` 与 `product_id` |

```mermaid
erDiagram
    CUSTOMERS ||--o{ ORDERS : customer_id
    CHANNELS ||--o{ ORDERS : channel_id
    ORDERS ||--|{ ORDER_ITEMS : order_id
    PRODUCTS ||--o{ ORDER_ITEMS : product_id
```

生成字段均为非空。Parquet 保存字段类型，CSV 的日期和数字以文本表示，读入时使用 manifest 声明的类型。键是数据契约，由测试验证；后续 DuckDB 导入及建表由 P1-02 负责。`products` 是通过现有 `product_id` 关联的合成维表。金额统一按 CNY 分保存。订单发生在客户注册当日或之后。每笔订单生成 1–3 条明细。有效订单的实付等于明细数量乘单价的总和，退款金额不能超过实付，未支付和取消订单的实付与退款均为零。

## 可独立复核的金标

| 期间 | 有效订单 | 去重付费用户 | 净营收 |
|---|---:|---:|---:|
| 2025 年 2–4 月 | 6 | 3 | 380 元 |
| 2025 年 3 月 | 3 | 3 | 140 元 |
| 2025 年 4 月 | 2 | 2 | 140 元 |

2–4 月各有效订单净额为 10,000、8,000、6,000、0、9,000、5,000 分，另有 5 月的 20,000 分订单已被日期范围排除。同期支付总额 44,000 分，退款 6,000 分，金额退款率为 3/22，客单价为 22,000/3 分。以支付总额为分子时，人均付费金额候选值为 44,000/3 分。3 月到 4 月，online 贡献 −30 元、store 贡献 −60 元、partner 贡献 +90 元，合计等于总体 0 元变化。3 月 3 日无订单，2 月 20 日只有取消订单，两者的有效订单数均为 0，合计与比率均预期为 null。

直接连接 `orders` 与 `order_items` 再求订单净额，前述期间会因两笔多明细订单多算 180 元。独立 SQL 同时验证了错误结果 560 元和按订单粒度配合 `EXISTS` 得到的 380 元。

本轮金标按订单日期归属退款。正式退款归属、人均付费金额分子和空结果展示规则留待 P2-01 确认。退款发生期分析需要新增退款事件来源，目前订单表只保存订单汇总退款金额。

## 代码职责和复现边界

- `retail.main` 解析命令行和日期，`RetailConfig` 校验取值，`generate_retail` 建立来源元数据。
- `_retail_batches` 用每次运行独立的随机数生成器先生成维表，再按订单批次生成事实。明细按固定顺序生成，订单金额由明细计算。同一锁定环境、版本、种子和配置可重复生成业务记录。
- `schema.RETAIL_TABLES` 声明 Arrow 类型、主外键和行粒度。`export.write_retail_dataset` 用同一批 RecordBatch 按所选格式写出，发布行数、实际订单日期最小值和最大值、相对路径、字节数与 SHA-256。
- 大规模输出采用分批写，生成阶段仍保留客户注册日索引。Parquet 按列存储并用 Snappy 压缩，读取少量列或满足过滤条件的行组时可以避免部分扫描。小样本包含文件和行组元数据，实测文件大小仅用于核对本次产物。
