"""Minimal loopback-only transport for the local ClickHouse deployment."""

import http.client
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlencode

from datapilot.engine.models import EngineError, ErrorCode


class ClickHouseResponseError(Exception):
    def __init__(self, code: int):
        super().__init__(f"ClickHouse error code {code}.")
        self.code = code


@dataclass(frozen=True)
class ClickHouseConnection:
    port: int
    user: str
    password: str = field(repr=False)

    def __post_init__(self) -> None:
        if type(self.port) is not int or not 1024 <= self.port <= 65535:
            raise ValueError("Use a nonprivileged loopback port.")
        if not re.fullmatch(r"[a-z_]+", self.user):
            raise ValueError("Invalid ClickHouse account name.")
        if not re.fullmatch(r"[0-9a-f]{48}", self.password):
            raise ValueError("Invalid local ClickHouse credential.")

    def send(
        self,
        sql: str,
        *,
        arrow: bytes | None = None,
        query_id: str | None = None,
        timeout: float = 30,
        max_bytes: int = 1_048_576,
    ) -> bytes:
        body = sql.encode()
        if arrow is not None:
            body += b"\n" + arrow
        path = (
            "/?" + urlencode({"query_id": query_id, "wait_end_of_query": "1"})
            if query_id
            else "/"
        )
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            connection.request(
                "POST",
                path,
                body,
                {
                    "X-ClickHouse-User": self.user,
                    "X-ClickHouse-Key": self.password,
                    "Content-Type": "application/octet-stream",
                },
            )
            response = connection.getresponse()
            encoded = response.read(max_bytes + 1)
            match = re.match(rb"Code: (\d+)\.", encoded)
            header = response.getheader("X-ClickHouse-Exception-Code")
            if response.status != 200 or match or (header and header != "0"):
                code = (
                    int(header)
                    if header and header.isdigit()
                    else int(match[1])
                    if match
                    else 0
                )
                raise ClickHouseResponseError(code)
            if len(encoded) > max_bytes:
                raise EngineError(
                    ErrorCode.RESOURCE, "ClickHouse response exceeds the byte budget."
                )
            return encoded
        finally:
            connection.close()


def local_connections(
    directory: Path, *, user: str = "dp_reader"
) -> tuple[ClickHouseConnection, ClickHouseConnection]:
    path = directory / "local.json"
    if path.is_symlink() or path.stat().st_mode & 0o077:
        raise ValueError("ClickHouse local settings must be private.")
    settings = json.loads(path.read_text())
    return (
        ClickHouseConnection(settings["port"], "default", settings["admin_password"]),
        ClickHouseConnection(settings["port"], user, settings["reader_password"]),
    )
