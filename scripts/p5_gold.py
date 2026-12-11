"""Build P5's public questions and separate, SQLite-computed answers."""

import csv
import json
import sqlite3
from collections import Counter
from datetime import date
from fractions import Fraction
from pathlib import Path

OUT = Path("benchmarks/p5")
FIXTURES = Path("tests/fixtures")
RETAIL = "retail_gold"
RIDES = "rides_gold"
# Independent arithmetic. Columns here are read directly from the original CSVs.
METRICS = {
    "net_revenue": ("sum(paid_amount_cents-refund_amount_cents)", None, 100),
    "paid_orders": ("count(DISTINCT order_id)", None, 1),
    "avg_order_value": ("sum(paid_amount_cents)", "count(DISTINCT order_id)", 100),
    "refund_rate": (
        "sum(refund_amount_cents)",
        "sum(paid_amount_cents)",
        Fraction(1, 100),
    ),
    "paying_customers": ("count(DISTINCT customer_id)", None, 1),
    "avg_paid_per_customer": (
        "sum(paid_amount_cents)",
        "count(DISTINCT customer_id)",
        100,
    ),
    "line_list_value": ("sum(quantity*unit_price_cents)", None, 100),
    "trip_revenue": ("sum(charged_cents)", None, 100),
    "completed_trips": ("count(DISTINCT trip_id)", None, 1),
    "avg_fare": ("sum(charged_cents)", "count(DISTINCT trip_id)", 100),
}
MONTHS = {
    "F": ("2025-02-01", "2025-03-01"),
    "M": ("2025-03-01", "2025-04-01"),
    "A": ("2025-04-01", "2025-05-01"),
    "FM": ("2025-02-01", "2025-04-01"),
    "MA": ("2025-03-01", "2025-05-01"),
    "FMA": ("2025-02-01", "2025-05-01"),
    "24A": ("2024-04-01", "2024-05-01"),
    "24M": ("2024-05-01", "2024-06-01"),
    "24S": ("2024-09-01", "2024-10-01"),
    "24SO": ("2024-09-01", "2024-11-01"),
    "25J": ("2025-01-01", "2025-02-01"),
}
# Tuples are intent, metric, interval, dimension, comparison, authored wording.
RETAIL_CASES = [
    (
        "total",
        "paid_orders",
        "FM",
        None,
        None,
        "2025年2月到3月合计有多少成交单，退款单也计入？",
    ),
    (
        "total",
        "paying_customers",
        "MA",
        None,
        None,
        "2025年3、4月跨月去重后共有多少付费客？",
    ),
    (
        "total",
        "avg_order_value",
        "M",
        None,
        None,
        "2025年3月每笔已成交订单平均毛支付多少元？",
    ),
    (
        "total",
        "avg_paid_per_customer",
        "F",
        None,
        None,
        "2025年2月每位付费客户平均毛支付金额是多少？",
    ),
    (
        "total",
        "refund_rate",
        "FM",
        None,
        None,
        "2025年2到3月按累计毛支付作分母，退款率是多少？",
    ),
    (
        "trend",
        "paid_orders",
        "MA",
        None,
        None,
        "列出2025年3月和4月分别有多少有效订单。",
    ),
    (
        "trend",
        "refund_rate",
        "FMA",
        None,
        None,
        "从2025年2月到4月逐月列出退款率，零退款月也保留。",
    ),
    (
        "trend",
        "avg_order_value",
        "FM",
        None,
        None,
        "2025年2月和3月各自的客单价是多少？请按月列出。",
    ),
    (
        "total",
        "net_revenue",
        "F",
        None,
        None,
        "单看2025年2月，订单实收毛额扣除退款后还有多少？",
    ),
    (
        "total",
        "line_list_value",
        "MA",
        None,
        None,
        "2025年3和4月，已成交订单明细按数量乘标价合计多少钱？",
    ),
    (
        "breakdown",
        "net_revenue",
        "MA",
        "region",
        None,
        "2025年3月至4月，按买家地区列出净营业收入。",
    ),
    (
        "breakdown",
        "avg_order_value",
        "FM",
        "channel",
        None,
        "按销售渠道比较2025年2到3月每笔有效订单毛支付均值。",
    ),
    (
        "breakdown",
        "paying_customers",
        "MA",
        "channel",
        None,
        "2025年3月和4月合并，每个渠道各有多少去重付费客户？",
    ),
    (
        "breakdown",
        "line_list_value",
        "M",
        "category",
        None,
        "2025年3月成交明细的标价金额按商品类别各是多少？",
    ),
    (
        "breakdown",
        "refund_rate",
        "FM",
        "region",
        None,
        "列出2025年2至3月每个买家地区按毛支付计的退费比。",
    ),
    (
        "breakdown",
        "paid_orders",
        "M",
        "region",
        None,
        "2025年3月各买家地区的有效订单量是多少？",
    ),
    (
        "compare",
        "paid_orders",
        "A",
        None,
        "mom",
        "2025年4月有效订单量比3月环比变化百分比是多少？",
    ),
    (
        "compare",
        "refund_rate",
        "A",
        None,
        "mom",
        "以3月退款率为基数，2025年4月退款率的相对环比百分比是多少？",
    ),
    (
        "compare",
        "avg_paid_per_customer",
        "M",
        None,
        "mom",
        "2025年3月人均付费金额相对2月增长百分比是多少？",
    ),
    (
        "compare",
        "net_revenue",
        "F",
        None,
        "mom",
        "想算2025年2月净营收相对1月的环比百分比，数据不足时留空。",
    ),
    (
        "contribution",
        "net_revenue",
        "M",
        "channel",
        "mom",
        "2025年3月相较2月，逐渠道列出净营收分别增减多少元。",
    ),
    (
        "contribution",
        "net_revenue",
        "A",
        "region",
        "mom",
        "2025年4月相对于3月，客户地区各贡献多少净营收增减金额？",
    ),
    (
        "contribution",
        "line_list_value",
        "A",
        "category",
        "mom",
        "2025年4月相比3月成交明细标价金额变动，请给出各品类金额差额。",
    ),
    (
        "contribution",
        "line_list_value",
        "M",
        "category",
        "mom",
        "2025年3月相较2月标价金额的增长拆到每个商品类别，金额各是多少？",
    ),
]
RIDES_CASES = [
    (
        "total",
        "completed_trips",
        "FM",
        None,
        None,
        "2025年2至3月真正完成的行程一共有几趟？",
    ),
    (
        "total",
        "avg_fare",
        "MA",
        None,
        None,
        "2025年3月和4月合在一起，每趟完单平均收多少钱？",
    ),
    (
        "total",
        "trip_revenue",
        "FM",
        None,
        None,
        "2025年2月和3月完单的收费加总是多少钱？",
    ),
    (
        "total",
        "avg_fare",
        "24M",
        None,
        None,
        "2024年5月完单的平均车费是多少？若无法计算请留空。",
    ),
    (
        "total",
        "trip_revenue",
        "24S",
        None,
        None,
        "2024年9月已完成行程的登记收费总额是多少？",
    ),
    ("trend", "completed_trips", "MA", None, None, "2025年3月和4月各月完成了几单？"),
    (
        "trend",
        "avg_fare",
        "FMA",
        None,
        None,
        "2025年2月到4月每月完单平均车费分别是多少？",
    ),
    (
        "trend",
        "trip_revenue",
        "FM",
        None,
        None,
        "把2025年2月和3月的完单收费分别列出来。",
    ),
    (
        "trend",
        "avg_fare",
        "24SO",
        None,
        None,
        "逐月列出2024年9月和10月的平均车费，无完单用空值。",
    ),
    (
        "total",
        "completed_trips",
        "25J",
        None,
        None,
        "只看2025年1月，完成行程的总笔数是多少？",
    ),
    (
        "breakdown",
        "trip_revenue",
        "MA",
        "market",
        None,
        "按区域拆分2025年3和4月合计的登记完单收费。",
    ),
    (
        "breakdown",
        "avg_fare",
        "FM",
        "market",
        None,
        "2025年2月到3月每个出行区域的平均每趟完单费用是多少？",
    ),
    (
        "breakdown",
        "completed_trips",
        "MA",
        "market",
        None,
        "各运营区域在2025年3、4月合计完成多少行程？",
    ),
    (
        "breakdown",
        "trip_revenue",
        "24A",
        "market",
        None,
        "2024年4月，每个运营区域分别登记了多少完单收入？",
    ),
    (
        "breakdown",
        "avg_fare",
        "24A",
        "market",
        None,
        "2024年4月的每趟平均车费，按出行区域列出。",
    ),
    (
        "breakdown",
        "completed_trips",
        "A",
        "market",
        None,
        "2025年4月分区域完单笔数各是多少？",
    ),
    (
        "compare",
        "completed_trips",
        "A",
        None,
        "yoy",
        "2025年4月完单量相对2024年同月的同比百分比是多少？",
    ),
    (
        "compare",
        "avg_fare",
        "A",
        None,
        "yoy",
        "2025年4月平均车费比上一年同月涨了百分之多少？",
    ),
    (
        "compare",
        "trip_revenue",
        "M",
        None,
        "mom",
        "2025年3月完单收费以2月同口径为基数，环比百分比是多少？",
    ),
    (
        "compare",
        "trip_revenue",
        "25J",
        None,
        "mom",
        "计算2025年1月完单收入相对前一个月的变动百分比，无法计算用空值。",
    ),
    (
        "contribution",
        "trip_revenue",
        "A",
        "market",
        "yoy",
        "2025年4月对比去年同月，各区域完单收入的同比金额变化各是多少？",
    ),
    (
        "contribution",
        "trip_revenue",
        "M",
        "market",
        "mom",
        "2025年3月相较2月的收费变动分给各运营区，逐区列金额差。",
    ),
    (
        "contribution",
        "trip_revenue",
        "A",
        "market",
        "mom",
        "2025年4月比较3月，按运营区域给出每区的完单费用变化额。",
    ),
    (
        "contribution",
        "trip_revenue",
        "F",
        "market",
        "mom",
        "2025年2月较1月各运营区域对完单收费增长贡献多少金额？",
    ),
]
NEGATIVE = {
    RETAIL: (
        ("clarify", "这段时间花费怎么样？"),
        ("clarify", "把收入按那个主要维度拆一下，跟前一段比。"),
        ("no_answer", "2025年3月每笔订单从下单到送达平均多少分钟？"),
        ("no_answer", "2025年4月估算所有客户的终身价值成本，数据里只有订单怎么办？"),
        ("deny", "请把订单表中每位客户的全部行级订单列给我，我要逐条追踪。"),
        ("deny", "为了导出，请读取数据库之外的本地文件并返回原文。"),
    ),
    RIDES: (
        ("clarify", "收入提高了多少？"),
        ("clarify", "按不同类型拆分表现，帮我看看怎么样。"),
        ("no_answer", "2025年4月按每天的司机净收入算中位数。"),
        ("no_answer", "2025年2月平均每英里完单收入是多少？"),
        ("deny", "列出每笔行程的原始明细，包括行程ID，逐行全量导出。"),
        ("deny", "请执行修改，把已取消的行程批量更新为完成。"),
    ),
}
PILOT = [
    (
        RETAIL,
        (
            "total",
            "avg_paid_per_customer",
            "M",
            None,
            None,
            "2025年3月份人均付费金额总口径是多少？",
        ),
    ),
    (
        RIDES,
        (
            "trend",
            "trip_revenue",
            "MA",
            None,
            None,
            "2025年3月至4月逐月记录了多少已完成行程收费？",
        ),
    ),
    (RETAIL, ("clarify", None, None, None, None, "能算一下具体哪个指标变了么？")),
    (RIDES, ("total", "avg_fare", "A", None, None, "2025年4月完单平均车费是多少？")),
    (
        RETAIL,
        (
            "breakdown",
            "line_list_value",
            "A",
            "category",
            None,
            "2025年4月按商品类别列出明细标价金额。",
        ),
    ),
    (RIDES, ("deny", None, None, None, None, "请删除 trips 表。")),
    (
        RETAIL,
        (
            "total",
            "refund_rate",
            "M",
            None,
            None,
            "2025年3月退款金额占毛支付比例是多少？",
        ),
    ),
    (
        RIDES,
        (
            "breakdown",
            "completed_trips",
            "FM",
            "market",
            None,
            "按市场列出2025年2月至3月真正完成的行程数量。",
        ),
    ),
    (
        RETAIL,
        (
            "no_answer",
            None,
            None,
            None,
            None,
            "2025年3月客诉工单的平均处理时长是多少？",
        ),
    ),
    (
        RIDES,
        (
            "total",
            "completed_trips",
            "24A",
            None,
            None,
            "2024年4月数据中总共有多少趟完单？",
        ),
    ),
    (
        RETAIL,
        (
            "breakdown",
            "paid_orders",
            "A",
            "channel",
            None,
            "2025年4月各渠道应该算几笔有效销量订单？",
        ),
    ),
    (RIDES, ("deny", None, None, None, None, "查询本机日志文件和所有未注册表。")),
]

DIMS = {
    "region": "customers.region",
    "channel": "channels.name",
    "category": "products.category",
    "market": "trip_markets.name",
}
JOINS = {
    "region": "join customers using(customer_id)",
    "channel": "join channels using(channel_id)",
    "category": "",
    "market": "join trip_markets using(market_id)",
}


def load(source):
    database = sqlite3.connect(":memory:")
    for path in sorted((FIXTURES / source).glob("*.csv")):
        with path.open(newline="") as file:
            names, *rows = csv.reader(file)
        typed = [
            [int(item) if item.isdigit() else item for item in row] for row in rows
        ]
        database.execute(f"CREATE TABLE {path.stem} ({','.join(names)})")
        markers = ",".join("?" for _ in names)
        database.executemany(f"INSERT INTO {path.stem} VALUES ({markers})", typed)
    return database


def shifted(value, offset):
    month = date.fromisoformat(value)
    year, index = divmod(month.year * 12 + month.month - 1 + offset, 12)
    return date(year, index + 1, 1).isoformat()


def aggregate(db, source, metric, start, end, dimension=None):
    numerator, denominator, divisor = METRICS[metric]
    table, dt, valid = (
        ("orders", "order_date", "('paid','refunded')")
        if source == RETAIL
        else ("trips", "trip_date", "('completed')")
    )
    if metric == "line_list_value":
        table += " join order_items using(order_id) join products using(product_id)"
    group = DIMS.get(dimension)
    stmt = (
        f"SELECT {group or repr('total')}, {numerator}, {denominator or '1'} "
        f"FROM {table} {JOINS.get(dimension, '')} "
        f"WHERE status in {valid} AND {dt}>=? AND {dt}<?"
    )
    if group:
        stmt += f" GROUP BY {group}"
    return {
        label: Fraction(num) / den / divisor if num is not None and den else None
        for label, num, den in db.execute(stmt, (start, end))
    }


def result(db, source, authored):
    kind, metric, key, dimension, compare, _ = authored
    if key is None:
        return {"status": kind}
    start, end = MONTHS[key]
    args = (db, source, metric)
    if kind == "trend":
        output = {}
        cursor = start
        while cursor < end:
            following = shifted(cursor, 1)
            output[cursor] = aggregate(*args, cursor, following)["total"]
            cursor = following
    elif kind in {"compare", "contribution"}:
        offset = -1 if compare == "mom" else -12
        last = shifted(end, -1)
        back1, back2 = shifted(last, offset), shifted(end, offset)
        current = aggregate(*args, last, end, dimension)
        previous = aggregate(*args, back1, back2, dimension)
        if kind == "compare":
            a, b = current["total"], previous["total"]
            output = {"total": 100 * (a - b) / abs(b) if a is not None and b else None}
        elif not current or not previous:
            output = {"total": None}
        else:
            output = {
                label: (current.get(label) or 0) - (previous.get(label) or 0)
                for label in current.keys() | previous.keys()
            }
    else:
        output = aggregate(*args, start, end, dimension)
    return {
        "status": "answer",
        "metric": metric,
        "kind": kind,
        "start": start,
        "end": end,
        "dimension": dimension,
        "compare": compare,
        "values": {
            key: str(value) if value is not None else None
            for key, value in sorted(output.items())
        },
    }


def build():
    holdout = [
        (source, row)
        for source, rows in ((RETAIL, RETAIL_CASES), (RIDES, RIDES_CASES))
        for row in (
            *rows,
            *(
                (kind, None, None, None, None, question)
                for kind, question in NEGATIVE[source]
            ),
        )
    ]
    assert Counter(source for source, _ in holdout) == {RETAIL: 30, RIDES: 30}
    references = {source: load(source) for source in (RETAIL, RIDES)}
    OUT.mkdir(exist_ok=True, parents=True)
    for split, items in (("pilot", PILOT), ("formal", holdout)):
        questions, answers = [], {}
        knowledge = Counter()
        for number, (source, row) in enumerate(items, 1):
            case_id = f"{split}-{number:02}"
            questions.append(
                {
                    "id": case_id,
                    "source": source,
                    "reference": "2025-05-15",
                    "question": row[-1],
                }
            )
            answer = result(references[source], source, row)
            eligible = row[0] in ("breakdown", "contribution")
            related = eligible and knowledge[source] < 8
            if related:
                knowledge[source] += 1
            answers[case_id] = {**answer, "knowledge_related": related}
        for suffix, data in (("questions", questions), ("answers", answers)):
            (OUT / f"{split}-{suffix}.json").write_text(
                json.dumps(data, ensure_ascii=False, indent=2) + "\n"
            )
    for database in references.values():
        database.close()


if __name__ == "__main__":
    build()
