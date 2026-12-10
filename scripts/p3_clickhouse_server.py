"""Run a bounded, temporary ClickHouse server on localhost as the current user."""

import argparse
import hashlib
import http.client
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import time
from pathlib import Path
from xml.etree import ElementTree as ET

_ASSET_HASH = "97b57dce7c07f8ca8735bfb4ac953317cb9a938e2938ab6154ff45dee6243556"
_VERIFIED_DERIVED_HASH = (
    "dc4c82006078b69ad25570bcf4c565a85a3725fa4e4e8de85c8bb0b7a7ca1e3c"
)


def _private(path: Path, data: str) -> None:
    with os.fdopen(
        os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w"
    ) as output:
        output.write(data)


def _elements(parent, **elements):
    for name, value in elements.items():
        ET.SubElement(parent, name).text = str(value)


def configure(root: Path, port: int, tcp_port: int) -> None:
    root.mkdir(mode=0o700)
    password_reader = secrets.token_hex(24)
    password_admin = secrets.token_hex(24)
    system = ET.Element("clickhouse")
    log = ET.SubElement(system, "logger")
    _elements(
        log,
        level="information",
        log=root / "server.log",
        errorlog=root / "server-error.log",
        size="10M",
        count=2,
        console="0",
    )
    _elements(
        system,
        listen_host="127.0.0.1",
        http_port=port,
        tcp_port=tcp_port,
        timezone="UTC",
        path=str(root / "store") + "/",
        tmp_path=str(root / "tmp") + "/",
        user_files_path=str(root / "user_files") + "/",
        format_schema_path=str(root / "format_schemas") + "/",
        users_config=str(root / "users.xml"),
        access_control_path=str(root / "access") + "/",
        max_server_memory_usage=1024**3,
        max_connections=24,
        mark_cache_size=64 * 1024**2,
        uncompressed_cache_size=0,
        background_pool_size=4,
        background_schedule_pool_size=8,
        background_buffer_flush_schedule_pool_size=2,
        background_message_broker_schedule_pool_size=2,
        background_distributed_schedule_pool_size=2,
        background_move_pool_size=2,
        background_fetches_pool_size=2,
        background_common_pool_size=2,
        background_merges_mutations_concurrency_ratio=1,
        max_thread_pool_size=256,
        max_concurrent_queries=4,
        keep_alive_timeout=2,
        send_crash_reports=0,
    )
    whitelist = ET.SubElement(system, "remote_url_allow_hosts")
    ET.SubElement(whitelist, "host").text = "disabled.invalid"
    merge = ET.SubElement(system, "merge_tree")
    _elements(
        merge,
        number_of_free_entries_in_pool_to_execute_mutation=1,
        number_of_free_entries_in_pool_to_execute_optimize_entire_partition=1,
        number_of_free_entries_in_pool_to_lower_max_size_of_merge=1,
    )
    _private(root / "server.xml", ET.tostring(system, encoding="unicode"))

    settings = ET.Element("clickhouse")
    profiles = ET.SubElement(settings, "profiles")
    _elements(ET.SubElement(profiles, "default"), log_queries=0, max_threads=2)
    # The reader's readonly profile is server-owned. Smaller test profiles have
    # the same privileges and differ only by the budget under test.
    for profile, timeout, memory in (
        ("agent", 30, 256),
        ("agent_fast", 1, 256),
        ("agent_small", 30, 4),
    ):
        _elements(
            ET.SubElement(profiles, profile),
            readonly=1,
            allow_ddl=0,
            allow_introspection_functions=0,
            log_queries=0,
            max_threads=2,
            max_memory_usage=memory * 1024**2,
            max_execution_time=timeout,
            timeout_before_checking_execution_speed=0,
            max_result_rows=201,
            max_result_bytes=1024**2,
            result_overflow_mode="throw",
            max_rows_to_read=12_000_000,
            max_bytes_to_read=256 * 1024**2,
            read_overflow_mode="throw",
            join_use_nulls=1,
            join_algorithm="hash",
            max_bytes_before_external_group_by=0,
            max_bytes_before_external_sort=0,
            max_bytes_ratio_before_external_group_by=0,
            max_bytes_ratio_before_external_sort=0,
            count_distinct_implementation="uniqExact",
            output_format_json_quote_64bit_integers=0,
            output_format_json_quote_decimals=1,
        )
    user = ET.SubElement(ET.SubElement(settings, "users"), "default")
    _elements(
        user,
        password_sha256_hex=hashlib.sha256(password_admin.encode()).hexdigest(),
        profile="default",
        quota="default",
        access_management=1,
    )
    _elements(ET.SubElement(user, "networks"), ip="127.0.0.1")
    _elements(ET.SubElement(ET.SubElement(settings, "quotas"), "default"))
    _private(root / "users.xml", ET.tostring(settings, encoding="unicode"))
    _private(
        root / "local.json",
        json.dumps(
            {
                "port": port,
                "tcp_port": tcp_port,
                "admin_password": password_admin,
                "reader_password": password_reader,
            }
        ),
    )


def _healthy(port: int) -> bool:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        conn.request("GET", "/ping")
        response = conn.getresponse()
        return response.status == 200 and response.read(16).strip() == b"Ok."
    except OSError:
        return False
    finally:
        conn.close()


def _bootstrap(root: Path, port: int) -> None:
    settings = json.loads((root / "local.json").read_text())
    hashed = hashlib.sha256(settings["reader_password"].encode()).hexdigest()
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        for name, profile in (
            ("dp_reader", "agent"),
            ("dp_timed", "agent_fast"),
            ("dp_small", "agent_small"),
        ):
            conn.request(
                "POST",
                "/",
                f"CREATE USER {name} IDENTIFIED WITH sha256_hash BY '{hashed}' "
                f"HOST IP '127.0.0.1' SETTINGS PROFILE '{profile}'",
                {
                    "X-ClickHouse-User": "default",
                    "X-ClickHouse-Key": settings["admin_password"],
                },
            )
            response = conn.getresponse()
            response.read()
            if response.status != 200:
                raise RuntimeError(
                    f"ClickHouse could not provision readonly account {name}."
                )
    finally:
        conn.close()


def _guard(pid: int) -> tuple[dict[int, int], int]:
    processes = subprocess.check_output(
        ["/bin/ps", "-axo", "pid=,ppid=,rss="], text=True
    ).splitlines()
    records = [tuple(map(int, line.split())) for line in processes if line.strip()]
    tracked = {pid}
    while (
        children := {child for child, owner, _ in records if owner in tracked} - tracked
    ):
        tracked.update(children)
    rss = {child: kib * 1024 for child, _, kib in records if child in tracked}
    if not rss:
        raise RuntimeError("ClickHouse process exited before the resource sample.")
    pressure = subprocess.check_output(["memory_pressure"], text=True)
    match = re.search(r"System-wide memory free percentage: (\d+)%", pressure)
    if not match:
        raise RuntimeError("Cannot measure system memory pressure.")
    return rss, int(match[1])


def _check_resume(root: Path, port: int, tcp_port: int) -> None:
    if root.stat().st_mode & 0o077:
        raise ValueError("Resume requires a private instance directory.")
    for filename in ("local.json", "server.xml", "users.xml", "ready"):
        path = root / filename
        if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
            raise ValueError("Resume requires the original private instance files.")
    stored = ET.parse(root / "server.xml").getroot()
    expected = {
        "listen_host": "127.0.0.1",
        "http_port": str(port),
        "tcp_port": str(tcp_port),
        "path": str(root / "store") + "/",
        "users_config": str(root / "users.xml"),
        "access_control_path": str(root / "access") + "/",
    }
    if any(
        [node.text for node in stored.findall(key)] != [value]
        for key, value in expected.items()
    ):
        raise ValueError("Stored instance differs from the original local binding.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--port", type=int, default=18123)
    parser.add_argument("--tcp-port", type=int, default=19000)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    binary, root = args.binary.resolve(), args.directory.resolve()
    with binary.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    if digest == _VERIFIED_DERIVED_HASH:
        subprocess.run(
            ["/usr/bin/codesign", "--verify", "--strict", binary], check=True
        )
    elif digest != _ASSET_HASH:
        parser.error(
            "Binary differs from the verified release and its first-run output."
        )
    if _healthy(args.port):
        parser.error("Requested HTTP port already has a ClickHouse listener.")
    if shutil.disk_usage(root.parent).free < 5 * 1024**3:
        parser.error("The local experiment requires at least 5 GiB free on disk.")
    if args.resume:
        _check_resume(root, args.port, args.tcp_port)
    else:
        configure(root, args.port, args.tcp_port)
    if digest == _ASSET_HASH:
        binary = Path(shutil.copy2(binary, root / "clickhouse"))
    stop = False

    def request_stop(*_):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    with (
        (root / "startup.log").open("a") as log,
        (root / "resources.jsonl").open("a") as monitor,
    ):
        server = subprocess.Popen(
            [str(binary), "server", "--config-file", str(root / "server.xml")],
            cwd=root,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 30
            while server.poll() is None and time.monotonic() < deadline and not stop:
                if _healthy(args.port):
                    break
                time.sleep(0.2)
            else:
                raise RuntimeError(
                    "ClickHouse failed to become ready. Inspect startup.log."
                )
            if args.resume:
                (root / "ready").write_text(str(server.pid))
            else:
                _bootstrap(root, args.port)
                _private(root / "ready", str(server.pid))
            print(
                f"ClickHouse ready on 127.0.0.1:{args.port}; PID {server.pid}",
                flush=True,
            )
            while not stop and server.poll() is None:
                processes, availability = _guard(server.pid)
                rss = max(processes.values())
                print(
                    json.dumps(
                        {
                            "rss_bytes": rss,
                            "process_rss_bytes": processes,
                            "system_free_memory_pct": availability,
                            "epoch_seconds": time.time(),
                        }
                    ),
                    file=monitor,
                    flush=True,
                )
                if (
                    sum(processes.values()) > 1536 * 1024**2
                    or availability < 20
                    or shutil.disk_usage(root).free < 5 * 1024**3
                ):
                    raise RuntimeError("ClickHouse stopped at the host resource guard.")
                time.sleep(1)
        finally:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()
            print(
                f"ClickHouse reaped; HTTP listening={_healthy(args.port)}", flush=True
            )


if __name__ == "__main__":
    main()
