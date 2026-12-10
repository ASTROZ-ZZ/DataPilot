from dataclasses import dataclass, field
from enum import StrEnum
from hashlib import sha256
from math import isfinite
from typing import Protocol


class ErrorCode(StrEnum):
    PARSE = "parse_error"
    DENIED = "permission_denied"
    SOURCE = "source_error"
    EXECUTION = "execution_error"
    TIMEOUT = "query_timeout"
    CANCELLED = "query_cancelled"
    RESOURCE = "resource_limit"


class QueryStatus(StrEnum):
    OK = "ok"
    REJECTED = "rejected"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"
    FAILED = "failed"


class EngineError(Exception):
    def __init__(self, code: ErrorCode, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class QueryError:
    code: ErrorCode
    message: str
    retryable: bool = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "retryable", self.code in {ErrorCode.EXECUTION, ErrorCode.TIMEOUT}
        )


@dataclass(frozen=True)
class QueryBudget:
    max_rows: int = 200
    timeout_s: float = 30
    memory_mib: int = 256
    threads: int = 2
    max_sql_bytes: int = 16_384
    max_ast_nodes: int = 512
    max_result_bytes: int = 1_048_576
    execution_timeout_s: float | None = None

    temp_disk_bytes: int = field(default=0, init=False)

    def __post_init__(self) -> None:
        for name, lower, upper in (
            ("max_rows", 1, 10_000),
            ("memory_mib", 1, 2048),
            ("threads", 1, 4),
            ("max_sql_bytes", 1, 65_536),
            ("max_ast_nodes", 1, 2048),
            ("max_result_bytes", 1, 8_388_608),
        ):
            value = getattr(self, name)
            if type(value) is not int or not lower <= value <= upper:
                raise ValueError(f"{name} must be an integer in [{lower}, {upper}]")
        if not isfinite(self.timeout_s) or not 0 < self.timeout_s <= 120:
            raise ValueError("timeout_s must be within (0, 120]")
        if self.execution_timeout_s is not None and (
            not isfinite(self.execution_timeout_s)
            or not 0 < self.execution_timeout_s <= self.timeout_s
        ):
            raise ValueError("execution_timeout_s must fit within the total deadline")


@dataclass(frozen=True)
class Column:
    name: str
    type: str


@dataclass(frozen=True)
class TableSchema:
    name: str
    columns: tuple[Column, ...]
    primary_key: tuple[str, ...]
    foreign_keys: tuple[tuple[str, str, str], ...]
    grain: str


@dataclass(frozen=True)
class SourceSchema:
    source_id: str
    snapshot_id: str
    tables: tuple[TableSchema, ...]


@dataclass(frozen=True)
class QueryRequest:
    source_id: str
    sql: str


def sql_fingerprint(sql: str) -> str:
    return sha256(sql.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class WorkerSettings:
    access_mode: str
    enable_external_access: bool
    autoinstall_known_extensions: bool
    autoload_known_extensions: bool
    lock_configuration: bool
    memory_limit: str
    threads: int
    max_temp_directory_size: str
    disabled_filesystems: str
    uid: int
    effective_uid: int


@dataclass(frozen=True)
class QueryEvidence:
    query_id: str
    source_id: str
    snapshot_id: str | None
    status: QueryStatus
    operation: str
    started_at: str
    elapsed_ms: float
    original_sql_sha256: str | None
    authorized_sql_sha256: str | None
    executed_sql_sha256: str | None
    returned_rows: int
    truncated: bool
    budget: QueryBudget
    execution_started: bool
    worker_pid: int | None
    worker_exit_code: int | None
    worker_settings: WorkerSettings | None
    error: QueryError | None
    backend: str = "duckdb"
    engine_statistics: dict[str, int | float] | None = None


@dataclass(frozen=True)
class QueryResult:
    columns: tuple[Column, ...]
    rows: tuple[tuple[object, ...], ...]
    evidence: QueryEvidence


class Engine(Protocol):
    def inspect_schema(self, source_id: str) -> SourceSchema: ...
    def validate(self, request: QueryRequest) -> None: ...
    def execute_readonly(self, request: QueryRequest) -> QueryResult: ...
    def explain(self, request: QueryRequest) -> QueryResult: ...

    def cancel(self) -> bool: ...
    def close(self) -> None: ...
