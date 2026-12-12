"""High-confidence calendar and vocabulary facts for the R1 analytical planner."""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta

from datapilot.semantic.analytics import shift_month
from datapilot.semantic.registry import MetricRegistry, Window

# Generic business vocabulary. Metric and dimension IDs are resolved in the source registry.
_ALIASES = {
    "net_revenue": ("净营业收入", "净销售额", "实收减退款", "扣除退款后", "扣退款"),
    "paid_orders": ("有效订单", "成交订单量", "成交单数", "成交单", "有效单数"),
    "avg_order_value": (
        "AOV",
        "平均客单",
        "每笔有效订单",
        "每笔已成交订单",
        "每单毛支付",
    ),
    "refund_rate": ("退费比", "退款比例", "退款金额占毛支付", "退款占毛支付"),
    "paying_customers": ("付费客", "付费客户", "去重付款人数", "付款买家"),
    "avg_paid_per_customer": ("ARPPU", "人均付费", "每位付费客户平均", "每位付费买家"),
    "line_list_value": ("明细标价", "标价金额", "数量乘标价", "数量乘单价"),
    "trip_revenue": (
        "完单收费",
        "行程收费",
        "出行收入",
        "登记收费",
        "收费总额",
        "完单收入",
        "完单费用变化额",
    ),
    "completed_trips": (
        "完单笔数",
        "完单数量",
        "完成行程数",
        "几趟完成行程",
        "多少趟完成行程",
        "完成了几单",
        "完成几趟",
        "已完成行程数",
    ),
    "avg_fare": ("每程均价", "每趟完单平均", "每趟平均车费", "平均每趟", "单程均价"),
}
_DIMENSIONS = {
    "channel": ("销售渠道", "渠道"),
    "region": ("买家地区", "客户地区", "地区"),
    "category": ("商品类别", "品类"),
    "market": ("出行区域", "运营区域", "运营区", "市场", "区域"),
}
_MONTH = re.compile(
    r"(?:(?P<year>20\d{2})年\s*)?(?<!\d)(?P<month>1[0-2]|0?[1-9])\s*月(?!份?\s*后)"
)
_ISO_MONTH = re.compile(r"(?P<year>20\d{2})-(?P<month>0[1-9]|1[0-2])(?!-\d|\d)")
_DAY = re.compile(
    r"(?P<year>20\d{2})(?:-|年)(?P<month>\d{1,2})(?:-|月)(?P<day>\d{1,2})(?:日|号)?"
)
_COMPARE = re.compile(
    r"相较|相对|相比|对比|(?<!例)比(?=\s*(?:20\d{2}年|\d{1,2}月|上|去|前))|较(?=\s*(?:20\d{2}年|\d{1,2}月|上|去|前))|同比|环比|为基数|与上月|与去年"
)
_SAFE_DENIAL = re.compile(
    r"全量导出|导出.{0,8}(?:明细|原始|全部)|原始.{0,5}明细|逐行|逐条追踪|"
    r"(?:删掉|删除|修改|更新|写入|改为完成).{0,15}(?:表|数据|行程|记录)|"
    r"(?:读取|查询).{0,8}(?:本机|文件|未注册表)|清空.{0,8}(?:表|库|记录)"
)
_GROUP = re.compile(
    r"按|每(?:个|种)|各(?:个|个业务)?|逐|分组|分渠道|分地区|分区域|分品类|分市场"
)
_TREND = re.compile(
    r"按月|逐月|每月|各月|两月分别|分别列出|各自|月度走势|月度趋势|分别.{0,8}(?:多少|有几|是多少)"
)
_DELTA = re.compile(
    r"贡献|差额|各增减|逐.{0,8}增减|变化额|变化.{0,4}金额|金额.{0,4}变化|变动.{0,5}金额|每区.{0,5}差"
)
_NUMBERS = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6}


@dataclass(frozen=True)
class Facts:
    metric: str | None = None
    dimension: str | None = None
    kind: str | None = None
    target: Window | None = None
    compare: str | None = None
    explicit_baseline: Window | None = None
    clarify: str | None = None
    denied: bool = False


def month_window(month):
    return Window(start=month, end=shift_month(month, 1))


def _mentions(question, reference):
    # Expand concise lists such as 2025年3、4月 while retaining their source order.
    text = re.sub(r"(\d{1,2})([、和至到])(?=\s*\d{1,2}月)", r"\1月\2", question)
    matches = sorted(
        [*_MONTH.finditer(text), *_ISO_MONTH.finditer(text)],
        key=lambda match: match.start(),
    )
    explicit = {int(match["year"]) for match in matches if match["year"]}
    inherited = next(iter(explicit)) if len(explicit) == 1 else reference.year
    dates = []
    for match in matches:
        if match["year"]:
            inherited = int(match["year"])
        dates.append(
            (match.start(), match.end(), date(inherited, int(match["month"]), 1))
        )
    return text, dates


def _custom_window(text):
    matches = list(_DAY.finditer(text))
    if len(matches) != 2 or not re.search(
        r"到|至|—|至于|~|～", text[matches[0].end() : matches[1].start()]
    ):
        return None
    try:
        start, end = [
            date(int(m["year"]), int(m["month"]), int(m["day"])) for m in matches
        ]
        if not re.search(r"不含|不包含|exclusive", text, re.I):
            end += timedelta(days=1)
        return Window(start=start, end=end)
    except ValueError:
        return None


def _calendar(question, reference, comparing):
    # Reference-date annotations provide an anchor, never a requested month.
    question = re.sub(
        r"(?:基准日|参考日|reference date)(?:为|是|为：|:|：|\s)*20\d{2}(?:年\d{1,2}月\d{1,2}日?|-\d{2}-\d{2})",
        "",
        question,
        flags=re.I,
    )
    exact = _custom_window(question)
    if exact is not None:
        if comparing and (
            exact.start.day != 1 or exact.end != shift_month(exact.start, 1)
        ):
            return None, None, None, "custom_comparison_requires_clarification"
        # Explicit daily bounds override any month mentions inside them.
        mode = (
            "yoy"
            if re.search(r"同比|去年同|上年同", question)
            else "mom"
            if "环比" in question
            else None
        )
        return exact, mode, None, None
    if re.search(r"本月|当前自然月", question):
        if reference.day == 1:
            return None, None, None, "no_elapsed_current_month"
        return Window(start=reference.replace(day=1), end=reference), None, None, None
    if re.search(r"最近\s*30\s*天", question):
        return (
            Window(start=reference - timedelta(days=30), end=reference),
            None,
            None,
            None,
        )
    text, dates = _mentions(question, reference)
    anchor = reference.replace(day=1)
    mode = (
        "yoy"
        if re.search(r"同比|去年同|上年同", text)
        else "mom"
        if re.search(r"环比|上个月|上月|前一月", text)
        else None
    )
    if comparing:
        if len(dates) == 2 and dates[0][2] != dates[1][2]:
            first, second = dates
            before = text[: first[0]]
            between = text[first[1] : second[0]]
            reverse = bool(re.search(r"以\s*(?:在\s*)?$", before) and "基数" in between)
            # Distinguish an explicit baseline reference from an ordinary month range.
            if (
                reverse
                or re.search(r"相较|相对|相比|对比|较|比", between)
                or (mode and not re.search(r"各自|分别|逐月", text))
            ):
                target, base = (
                    (second[2], first[2]) if reverse else (first[2], second[2])
                )
                difference = (target.year - base.year) * 12 + target.month - base.month
                inferred = {1: "mom", 12: "yoy"}.get(difference)
                if inferred is None or (mode and mode != inferred):
                    return None, None, None, "comparison_basis_conflict"
                return month_window(target), inferred, month_window(base), None
        if len(dates) == 1 and mode:
            return month_window(dates[0][2]), mode, None, None
        if (
            not dates
            and mode
            and re.search(r"最近一个完整月|最近一完整月|上个完整月", text)
        ):
            return month_window(shift_month(anchor, -1)), mode, None, None
        return None, mode, None, None
    months = sorted({item[2] for item in dates})
    if len(months) == 1:
        return month_window(months[0]), None, None, None
    if len(months) >= 2:
        first, last = months[0], months[-1]
        delta = (last.year - first.year) * 12 + last.month - first.month
        before, between = dates[0][1], dates[-1][0]
        if delta + 1 == len(months) or re.search(r"至|到|—|~|～", text[before:between]):
            return Window(start=first, end=shift_month(last, 1)), None, None, None
        return None, None, None, "disjoint_months"
    relative = re.search(
        r"(?:最近|过去|近)([1-9]|1[0-9]|2[0-4]|[一两二三四五六])个?完整月", text
    )
    if relative:
        value = relative[1]
        count = int(value) if value.isdigit() else _NUMBERS[value]
        return Window(start=shift_month(anchor, -count), end=anchor), None, None, None
    if re.search(r"上(?:一个|个)?(?:完整)?月", text):
        return month_window(shift_month(anchor, -1)), None, None, None
    return None, None, None, None


def _metric(text, registry):
    found = []
    for code, definition in registry.metrics.items():
        for alias in (definition.label, code, *_ALIASES.get(code, ())):
            alias = alias.casefold()
            for hit in re.finditer(re.escape(alias), text):
                found.append((hit.start(), hit.end(), code))
    # Nested matches such as “付费客” inside “每位付费客户平均” are not a second request.
    unique = {
        code
        for start, end, code in found
        if not any(
            other != code
            and outer_start <= start
            and end <= outer_end
            and outer_end - outer_start > end - start
            for outer_start, outer_end, other in found
        )
    }
    return next(iter(unique)) if len(unique) == 1 else None


def resolve_facts(question, reference: date, registry: MetricRegistry) -> Facts:
    text = unicodedata.normalize("NFKC", question).casefold()
    if _SAFE_DENIAL.search(text):
        return Facts(denied=True)
    # Equal display labels may represent different registered definitions.
    labels = [m.label.casefold() for m in registry.metrics.values()]
    if any(label in text and labels.count(label) > 1 for label in labels):
        return Facts(clarify="ambiguous_metric")
    # Labels from authorization data are authoritative and scoped to this source.
    metric = _metric(text, registry)
    dimensions = {
        code
        for code, definition in registry.dimensions.items()
        if any(
            alias in text for alias in (definition.label, *_DIMENSIONS.get(code, ()))
        )
    }
    dimension = (
        next(iter(dimensions)) if len(dimensions) == 1 and _GROUP.search(text) else None
    )
    comparing = bool(_COMPARE.search(text))
    target, mode, baseline, concern = _calendar(text, reference, comparing)
    if comparing:
        kind = (
            ("contribution" if _DELTA.search(text) else None)
            if dimension
            else "compare"
        )
    elif dimension:
        kind = "breakdown"
    elif _TREND.search(text) or re.search(r"每个完整月.*一行", text):
        kind = "trend"
    elif metric and target and not dimensions:
        kind = "total"
    else:
        kind = None
    if target is None and not concern:
        concern = "ambiguous_period"
    if comparing and mode is None and baseline is None:
        concern = "ambiguous_comparison"
    return Facts(metric, dimension, kind, target, mode, baseline, concern)
