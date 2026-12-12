"""Budgeted analytic operators over local published metrics and event mappings."""

from datetime import timedelta
from fractions import Fraction
from typing import Literal

from pydantic import Field, model_validator

from datapilot.engine import DuckDBEngine
from datapilot.semantic.analytics import shift_month
from datapilot.semantic.registry import Definition, Identifier
from datapilot.studio.metrics import (
    Compiler,
    evaluate_value,
    literal,
    read_metric,
    verified_query,
)
from datapilot.studio.specs import (
    FieldRef,
    Filter,
    Key,
    SourceId,
    StudioError,
    Text,
    WindowSpec,
)


class EventSpec(Definition):
    fact: Identifier
    entity: FieldRef
    time: FieldRef | None = None
    event: FieldRef | None = None
    steps: tuple[Text, ...] = Field(default=(), max_length=4)
    stage_times: tuple[FieldRef, ...] = Field(default=(), max_length=4)
    horizon_days: int = Field(default=30, ge=1, le=90)
    observed_end: WindowSpec | None = None
    cohort_offset: int = Field(default=7, ge=1, le=60)

    @model_validator(mode="after")
    def mapping(self):
        if self.stage_times:
            if (
                self.time
                or self.event
                or len(self.stage_times) < 2
                or len(set(self.stage_times)) != len(self.stage_times)
            ):
                raise ValueError("Milestones require distinct timestamp fields.")
        elif (
            not self.time
            or not self.event
            or len(self.steps) < 2
            or len(set(self.steps)) != len(self.steps)
        ):
            raise ValueError(
                "Event analysis requires two or more distinct event types."
            )
        return self


class OperatorRequest(Definition):
    kind: Literal[
        "kpi",
        "profile",
        "trend",
        "breakdown",
        "compare",
        "dimension_compare",
        "contribution",
        "top",
        "bottom",
        "rank",
        "pareto",
        "funnel",
        "retention",
        "anomaly",
    ]
    source: SourceId
    snapshot: Key | None = None
    metric: Identifier | None = None
    metric_version: int | None = Field(default=None, ge=1)
    window: WindowSpec
    grain: Literal["day", "week", "month"] = "month"
    dimensions: tuple[FieldRef, ...] = Field(default=(), max_length=2)
    filters: tuple[Filter, ...] = Field(default=(), max_length=3)
    limit: int = Field(default=10, ge=1, le=100)
    comparison: Literal["mom", "yoy"] = "mom"
    threshold: int = Field(default=20, ge=1, le=10000)
    minimum_observations: int = Field(default=2, ge=1, le=250000)
    event: EventSpec | None = None
    profile: FieldRef | None = None

    @model_validator(mode="after")
    def arguments(self):
        if len(set(self.dimensions)) != len(self.dimensions):
            raise ValueError("Dimension fields must be distinct.")
        if self.kind in {"funnel", "retention"}:
            if self.event is None or len(self.dimensions) > 1:
                raise ValueError(
                    "Events require a mapping and at most one entry dimension."
                )
        elif self.kind == "profile":
            if self.profile is None:
                raise ValueError("Profile requires an authorized column.")
        elif self.metric is None:
            raise ValueError("This operator requires a published metric.")
        if (
            self.kind
            in {
                "breakdown",
                "top",
                "bottom",
                "rank",
                "pareto",
                "contribution",
                "dimension_compare",
            }
            and not self.dimensions
        ):
            raise ValueError("This operator requires dimensions.")
        if (
            self.kind in {"kpi", "compare", "anomaly", "profile", "retention"}
            and self.dimensions
        ):
            raise ValueError("This operator has no dimension parameter.")
        if self.kind == "retention" and (
            self.event.stage_times or self.event.observed_end is None
        ):
            raise ValueError(
                "Retention requires observed coverage and longitudinal events."
            )
        return self


def shown(value):
    return str(value) if value is not None else None


def _previous(window, compare):
    if window.start.day != 1 or window.end != shift_month(window.start, 1):
        raise StudioError(
            "invalid_time", "Month comparison requires one complete target month."
        )
    start = shift_month(window.start, -1 if compare == "mom" else -12)
    return WindowSpec(start=start, end=shift_month(start, 1))


def _rank(groups, kind, limit):
    ordered = sorted(
        ((key, value) for key, value in groups if value is not None),
        key=lambda item: (
            item[1] if kind == "bottom" else -item[1],
            tuple(str(k) for k in item[0]),
        ),
    )
    total = sum(value for _, value in ordered)
    if kind == "pareto" and (total <= 0 or any(value < 0 for _, value in ordered)):
        raise StudioError(
            "invalid_metric",
            "Pareto requires a nonnegative distribution and a positive total.",
        )
    result = []
    rank = 0
    cumulative = 0
    last = None
    for key, value in ordered[:limit]:
        if value != last:
            rank += 1
        last = value
        cumulative += value
        row = {"key": list(key), "value": shown(value), "rank": rank}
        if kind == "pareto":
            row["cumulative_percent"] = shown(100 * cumulative / total)
        result.append(row)
    return result


def _event_rows(request, snapshot, execute):
    spec = request.event
    compiler = Compiler(snapshot, spec.fact)
    entity, _ = compiler.field(spec.entity)
    group = compiler.field(request.dimensions[0])[0] if request.dimensions else "'all'"
    where = compiler.filters(request.filters)
    suffix = f" AND {where}" if where else ""
    stages = spec.steps or spec.stage_times
    if spec.stage_times:
        times = [compiler.field(field)[0] for field in stages]
        counts = ["COUNT(DISTINCT subject) AS v0"]
        conditions = []
        for index in range(1, len(times)):
            conditions.append(
                f"t{index} > t{index - 1} AND CAST(t{index} AS DATE) < CAST(t0 AS DATE) + {spec.horizon_days}"
            )
            clause = " AND ".join(conditions)
            counts.append(
                f"COUNT(DISTINCT CASE WHEN {clause} THEN subject END) AS v{index}"
            )
        period = compiler.period(stages[0], request.window)
        fields = ", ".join(
            f"{column} AS t{index}" for index, column in enumerate(times)
        )
        sql = f"""WITH _dp_event AS (
            SELECT {entity} AS subject, {group} AS segment, {fields}
            FROM {compiler.from_clause()} WHERE {period}{suffix}
        ) SELECT segment, {", ".join(counts)} FROM _dp_event GROUP BY segment ORDER BY segment"""
        return _funnel_display(execute(sql, "milestone_funnel"), stages)

    timestamp, kind = compiler.field(spec.time)
    if kind not in {"date", "timestamp"} or (
        kind == "timestamp" and snapshot.definition.timezone != "UTC"
    ):
        raise StudioError(
            "invalid_time",
            "Provide business dates or UTC timestamps for event analysis.",
        )
    event, _ = compiler.field(spec.event)
    label_sql = ", ".join(literal(value) for value in stages)
    start = request.window.start
    end = request.window.end
    first_label = literal(stages[0])
    segments = (
        f"SELECT {entity} AS subject, {timestamp} AS event_at, {event} AS tag, {group} AS segment "
        f"FROM {compiler.from_clause()} WHERE {entity} IS NOT NULL AND {event} IN ({label_sql}){suffix}"
    )
    anchor_scope = (
        f" AND CAST(event_at AS DATE) >= DATE '{start}' AND CAST(event_at AS DATE) < DATE '{end}'"
        if request.kind == "funnel"
        else ""
    )
    common = [
        f"_dp_events AS ({segments})",
        f"_dp_first AS (SELECT subject, MIN(event_at) AS first_at FROM _dp_events WHERE tag={first_label}{anchor_scope} GROUP BY subject)",
        f"""_dp_anchor AS (
            SELECT a.subject, a.first_at, MIN(e.segment) AS segment
            FROM _dp_first AS a JOIN _dp_events AS e ON e.subject=a.subject
            AND e.event_at=a.first_at AND e.tag={first_label} GROUP BY a.subject,a.first_at
        )""",
    ]
    if request.kind == "retention":
        if len(stages) != 2:
            raise StudioError(
                "invalid_metric",
                "Retention requires exactly one entry and one return event.",
            )
        observed = spec.observed_end
        if observed.start > start or observed.end < end:
            raise StudioError(
                "insufficient_data",
                "Target cohorts are outside declared observation coverage.",
            )
        offset = spec.cohort_offset
        sql = f"""WITH {", ".join(common)}
            SELECT CAST(DATE_TRUNC('{request.grain}', CAST(a.first_at AS DATE)) AS DATE) AS cohort,
            COUNT(DISTINCT a.subject) AS entered,
            COUNT(DISTINCT CASE WHEN CAST(a.first_at AS DATE) + {offset} < DATE '{observed.end}' THEN a.subject END) AS visible,
            COUNT(DISTINCT e.subject) AS retained
            FROM _dp_anchor AS a LEFT JOIN _dp_events AS e ON a.subject=e.subject
            AND e.tag={literal(stages[1])}
            AND CAST(e.event_at AS DATE) = CAST(a.first_at AS DATE) + {offset}
            AND CAST(e.event_at AS DATE) < DATE '{observed.end}'
            WHERE CAST(a.first_at AS DATE) >= DATE '{start}' AND CAST(a.first_at AS DATE) < DATE '{end}'
            GROUP BY cohort ORDER BY cohort"""
        return [
            {
                "key": [str(cohort)],
                "entered": entered,
                "observed": visible,
                "retained": retained,
                "censored": entered - visible,
                "value": shown(Fraction(100 * retained, visible))
                if visible == entered and visible
                else None,
            }
            for cohort, entered, visible, retained in execute(sql, "cohort_retention")
        ]

    for index, label in enumerate(stages[1:], 1):
        previous = "_dp_anchor" if index == 1 else f"_dp_step_{index - 1}"
        previous_time = "first_at" if index == 1 else "reached"
        common.append(f"""_dp_step_{index} AS (
            SELECT a.subject,a.first_at,a.segment, MIN(e.event_at) AS reached
            FROM {previous} AS a JOIN _dp_events AS e ON a.subject=e.subject
            AND e.tag={literal(label)} AND e.event_at>a.{previous_time}
            AND CAST(e.event_at AS DATE)< CAST(a.first_at AS DATE) + {spec.horizon_days}
            GROUP BY a.subject,a.first_at,a.segment
        )""")
    counts = ["COUNT(DISTINCT a.subject) AS v0"]
    joins = []
    for index in range(1, len(stages)):
        counts.append(f"COUNT(DISTINCT s{index}.subject) AS v{index}")
        joins.append(
            f"LEFT JOIN _dp_step_{index} AS s{index} ON a.subject=s{index}.subject"
        )
    sql = f"""WITH {", ".join(common)}
        SELECT a.segment, {", ".join(counts)} FROM _dp_anchor AS a {" ".join(joins)}
        GROUP BY a.segment ORDER BY a.segment"""
    return _funnel_display(execute(sql, "ordered_funnel"), stages)


def _funnel_display(raw, stages):
    return [
        {
            "key": [group, stage],
            "count": count,
            "entered": entry,
            "value": shown(Fraction(100 * count, entry)) if entry else None,
        }
        for group, entry, *rest in raw
        for stage, count in zip(stages, (entry, *rest), strict=True)
    ]


def run_operator(store, request, *, engine=None, query_hook=None):
    snapshot = store.snapshot(request.source, request.snapshot)
    if engine is None:
        with store.query_slot(), DuckDBEngine([snapshot.registered]) as local:
            return run_operator(
                store,
                request.model_copy(update={"snapshot": snapshot.id}),
                engine=local,
                query_hook=query_hook,
            )
    evidence = []

    def execute(sql, role):
        if query_hook:
            query_hook()
        rows, ref = verified_query(engine, snapshot, sql)
        evidence.append(ref | {"role": role})
        return rows

    limitations = []
    version = None
    metric = None
    coverage_states = {}
    compared = None
    unit = "%"
    status = "ok"
    if request.kind in {"funnel", "retention"}:
        result = _event_rows(request, snapshot, execute)
        limitations.append(
            "按已观测的业务记录和明确事件顺序计算。未成熟留存期保持缺失。"
        )
    elif request.kind == "profile":
        fact = request.profile.partition(".")[0]
        compiler = Compiler(snapshot, fact)
        column, kind = compiler.field(request.profile)
        if request.metric is None:
            raise StudioError(
                "missing_metric",
                "Profile requires a published metric for its time contract.",
            )
        version, metric = read_metric(
            store, request.source, request.metric, request.metric_version
        )
        if metric.fact != fact:
            raise StudioError(
                "invalid_metric", "Profile and metric must have the same fact."
            )
        predicate = compiler.period(metric.time, request.window)
        predicate += "".join(
            " AND " + text
            for text in (compiler.filters((*metric.filters, *request.filters)),)
            if text
        )
        numeric = f", SUM({column})" if kind in {"integer", "decimal"} else ""
        raw = execute(
            f"SELECT COUNT(*), COUNT({column}), COUNT(DISTINCT {column}), MIN({column}), MAX({column}){numeric} FROM {compiler.from_clause()} WHERE {predicate}",
            "profile",
        )
        count, present, unique, low, high, *total = raw[0]
        result = [
            {
                "key": [request.profile],
                "rows": count,
                "present": present,
                "missing": count - present,
                "distinct": unique,
                "minimum": low,
                "maximum": high,
                "mean": shown(Fraction(str(total[0])) / present)
                if total and present
                else None,
            }
        ]
        unit = metric.unit
    else:
        version, metric = read_metric(
            store, request.source, request.metric, request.metric_version
        )
        unit = metric.unit

        def aggregate(window, dims=(), grain=None, role="aggregate"):
            compiler = Compiler(snapshot, metric.fact)
            sql = compiler.metric(metric, window, dims, grain, request.filters)
            # Row count distinguishes an empty period from all-NULL values without another query.
            sql = sql.replace(" FROM ", ", COUNT(*) AS observed_rows FROM ", 1)
            raw = execute(sql, role)
            coverage = snapshot.definition.coverage.get(metric.time)
            covered = (
                coverage is not None
                and coverage.start <= window.start
                and window.end <= coverage.end
            )
            coverage_states[role] = (
                "covered"
                if covered
                else ("outside_coverage" if coverage else "unknown")
            )
            if coverage is not None and not covered:
                return [(tuple(row[: len(dims) + bool(grain)]), None) for row in raw]
            if raw and not dims and not grain and raw[0][-1] == 0 and not covered:
                return [((), None)]
            if grain and not dims and (grain == "month" or coverage is not None):
                observed = {str(row[0]): row for row in raw}
                cursor = (
                    window.start
                    if grain == "day"
                    else (
                        window.start - timedelta(days=window.start.weekday())
                        if grain == "week"
                        else window.start.replace(day=1)
                    )
                )
                filled = []
                counts = (
                    metric.value.op in {"count", "count_rows", "count_distinct"}
                    and metric.combine == "identity"
                )
                while cursor < window.end:
                    key = cursor.isoformat()
                    if key in observed:
                        filled.append(observed[key])
                    else:
                        # Empty buckets have no proof of zero without declared coverage.
                        values = [0 if counts and covered else None] * len(
                            compiler.aggregate(metric.value, metric.null_policy)
                        )
                        if metric.other:
                            values += [None] * len(
                                compiler.aggregate(metric.other, metric.null_policy)
                            )
                        filled.append((key, *values, 0))
                    cursor = (
                        shift_month(cursor, 1)
                        if grain == "month"
                        else cursor + timedelta(days=7 if grain == "week" else 1)
                    )
                raw = filled
            width = len(dims) + bool(grain)
            return [
                (tuple(row[:width]), evaluate_value(metric, row[width:])) for row in raw
            ]

        if request.kind in {"compare", "contribution", "anomaly", "dimension_compare"}:
            compared = _previous(request.window, request.comparison)
            before = aggregate(compared, role="baseline")[0][1]
            now = aggregate(request.window, role="target")[0][1]
            delta = now - before if now is not None and before is not None else None
            percent = (
                100 * delta / abs(before) if delta is not None and before else None
            )
            if request.kind == "anomaly":
                date_compiler = Compiler(snapshot, metric.fact)
                conditions = date_compiler.filters((*metric.filters, *request.filters))
                periods = []
                for effective_window in (compared, request.window):
                    periods.append(
                        date_compiler.period(metric.time, effective_window)
                        + (" AND " + conditions if conditions else "")
                    )
                counts = execute(
                    "SELECT "
                    + ", ".join(
                        f"COUNT(CASE WHEN {where} THEN 1 END)" for where in periods
                    )
                    + f" FROM {date_compiler.from_clause()}",
                    "anomaly_observations",
                )[0]
                if min(counts) < request.minimum_observations:
                    status = "insufficient_data"
            if percent is None:
                status = "insufficient_data"
            result = [
                {
                    "key": ["total"],
                    "value": shown(now),
                    "baseline": shown(before),
                    "change": shown(delta),
                    "change_percent": shown(percent),
                    "anomaly": (abs(percent) >= request.threshold)
                    if status == "ok" and request.kind == "anomaly"
                    else None,
                }
            ]
            if request.kind == "dimension_compare":
                baseline_groups = dict(
                    aggregate(compared, request.dimensions, role="baseline_dimensions")
                )
                target_groups = dict(
                    aggregate(
                        request.window, request.dimensions, role="target_dimensions"
                    )
                )
                result = []
                for key in sorted(
                    baseline_groups.keys() | target_groups.keys(), key=str
                ):
                    prior = baseline_groups.get(key)
                    current = target_groups.get(key)
                    change = (
                        current - prior
                        if prior is not None and current is not None
                        else None
                    )
                    result.append(
                        {
                            "key": list(key),
                            "value": shown(current),
                            "baseline": shown(prior),
                            "change": shown(change),
                            "presence": "both"
                            if key in baseline_groups and key in target_groups
                            else ("added" if key in target_groups else "removed"),
                        }
                    )
                limitations.append(
                    "组别独立比较。去重、平均和比率的变化不等于整体贡献。"
                )
            if request.kind == "contribution":
                if not metric.additive:
                    raise StudioError(
                        "invalid_metric", "Contribution requires an additive metric."
                    )
                if delta is not None:
                    left = dict(
                        aggregate(
                            compared, request.dimensions, role="baseline_dimensions"
                        )
                    )
                    right = dict(
                        aggregate(
                            request.window, request.dimensions, role="target_dimensions"
                        )
                    )
                    if any(
                        value is None for value in (*left.values(), *right.values())
                    ):
                        raise StudioError(
                            "insufficient_data",
                            "Contribution requires present values in observed groups.",
                        )
                    differences = [
                        (key, right.get(key, 0) - left.get(key, 0))
                        for key in sorted(left.keys() | right.keys(), key=str)
                    ]
                    if sum(value for _, value in differences) != delta:
                        raise StudioError(
                            "unverified_evidence",
                            "Group changes do not reconcile to the total.",
                        )
                    result = [
                        {
                            "key": list(key),
                            "value": shown(value),
                            "share_percent": shown(100 * value / delta)
                            if delta
                            else None,
                        }
                        for key, value in differences
                    ]
        else:
            groups = aggregate(
                request.window,
                request.dimensions,
                request.grain if request.kind == "trend" else None,
            )
            if request.kind in {"rank", "top", "bottom", "pareto"}:
                if request.kind == "pareto" and not metric.additive:
                    raise StudioError(
                        "invalid_metric", "Pareto requires an additive metric."
                    )
                result = _rank(groups, request.kind, request.limit)
            else:
                result = [
                    {"key": list(key) or ["total"], "value": shown(value)}
                    for key, value in groups
                ]
    if "unknown" in coverage_states.values():
        limitations.append("coverage_unknown_no_record_is_not_proof_of_zero")
    if "outside_coverage" in coverage_states.values():
        limitations.append("period_outside_declared_coverage")
    if result and any(row.get("value") is None for row in result):
        status = "insufficient_data"
        limitations.append("missing_or_undefined_value")
    if not result:
        status = "no_data"
    if store.snapshot(request.source, snapshot.id).revision != snapshot.revision:
        raise StudioError(
            "version_conflict", "Source permissions changed during the query."
        )
    return {
        "status": status,
        "kind": request.kind,
        "source": request.source,
        "snapshot": snapshot.id,
        "metric": request.metric,
        "metric_version": version,
        "unit": unit,
        "window": request.window.model_dump(mode="json"),
        "comparison_window": compared.model_dump(mode="json") if compared else None,
        "rows": result,
        "evidence": evidence,
        "limitations": limitations,
        "scope": {
            "source": request.source,
            "snapshot": snapshot.id,
            "metric": request.metric,
            "metric_version": version,
            "definition": metric.model_dump(mode="json") if metric else None,
            "target_window": request.window.model_dump(mode="json"),
            "comparison_window": compared.model_dump(mode="json") if compared else None,
            "execution_windows": [
                request.window.model_dump(mode="json"),
                *([compared.model_dump(mode="json")] if compared else []),
            ],
            "coverage_window": snapshot.definition.coverage[metric.time].model_dump(
                mode="json"
            )
            if metric and metric.time in snapshot.definition.coverage
            else None,
            "coverage_status": coverage_states,
            "dimensions": list(request.dimensions),
            "filters": [item.model_dump(mode="json") for item in request.filters],
        },
    }
