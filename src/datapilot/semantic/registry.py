import re
import tomllib
from datetime import date
from importlib.resources import files
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Identifier = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,62}$")]
ColumnRef = Annotated[
    str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,62}\.[a-z][a-z0-9_]{0,62}$")
]


class SemanticError(ValueError):
    """A request or declaration is outside the known business contract."""


class Definition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Window(Definition):
    start: date
    end: date

    @model_validator(mode="after")
    def validate_interval(self):
        if self.start >= self.end:
            raise ValueError("Use a nonempty half-open date range.")
        return self


class Join(Definition):
    foreign_key: Identifier
    table: Identifier
    key: Identifier


class Fact(Definition):
    key: tuple[Identifier, ...] = Field(min_length=1)
    date_field: ColumnRef
    joins: tuple[Join, ...] = ()
    status_field: ColumnRef | None = None
    statuses: tuple[str, ...] = ()


class Dimension(Definition):
    label: str
    fields: dict[Identifier, ColumnRef]


class Aggregate(Definition):
    op: Literal["sum", "net", "product", "distinct"]
    fields: tuple[ColumnRef, ...]

    @model_validator(mode="after")
    def validate_arity(self):
        if len(self.fields) != (2 if self.op in {"net", "product"} else 1):
            raise ValueError("Invalid aggregate operand count.")
        return self


class Metric(Definition):
    label: str
    version: int = Field(gt=0)
    fact: Identifier
    unit: Literal["CNY", "USD", "count", "percent"]
    numerator: Aggregate
    denominator: Aggregate | None = None
    additive: bool = False

    @model_validator(mode="after")
    def validate_unit(self):
        if self.unit == "percent" and self.denominator is None:
            raise ValueError("Percent metrics require a denominator.")
        if self.additive and (self.denominator or self.numerator.op == "distinct"):
            raise ValueError("This aggregate is non-additive.")
        return self


class QueryPlan(Definition):
    metric: Identifier
    window: Window
    as_of: date
    monthly: bool = False
    dimension: Identifier | None = None
    filters: dict[Identifier, Annotated[str, StringConstraints(max_length=80)]] = Field(
        default_factory=dict, max_length=3
    )

    @model_validator(mode="after")
    def validate_dates(self):
        if self.window.end > self.as_of:
            raise ValueError("The query ends after the reference date.")
        if self.monthly and (
            self.window.start.day != 1
            or self.window.end.day != 1
            or self.window.end > self.as_of.replace(day=1)
        ):
            raise ValueError("Monthly series must use complete calendar months.")
        return self


class MetricRegistry(Definition):
    source_id: Identifier
    coverage: Window
    facts: dict[Identifier, Fact]
    dimensions: dict[Identifier, Dimension]
    metrics: dict[Identifier, Metric]

    @model_validator(mode="after")
    def validate_relationships(self):
        for name, fact in self.facts.items():
            targets = [item.table for item in fact.joins]
            if name in targets or len(targets) != len(set(targets)):
                raise ValueError("Join targets must be unique dimension tables.")
            if bool(fact.status_field) != bool(fact.statuses):
                raise ValueError("The status filter needs both a field and values.")
        if any(item.fact not in self.facts for item in self.metrics.values()):
            raise ValueError("Metric references an unknown fact.")
        if any(
            not item.fields.keys() <= self.facts.keys()
            for item in self.dimensions.values()
        ):
            raise ValueError("Dimension references an unknown fact.")
        return self

    @classmethod
    def from_toml(cls, path: Path):
        return cls.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))


def load_registry(source_id: str = "retail_gold") -> MetricRegistry:
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", source_id):
        raise SemanticError("Unknown semantic source.")
    resource = files("datapilot.semantic").joinpath(f"{source_id}.toml")
    if not resource.is_file():
        raise SemanticError("Unknown semantic source.")
    return MetricRegistry.model_validate(
        tomllib.loads(resource.read_text(encoding="utf-8"))
    )
