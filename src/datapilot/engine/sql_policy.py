import re

from sqlglot import exp
from sqlglot.dialects.duckdb import DuckDB
from sqlglot.errors import (
    ErrorLevel,
    OptimizeError,
    ParseError,
    TokenError,
    UnsupportedError,
)
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import traverse_scope

from datapilot.engine.models import EngineError, ErrorCode, QueryBudget, SourceSchema

_IDENTIFIER = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*")
_NODES = frozenset(
    """
    Select From Table TableAlias Identifier Alias Column Star
    Join Where Group Having Order Ordered Limit Offset Distinct
    With CTE Subquery Exists In Between Is And Or Not
    Paren Literal Null Boolean EQ NEQ GT GTE LT LTE
    Add Sub Mul Div Mod Neg Cast TryCast DataType DataTypeParam
    Sum Count Avg Min Max Coalesce Nullif Abs Round Lower Upper
    Case If DateTrunc TimestampTrunc Extract Var
    """.split()
)
_CAST_TYPES = {
    "BIGINT",
    "INT",
    "SMALLINT",
    "DOUBLE",
    "DECIMAL",
    "DATE",
    "TIMESTAMP",
    "TIMESTAMPTZ",
    "VARCHAR",
    "TEXT",
    "BOOLEAN",
}
_DATE_PARTS = {"YEAR", "QUARTER", "MONTH", "WEEK", "DAY", "HOUR", "MINUTE", "SECOND"}


def _deny(message: str) -> None:
    raise EngineError(ErrorCode.DENIED, message)


class _SelectParser(DuckDB.Parser):
    def _warn_unsupported(self) -> None:
        # SQLGlot 29.0.1 normally logs the raw statement before emitting Command.
        _deny("SQL syntax is outside the query allowlist.")


def _literal_count(node: exp.Expression) -> int:
    if not isinstance(node, exp.Literal) or not node.is_int or len(node.this) > 18:
        _deny("LIMIT and OFFSET require a nonnegative integer literal.")
    value = int(node.this)
    if value < 0:
        _deny("LIMIT and OFFSET require a nonnegative integer literal.")
    return value


def _check_nodes(tree: exp.Select, budget: QueryBudget) -> None:
    for count, node in enumerate(tree.walk(), 1):
        if count > budget.max_ast_nodes:
            raise EngineError(ErrorCode.RESOURCE, "SQL exceeds the AST node budget.")
        if type(node).__name__ not in _NODES:
            _deny("SQL contains syntax or a function outside the query allowlist.")
        if isinstance(node, exp.Identifier) and not _IDENTIFIER.fullmatch(node.name):
            _deny("Only simple identifiers are supported, optionally double quoted.")
        if isinstance(node, exp.Table) and (
            not isinstance(node.this, exp.Identifier)
            or set(node.args) - {"this", "alias", "db", "catalog"}
            or node.db
            or node.catalog
        ):
            _deny("Only unqualified registered tables and CTEs are allowed.")
        if isinstance(node, exp.Column) and (node.catalog or node.db):
            _deny("Columns may be qualified by a table alias only.")
        if isinstance(node, exp.Star) and (
            not isinstance(node.parent, exp.Count)
            or node.parent.this is not node
            or any(value is not None for value in node.args.values())
        ):
            _deny("Star is allowed only as COUNT(*); select columns explicitly.")
        if isinstance(node, exp.With) and node.args.get("recursive"):
            _deny("Recursive CTEs are outside the query allowlist.")
        if isinstance(node, exp.Join) and (node.method or node.args.get("using")):
            _deny("Use explicit JOIN conditions with ON or a CROSS JOIN.")
        if isinstance(node, exp.TableAlias) and node.args.get("columns"):
            _deny("Alias column lists are outside the query allowlist.")
        if isinstance(node, (exp.Limit, exp.Offset)):
            _literal_count(node.expression)
        if isinstance(node, exp.DataType) and node.this.name not in _CAST_TYPES:
            _deny("CAST type is outside the query allowlist.")
        if isinstance(node, exp.Var) and (
            not isinstance(
                node.parent, (exp.DateTrunc, exp.TimestampTrunc, exp.Extract)
            )
            or node.name.upper() not in _DATE_PARTS
        ):
            _deny("SQL contains a non-approved date part or variable.")


def prepare_sql(sql: str, schema: SourceSchema, budget: QueryBudget) -> str:
    """Validate against authorized columns and project every physical scan."""
    try:
        if len(sql.encode("utf-8")) > budget.max_sql_bytes:
            raise EngineError(ErrorCode.RESOURCE, "SQL exceeds the byte budget.")
        dialect = DuckDB()
        statements = _SelectParser(dialect=dialect, error_level=ErrorLevel.RAISE).parse(
            dialect.tokenize(sql), sql
        )
        if len(statements) != 1:
            _deny("Exactly one SELECT statement is allowed.")
        tree = statements[0]
        if tree is None:
            raise EngineError(ErrorCode.PARSE, "A SQL query is required.")
        if not isinstance(tree, exp.Select):
            _deny("Only SELECT is supported. Use the separate explain interface.")
        _check_nodes(tree, budget)
        visible = {
            table.name: {column.name: column.type for column in table.columns}
            for table in schema.tables
        }
        if any(cte.alias_or_name.lower() in visible for cte in tree.find_all(exp.CTE)):
            _deny("CTE names must not shadow an authorized source table.")
        physical = []
        seen = set()
        for scope in traverse_scope(tree):
            for _, (reference, source) in scope.selected_sources.items():
                if isinstance(reference, exp.Table):
                    seen.add(id(reference))
                if isinstance(source, exp.Table):
                    name = source.name.lower()
                    if name not in visible:
                        _deny("Table is outside the authorized source schema.")
                    physical.append((source, name))
        if any(id(table) not in seen for table in tree.find_all(exp.Table)):
            _deny("SQL includes a table reference without a verifiable scope.")

        # Scope binding rejects unresolved names even when a physical DuckDB table has them.
        qualify(
            tree.copy(),
            dialect="duckdb",
            schema=visible,
            expand_stars=False,
            infer_schema=False,
        )
        for table, name in physical:
            alias = table.args.get("alias") or exp.TableAlias(this=table.this.copy())
            base = exp.Table(
                this=exp.to_identifier(name, quoted=True),
                db=exp.to_identifier("main", quoted=True),
            )
            projection = exp.select(
                *(exp.column(column, quoted=True) for column in visible[name])
            ).from_(base)
            table.replace(exp.Subquery(this=projection, alias=alias.copy()))

        max_rows = budget.max_rows + 1
        if limit := tree.args.get("limit"):
            max_rows = min(max_rows, _literal_count(limit.expression))
        return tree.limit(max_rows, copy=False).sql(
            dialect="duckdb", comments=False, unsupported_level=ErrorLevel.RAISE
        )
    except UnicodeEncodeError:
        raise EngineError(ErrorCode.PARSE, "SQL must be valid UTF-8 text.") from None
    except (ParseError, TokenError):
        raise EngineError(ErrorCode.PARSE, "SQL could not be parsed.") from None
    except (OptimizeError, UnsupportedError):
        raise EngineError(
            ErrorCode.DENIED, "Columns could not be bound to the authorized schema."
        ) from None
    except RecursionError:
        raise EngineError(
            ErrorCode.RESOURCE, "SQL exceeds the supported nesting depth."
        ) from None
