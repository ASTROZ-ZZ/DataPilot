"""Closed contracts for user data, relations, and metrics."""

from datetime import date
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from datapilot.semantic.registry import Definition, Identifier

SourceId = Annotated[str, StringConstraints(pattern=r"^custom_[a-z0-9_]{1,48}$")]
Key = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
FieldRef = Annotated[
    str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,62}\.[a-z][a-z0-9_]{0,62}$")
]
DataType = Literal["text", "integer", "decimal", "date", "timestamp", "boolean"]
Text = Annotated[str, StringConstraints(min_length=1, max_length=120)]
Scalar = str | int | bool

MAX_ROWS = 250_000
MAX_SOURCE_ROWS = 500_000
MAX_COLS = 64
MAX_FILES = 8
MAX_CELL = 8192
MIB = 1024**2
SQL_TYPES = {
    "text": "VARCHAR",
    "integer": "BIGINT",
    "decimal": "DECIMAL(24, 6)",
    "date": "DATE",
    "timestamp": "TIMESTAMP",
    "boolean": "BOOLEAN",
}


class StudioError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


class ColumnSpec(Definition):
    name: Identifier
    label: Text
    type: DataType
    allowed: bool = False
    nullable: bool = True


class TableSpec(Definition):
    name: Identifier
    file_id: Key
    sheet: Text | None = None
    grain: Text
    columns: tuple[ColumnSpec, ...] = Field(min_length=1, max_length=MAX_COLS)
    primary_key: tuple[Identifier, ...] = Field(default=(), max_length=4)

    @model_validator(mode="after")
    def columns_match(self):
        names = {item.name for item in self.columns}
        if len(names) != len(self.columns) or "row_key" in names:
            raise ValueError(
                "Column identifiers must be unique and cannot use row_key."
            )
        if (
            len(set(self.primary_key)) != len(self.primary_key)
            or not set(self.primary_key) <= names
        ):
            raise ValueError("Primary key columns must be distinct declared columns.")
        return self


class Relation(Definition):
    child: Identifier
    field: Identifier
    parent: Identifier
    key: Identifier


class Coverage(Definition):
    start: date
    end: date

    @model_validator(mode="after")
    def ordered(self):
        if self.start >= self.end:
            raise ValueError("Coverage must be a nonempty half-open interval.")
        return self


class SourceSpec(Definition):
    source_id: SourceId
    label: Text
    timezone: Text = "UTC"
    tables: tuple[TableSpec, ...] = Field(min_length=1, max_length=MAX_FILES)
    coverage: dict[FieldRef, Coverage] = Field(default_factory=dict, max_length=8)
    relations: tuple[Relation, ...] = Field(default=(), max_length=12)

    @model_validator(mode="after")
    def relationships(self):
        tables = {table.name: table for table in self.tables}
        if len(tables) != len(self.tables):
            raise ValueError("Table identifiers must be unique.")
        for ref in self.coverage:
            table, field = ref.split(".")
            if table not in tables or not any(
                c.name == field and c.allowed and c.type in {"date", "timestamp"}
                for c in tables[table].columns
            ):
                raise ValueError("Coverage requires an authorized time column.")
        links = set()
        for link in self.relations:
            child, parent = tables.get(link.child), tables.get(link.parent)
            if (
                child is None
                or parent is None
                or child is parent
                or parent.primary_key != (link.key,)
            ):
                raise ValueError(
                    "Relationships must target a declared single-field unique key."
                )
            left = next((c for c in child.columns if c.name == link.field), None)
            right = next(c for c in parent.columns if c.name == link.key)
            if left is None or left.type != right.type:
                raise ValueError(
                    "Foreign key must have the same type as the parent key."
                )
            pair = (link.child, link.parent)
            if pair in links:
                raise ValueError("A dimension can be joined once for each fact.")
            links.add(pair)
        return self


class Filter(Definition):
    field: FieldRef
    op: Literal["eq", "ne", "lt", "le", "gt", "ge"] = "eq"
    value: Scalar

    @model_validator(mode="after")
    def bounded(self):
        if isinstance(self.value, str) and (
            len(self.value) > 120 or any(ord(c) < 32 for c in self.value)
        ):
            raise ValueError("Filter is too long or contains control characters.")
        return self


class Aggregate(Definition):
    op: Literal["sum", "avg", "count_rows", "count", "count_distinct"]
    field: FieldRef | None = None
    filters: tuple[Filter, ...] = Field(default=(), max_length=3)

    @model_validator(mode="after")
    def operand(self):
        if (self.op == "count_rows") != (self.field is None):
            raise ValueError(
                "This aggregate requires exactly its declared field arguments."
            )
        return self


class MetricSpec(Definition):
    id: Identifier
    label: Text
    description: Annotated[str, StringConstraints(min_length=1, max_length=500)]
    fact: Identifier
    time: FieldRef
    dimensions: tuple[FieldRef, ...] = Field(default=(), max_length=8)
    filters: tuple[Filter, ...] = Field(default=(), max_length=3)
    value: Aggregate
    other: Aggregate | None = None
    combine: Literal["identity", "ratio", "add", "subtract"] = "identity"
    unit: Text = "count"
    scale: Literal[1, 100] = 1
    null_policy: Literal["exclude", "zero"] = "exclude"
    zero_denominator: Literal["undefined"] = "undefined"
    disclose: bool = False

    @model_validator(mode="after")
    def composition(self):
        if (self.combine == "identity") != (self.other is None):
            raise ValueError("This metric requires exactly its declared operands.")
        if self.combine in {"add", "subtract"} and (
            self.value.op != "sum" or self.other.op != "sum"
        ):
            raise ValueError(
                "Add/subtract is restricted to compatible sums of the declared unit."
            )
        if len(set(self.dimensions)) != len(self.dimensions):
            raise ValueError("Dimensions must be unique.")
        return self

    @property
    def additive(self):
        return self.combine != "ratio" and self.value.op in {
            "sum",
            "count",
            "count_rows",
        }


class WindowSpec(Definition):
    start: date
    end: date

    @model_validator(mode="after")
    def ordered(self):
        if not 0 < (self.end - self.start).days <= 732:
            raise ValueError("Use a nonempty half-open window of at most 732 days.")
        return self
