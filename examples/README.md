# DataPilot Public Sample Dataset (`ecommerce_orders_sample.csv`)

`ecommerce_orders_sample.csv` is a compact, 100% synthetic e-commerce order dataset (**180 rows**, `2025-01-03` to `2025-04-29`) bundled with DataPilot so new users can immediately test CSV upload, schema & quality inspection, metric recommendation, natural-language analytics, interactive BI dashboards, and strategy report generation without downloading large external datasets or configuring an API key.

## Schema Overview

| Column | Type | Business Meaning |
| --- | --- | --- |
| `order_id` | Integer | Unique order identifier (`1001` – `1180`) |
| `order_date` | Date (`YYYY-MM-DD`) | Order creation date (`2025-01-03` – `2025-04-29`) |
| `customer_id` | String | Synthetic customer identifier (`CUST-001` – `CUST-056`) |
| `channel` | String | Acquisition channel (`web`, `app`, `partner`, `social`) |
| `region` | String | Geographic region (`East`, `North`, `South`, `West`) |
| `category` | String | Product category (`Electronics`, `Home`, `Apparel`, `Stationery`) |
| `status` | String | Fulfillment status (`paid`, `refunded`, `cancelled`) |
| `paid_amount_cents` | Integer | Paid order amount in integer cents (`100` cents = `1.00` currency unit) |
| `refund_amount_cents` | Integer | Refunded amount in integer cents |

## Quick Walkthrough (Zero SQL Required)

1. Start DataPilot with `./start.sh` and open `http://127.0.0.1:8501`.
2. Navigate to **🚀 Quick Start · 快速接入** in the left sidebar.
3. Upload `examples/ecommerce_orders_sample.csv` and set dataset label/ID to `ecommerce_sample`.
4. Review the automated column type detection and full-table quality check (`180` rows, `0` missing cells, `2025-01-03 ~ 2025-04-29`), optionally enter business context `"跨境电商多渠道订单履约与退款经营分析"`, and publish the read-only DuckDB snapshot.
5. Review the recommended metrics (`ecommerce_sample_count`, `distinct_order_id`, `distinct_customer_id`, `sum_paid_amount_cents`, `avg_paid_amount_cents`, `sum_refund_amount_cents`, `avg_refund_amount_cents`) and click **Validate & Batch Publish**.
6. Click **Enter AI Analyst Workbench** and try the sample questions below.

## Sample Business Questions

Once the recommended metrics are published on `ecommerce_sample`, try asking in **💬 AI Analyst** (or **💡 Strategy Advisor**):

- **Multi-Metric Overview & Breakdown (Chinese)**:
  ```text
  请同时分析ecommerce_sample记录数、paid_amount_cents合计和refund_amount_cents合计的趋势变化与channel构成，并给出经营策略建议
  ```
- **Customer & Payment Volume Trend**:
  ```text
  分析customer_id去重数和paid_amount_cents合计的时间趋势与region拆解
  ```
- **Interactive BI Dashboard Filter (`Dashboard Studio`)**:
  - Generate the default dashboard for `ecommerce_sample`, save it as `ecommerce_exec_board`, and test SQL recomputation with dimension filters such as:
    - `ecommerce_sample.status=paid`
    - `ecommerce_sample.channel=web`
    - `ecommerce_sample.region=East`
