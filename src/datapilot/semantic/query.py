from dataclasses import dataclass
from fractions import Fraction

from datapilot.engine.models import (
    Engine,
    QueryRequest,
    QueryResult,
    QueryStatus,
    SourceSchema,
    sql_fingerprint,
)
from datapilot.semantic.registry import (
    Aggregate,
    Metric,
    MetricRegistry,
    QueryPlan,
    SemanticError,
)


def _literal(value: str) -> str:
    if any(ord(char) < 32 for char in value):
        raise SemanticError("Control characters are not permitted in dimension values.")
    return "'" + value.replace("'", "''") + "'"


@dataclass(frozen=True)
class CompiledQuery:
    request: QueryRequest
    snapshot_id: str
    plan: QueryPlan
    metric: Metric
    columns: tuple[str, ...]


def compile_query(
    registry: MetricRegistry, schema: SourceSchema, plan: QueryPlan
) -> CompiledQuery:
    metric = registry.metrics.get(plan.metric)
    if schema.source_id != registry.source_id or metric is None:
        raise SemanticError("Metric is not registered for this source.")
    if not (
        registry.coverage.start
        <= plan.window.start
        < plan.window.end
        <= registry.coverage.end
    ):
        raise SemanticError("This period is outside the declared source coverage.")
    tables = {table.name: table for table in schema.tables}
    fact = registry.facts[metric.fact]
    base = tables.get(metric.fact)
    if base is None or base.primary_key != fact.key:
        raise SemanticError("Fact grain does not match the registered source.")
    links = {link.table: link for link in fact.joins}
    used = set()

    def column(ref: str, kinds: tuple[str, ...]) -> str:
        table, field = ref.split(".")
        if table not in tables or not any(
            col.name == field and col.type in kinds for col in tables[table].columns
        ):
            raise SemanticError(
                "A declared column is missing, unauthorized or has the wrong type."
            )
        if table != metric.fact:
            link = links.get(table)
            if (
                link is None
                or tables[table].primary_key != (link.key,)
                or (link.foreign_key, table, link.key) not in base.foreign_keys
            ):
                raise SemanticError(
                    "JOIN requires a registered fact-to-unique-dimension relationship."
                )
            used.add(table)
        return f'"{table}"."{field}"'

    def aggregate(value: Aggregate) -> str:
        args = [
            column(field, ("BIGINT", "INTEGER", "SMALLINT")) for field in value.fields
        ]
        if value.op == "distinct":
            return f"COUNT(DISTINCT {args[0]})"
        if value.op in {"net", "product"}:
            operator = "-" if value.op == "net" else "*"
            return f"SUM(CAST({args[0]} AS DECIMAL(38, 0)) {operator} {args[1]})"
        return f"SUM({args[0]})"

    def dimension(name: str) -> str:
        item = registry.dimensions.get(name)
        if item is None or metric.fact not in item.fields:
            raise SemanticError("Metric and dimension grains are incompatible.")
        return column(item.fields[metric.fact], ("VARCHAR",))

    date_col = column(fact.date_field, ("DATE",))
    selections: dict[str, str] = {}
    if plan.monthly:
        selections["bucket"] = f"CAST(DATE_TRUNC('month', {date_col}) AS DATE)"
    if plan.dimension:
        selections["dimension"] = dimension(plan.dimension)
    groups = tuple(selections)
    selections["numerator"] = aggregate(metric.numerator)
    if metric.denominator is not None:
        selections["denominator"] = aggregate(metric.denominator)
    conditions = [
        f"{date_col} >= DATE '{plan.window.start}'",
        f"{date_col} < DATE '{plan.window.end}'",
    ]
    if fact.status_field:
        statuses = ", ".join(map(_literal, fact.statuses))
        conditions.append(f"{column(fact.status_field, ('VARCHAR',))} IN ({statuses})")
    conditions.extend(
        f"{dimension(key)} = {_literal(value)}"
        for key, value in sorted(plan.filters.items())
    )
    joins = " ".join(
        f'JOIN "{name}" ON "{metric.fact}"."{links[name].foreign_key}" = "{name}"."{links[name].key}"'
        for name in sorted(used)
    )
    columns = ", ".join(f"{expr} AS {name}" for name, expr in selections.items())
    sql = f'SELECT {columns} FROM "{metric.fact}" {joins} WHERE ' + " AND ".join(
        conditions
    )
    if groups:
        sql += " GROUP BY " + ", ".join(selections[key] for key in groups)
        sql += " ORDER BY " + ", ".join(groups)
    return CompiledQuery(
        QueryRequest(schema.source_id, sql),
        schema.snapshot_id,
        plan,
        metric,
        tuple(selections),
    )


@dataclass(frozen=True)
class MetricPoint:
    keys: tuple[str, ...]
    numerator: int | None
    denominator: int | None

    def value(self, metric: Metric) -> Fraction | None:
        if self.numerator is None or (
            metric.denominator is not None and not self.denominator
        ):
            return None
        base = Fraction(self.numerator, self.denominator or 1)
        scale = {
            "CNY": Fraction(1, 100),
            "USD": Fraction(1, 100),
            "percent": 100,
            "count": 1,
        }
        return base * scale[metric.unit]


@dataclass(frozen=True)
class MetricResult:
    query: CompiledQuery
    raw: QueryResult
    points: tuple[MetricPoint, ...]


def _integer(value) -> int | None:
    if value is None or type(value) is int:
        return value
    if isinstance(value, str) and value.removeprefix("-").isdigit():
        return int(value)
    raise SemanticError("Aggregate components must be exact integers.")


def metric_result(query: CompiledQuery, raw: QueryResult) -> MetricResult:
    evidence = raw.evidence
    if evidence.status != QueryStatus.OK:
        raise SemanticError(
            f"Governed query stopped: {evidence.error.code if evidence.error else evidence.status}."
        )
    if (
        evidence.source_id != query.request.source_id
        or evidence.snapshot_id != query.snapshot_id
        or evidence.operation != "select"
        or not evidence.execution_started
        or evidence.executed_sql_sha256 is None
        or evidence.executed_sql_sha256 != evidence.authorized_sql_sha256
        or evidence.original_sql_sha256 != sql_fingerprint(query.request.sql)
        or evidence.returned_rows != len(raw.rows)
        or evidence.truncated
        or tuple(col.name for col in raw.columns) != query.columns
    ):
        raise SemanticError("The result does not match the compiled metric.")
    offset = query.columns.index("numerator")
    if not offset and len(raw.rows) != 1:
        raise SemanticError("A scalar metric must return exactly one row.")
    points = []
    seen = set()
    for row in raw.rows:
        keys = tuple(row[:offset])
        if (
            len(row) != len(query.columns)
            or keys in seen
            or any(not isinstance(k, str) for k in keys)
        ):
            raise SemanticError("Metric result has an invalid or duplicate group.")
        seen.add(keys)
        points.append(
            MetricPoint(
                keys,
                _integer(row[offset]),
                _integer(row[-1]) if query.metric.denominator else None,
            )
        )
    return MetricResult(query, raw, tuple(points))


def query_metric(
    engine: Engine, registry: MetricRegistry, plan: QueryPlan
) -> MetricResult:
    query = compile_query(registry, engine.inspect_schema(registry.source_id), plan)
    return metric_result(query, engine.execute_readonly(query.request))
