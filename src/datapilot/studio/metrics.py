"""Compile confirmed metric definitions through the existing governed engine."""

from datetime import UTC, datetime, time
from fractions import Fraction
from zoneinfo import ZoneInfo

from datapilot.engine.catalog import quote_identifier as q
from datapilot.engine.models import QueryRequest, QueryStatus, sql_fingerprint
from datapilot.studio.imports import convert
from datapilot.studio.specs import MetricSpec, StudioError

_OPERATORS = {"eq": "=", "ne": "<>", "lt": "<", "le": "<=", "gt": ">", "ge": ">="}


def literal(value):
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


class Compiler:
    def __init__(self, snapshot, fact):
        self.source = snapshot
        self.fact = fact
        self.tables = {table.name: table for table in snapshot.definition.tables}
        self.links = {
            rel.parent: rel
            for rel in snapshot.definition.relations
            if rel.child == fact
        }
        self.joins = set()
        self.allowed = {
            (table.name, col.name)
            for table in snapshot.registered.schema.tables
            for col in table.columns
        }
        if fact not in self.tables or not any(
            table == fact for table, _ in self.allowed
        ):
            raise StudioError("permission_denied", "The fact table is not authorized.")

    def field(self, ref):
        table, name = ref.split(".")
        if (table, name) not in self.allowed:
            raise StudioError("permission_denied", "Field is missing or unauthorized.")
        if table != self.fact:
            link = self.links.get(table)
            if (
                link is None
                or (link.child, link.field) not in self.allowed
                or (link.parent, link.key) not in self.allowed
            ):
                raise StudioError(
                    "invalid_relation",
                    "A verified many-to-one relationship is required.",
                )
            self.joins.add(table)
        spec = next(item for item in self.tables[table].columns if item.name == name)
        return f"{q(table)}.{q(name)}", spec.type

    def from_clause(self):
        parts = [q(self.fact)]
        for table in sorted(self.joins):
            rel = self.links[table]
            parts.append(
                f"LEFT JOIN {q(table)} ON {q(self.fact)}.{q(rel.field)} = {q(table)}.{q(rel.key)}"
            )
        return " ".join(parts)

    def filters(self, filters):
        expressions = []
        for condition in filters:
            column, kind = self.field(condition.field)
            try:
                value = convert(condition.value, kind)
                if value is None:
                    raise ValueError
            except (ValueError, KeyError, ArithmeticError):
                raise StudioError(
                    "invalid_filter", "Filter value does not match its field type."
                ) from None
            expressions.append(f"{column} {_OPERATORS[condition.op]} {literal(value)}")
        return " AND ".join(expressions)

    def day(self, field_ref):
        column, kind = self.field(field_ref)
        if kind == "date":
            return column
        if kind == "timestamp" and self.source.definition.timezone == "UTC":
            return f"CAST({column} AS DATE)"
        raise StudioError(
            "invalid_time",
            "Use a date field for local business grouping or a UTC timestamp.",
        )

    def period(self, field_ref, window):
        column, kind = self.field(field_ref)
        if kind == "date":
            return (
                f"{column} >= DATE '{window.start}' AND {column} < DATE '{window.end}'"
            )
        if kind == "timestamp":
            zone = ZoneInfo(self.source.definition.timezone)
            bounds = [
                datetime.combine(value, time.min, zone)
                .astimezone(UTC)
                .replace(tzinfo=None)
                .isoformat()
                for value in (window.start, window.end)
            ]
            return f"{column} >= CAST('{bounds[0]}' AS TIMESTAMP) AND {column} < CAST('{bounds[1]}' AS TIMESTAMP)"
        raise StudioError(
            "invalid_time", "The metric requires a date or timestamp field."
        )

    def aggregate(self, spec, null_policy):
        field, kind = self.field(spec.field) if spec.field else ("1", "integer")
        if spec.op in {"sum", "avg"} and kind not in {"integer", "decimal"}:
            raise StudioError(
                "invalid_metric", "Numeric aggregation requires an exact numeric field."
            )
        if null_policy == "zero" and spec.op in {"sum", "avg"}:
            field = f"COALESCE({field}, 0)"
        predicate = self.filters(spec.filters)
        if predicate:
            field = f"CASE WHEN {predicate} THEN {field} END"
        if spec.op == "count_rows" and not predicate:
            return ("COUNT(*)",)
        if spec.op == "count_distinct":
            return (f"COUNT(DISTINCT {field})",)
        if spec.op == "avg":
            return (f"SUM({field})", f"COUNT({field})")
        op = {"count_rows": "COUNT", "count": "COUNT", "sum": "SUM"}[spec.op]
        return (f"{op}({field})",)

    def metric(
        self,
        spec,
        window,
        dimensions=(),
        grain=None,
        filters=(),
        order=None,
        limit=None,
    ):
        if not set(dimensions) <= set(spec.dimensions):
            raise StudioError(
                "invalid_dimension", "Dimension is not declared for this metric."
            )
        if any(item.field not in spec.dimensions for item in filters):
            raise StudioError(
                "invalid_filter", "Interactive filters require declared dimensions."
            )
        groups = []
        if grain:
            groups.append(
                (
                    "bucket",
                    f"CAST(DATE_TRUNC('{grain}', {self.day(spec.time)}) AS DATE)",
                )
            )
        groups.extend(
            (f"d{index}", self.field(field)[0])
            for index, field in enumerate(dimensions)
        )
        aggregates = self.aggregate(spec.value, spec.null_policy)
        if spec.other:
            aggregates += self.aggregate(spec.other, spec.null_policy)
        columns = [f"{expression} AS {name}" for name, expression in groups]
        columns.extend(
            f"{expression} AS v{index}" for index, expression in enumerate(aggregates)
        )
        conditions = [
            self.period(spec.time, window),
            self.filters((*spec.filters, *filters)),
        ]
        sql = (
            f"SELECT {', '.join(columns)} FROM {self.from_clause()} WHERE "
            + " AND ".join(filter(None, conditions))
        )
        if groups:
            sql += " GROUP BY " + ", ".join(expression for _, expression in groups)
            names = ", ".join(name for name, _ in groups)
            if order:
                sql += f" ORDER BY v0 {'DESC' if order == 'top' else 'ASC'} NULLS LAST, {names}"
            else:
                sql += " ORDER BY " + names
        if limit:
            sql += f" LIMIT {limit}"
        return sql

    def validate_metric(self, spec):
        _, kind = self.field(spec.time)
        if kind not in {"date", "timestamp"}:
            raise StudioError(
                "invalid_time", "The metric requires a date or timestamp field."
            )
        for field in spec.dimensions:
            self.field(field)
        self.filters(spec.filters)
        self.aggregate(spec.value, spec.null_policy)
        if spec.other is not None:
            self.aggregate(spec.other, spec.null_policy)


def save_metric(store, source, spec: MetricSpec, expected_version=0):
    snapshot = store.snapshot(source)
    Compiler(snapshot, spec.fact).validate_metric(spec)
    with store.db() as db:
        db.execute("BEGIN IMMEDIATE")
        active = db.execute(
            "SELECT snapshot FROM sources WHERE id=?", (source,)
        ).fetchone()
        if active is None or active[0] != snapshot.id:
            raise StudioError(
                "version_conflict", "Source changed during metric validation."
            )
        current = db.execute(
            "SELECT COALESCE(MAX(version), 0) FROM metrics WHERE source=? AND metric=?",
            (source, spec.id),
        ).fetchone()[0]
        if current != expected_version:
            raise StudioError("version_conflict", "Metric version has changed.")
        db.execute(
            "INSERT INTO metrics VALUES(?,?,?,?)",
            (source, spec.id, current + 1, spec.model_dump_json()),
        )
    return current + 1


def metrics(store, source):
    with store.db() as db:
        return {
            row["metric"]: (row["version"], MetricSpec.model_validate_json(row["spec"]))
            for row in db.execute(
                """SELECT a.* FROM metrics a WHERE a.source=? AND a.version=
                (SELECT MAX(b.version) FROM metrics b WHERE b.source=a.source AND b.metric=a.metric)
                ORDER BY a.metric""",
                (source,),
            )
        }


def read_metric(store, source, metric, version=None):
    if version is None:
        item = metrics(store, source).get(metric)
    else:
        with store.db() as db:
            row = db.execute(
                "SELECT spec FROM metrics WHERE source=? AND metric=? AND version=?",
                (source, metric, version),
            ).fetchone()
        item = (version, MetricSpec.model_validate_json(row[0])) if row else None
    if item is None:
        raise StudioError(
            "missing_metric", "Metric is not published for the active source."
        )
    return item


def evaluate_value(spec, components):
    def calculate(aggregate, offset):
        value = components[offset]
        if aggregate.op == "avg":
            divisor = components[offset + 1]
            return (
                Fraction(str(value)) / int(divisor)
                if value is not None and divisor
                else None
            ), offset + 2
        return (Fraction(str(value)) if value is not None else None), offset + 1

    left, offset = calculate(spec.value, 0)
    if left is None or spec.combine == "identity":
        return left
    right, _ = calculate(spec.other, offset)
    if right is None:
        return None
    if spec.combine == "ratio":
        return spec.scale * left / right if right else None
    return left + right if spec.combine == "add" else left - right


def verified_query(engine, snapshot, sql):
    result = engine.execute_readonly(QueryRequest(snapshot.definition.source_id, sql))
    evidence = result.evidence
    if (
        evidence.status != QueryStatus.OK
        or not evidence.query_id
        or not evidence.execution_started
        or evidence.operation != "select"
        or evidence.source_id != snapshot.definition.source_id
        or evidence.snapshot_id != snapshot.id
        or evidence.original_sql_sha256 != sql_fingerprint(sql)
        or not evidence.executed_sql_sha256
        or evidence.executed_sql_sha256 != evidence.authorized_sql_sha256
        or evidence.returned_rows != len(result.rows)
        or evidence.truncated
    ):
        code = evidence.error.code.value if evidence.error else "unverified_evidence"
        raise StudioError(code, "Query did not produce complete, authorized evidence.")
    return result.rows, {
        "query_id": evidence.query_id,
        "snapshot_id": snapshot.id,
        "source_id": snapshot.definition.source_id,
        "source_revision": snapshot.revision,
        "sql_sha256": evidence.executed_sql_sha256,
        "rows": evidence.returned_rows,
        "elapsed_ms": evidence.elapsed_ms,
    }
