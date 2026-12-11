"""Single-user workspace with bounded uploads and atomic immutable snapshots."""

import fcntl
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing, contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from datapilot.engine.catalog import RegisteredSource, database_stamp
from datapilot.engine.models import Column, SourceSchema, TableSchema
from datapilot.studio.specs import MIB, SQL_TYPES, SourceSpec, StudioError

_FILE_LIMIT = {"csv": 32 * MIB, "parquet": 32 * MIB, "xlsx": 16 * MIB}


@dataclass(frozen=True)
class Snapshot:
    id: str
    revision: int
    definition: SourceSpec
    profile: dict
    digests: dict
    registered: RegisteredSource


class StudioStore:
    def __init__(self, root: Path):
        self.root = root
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.uploads = root / "uploads"
        self.snapshots = root / "snapshots"
        for directory in (self.uploads, self.snapshots):
            directory.mkdir(mode=0o700, exist_ok=True)
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS uploads(id TEXT PRIMARY KEY, kind TEXT, size INTEGER, sha256 TEXT);
                CREATE TABLE IF NOT EXISTS sources(id TEXT PRIMARY KEY, label TEXT, snapshot TEXT, revision INTEGER);
                CREATE TABLE IF NOT EXISTS snapshots(id TEXT PRIMARY KEY, source TEXT, specification TEXT, profile TEXT, digests TEXT, stamp TEXT);
                CREATE TABLE IF NOT EXISTS metrics(source TEXT, metric TEXT, version INTEGER, spec TEXT, PRIMARY KEY(source,metric,version));
                CREATE TABLE IF NOT EXISTS dashboards(id TEXT, version INTEGER, spec TEXT, PRIMARY KEY(id,version));
                CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, payload TEXT);
                CREATE TABLE IF NOT EXISTS egress(source TEXT PRIMARY KEY, payload TEXT);
            """)

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.root / "studio.sqlite", timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    @contextmanager
    def import_lock(self):
        with (self.root / "import.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise StudioError("busy", "Another import is active.") from None
            if shutil.disk_usage(self.root).free < 5 * 1024 * MIB:
                raise StudioError(
                    "import_limit", "The workspace requires 5 GiB of free disk."
                )
            yield

    @contextmanager
    def query_slot(self):
        with (self.root / "query_0.lock").open("a") as first:
            try:
                fcntl.flock(first, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                with (
                    (self.root / "import.lock").open("a") as importing,
                    (self.root / "query_1.lock").open("a") as second,
                ):
                    try:
                        fcntl.flock(importing, fcntl.LOCK_SH | fcntl.LOCK_NB)
                        fcntl.flock(second, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        raise StudioError(
                            "busy", "Workspace query concurrency limit reached."
                        ) from None
                    yield
            else:
                yield

    def _storage(self, directory):
        return sum(
            path.stat().st_size for path in directory.iterdir() if path.is_file()
        )

    def add(self, stream, kind):
        if kind not in _FILE_LIMIT:
            raise StudioError("invalid_format", "Choose CSV, XLSX, or Parquet.")
        key = uuid4().hex
        path = self.uploads / key
        hashed = sha256()
        size = 0
        with self.import_lock():
            available = min(
                _FILE_LIMIT[kind],
                512 * MIB - self._storage(self.uploads),
                2048 * MIB
                - self._storage(self.uploads)
                - self._storage(self.snapshots),
            )
            try:
                with path.open("xb") as output:
                    while chunk := stream.read(128 * 1024):
                        size += len(chunk)
                        if size > available:
                            raise StudioError(
                                "import_limit",
                                "Upload or workspace byte limit exceeded.",
                            )
                        hashed.update(chunk)
                        output.write(chunk)
                if not size:
                    raise StudioError("empty_source", "The uploaded file is empty.")
                with self.db() as db:
                    db.execute(
                        "INSERT INTO uploads VALUES(?,?,?,?)",
                        (key, kind, size, hashed.hexdigest()),
                    )
            except BaseException:
                path.unlink(missing_ok=True)
                raise
        return key

    def _files(self, ids):
        files = {}
        with self.db() as db:
            for key in ids:
                if not re.fullmatch(r"[0-9a-f]{32}", key):
                    raise StudioError("invalid_source", "Unknown staged upload.")
                record = db.execute(
                    "SELECT * FROM uploads WHERE id=?", (key,)
                ).fetchone()
                path = self.uploads / key
                if record is None or not path.is_file() or path.is_symlink():
                    raise StudioError("invalid_source", "Unknown staged upload.")
                files[key] = dict(record) | {"path": str(path)}
        if sum(record["size"] for record in files.values()) > 64 * MIB:
            raise StudioError("import_limit", "Combined upload size exceeds 64 MiB.")
        return files

    @staticmethod
    def _worker(request):
        try:
            result = subprocess.run(
                [sys.executable, "-m", "datapilot.studio.import_worker"],
                input=json.dumps(request),
                text=True,
                capture_output=True,
                timeout=120,
                env={
                    k: v
                    for k, v in os.environ.items()
                    if not any(
                        marker in k.upper()
                        for marker in ("API_KEY", "TOKEN", "PASSWORD", "SECRET")
                    )
                },
            )
        except subprocess.TimeoutExpired:
            raise StudioError(
                "import_limit", "Import worker exceeded 120 seconds."
            ) from None
        if result.returncode:
            raise StudioError(
                "import_failed", "The import worker stopped before validation."
            )
        outcome = json.loads(result.stdout)
        if "error" in outcome:
            raise StudioError(outcome["error"], outcome["message"])
        return outcome

    def discard(self, key):
        with self.import_lock():
            self._files([key])
            with self.db() as db:
                db.execute("DELETE FROM uploads WHERE id=?", (key,))
            (self.uploads / key).unlink(missing_ok=True)

    def inspect(self, key, sheet=None):
        with self.import_lock():
            return self._worker(
                {"action": "inspect", "files": self._files([key]), "sheet": sheet}
            )

    def sources(self):
        with self.db() as db:
            return {
                row["id"]: row["label"]
                for row in db.execute("SELECT id,label FROM sources ORDER BY id")
            }

    def versions(self, source):
        with self.db() as db:
            return [
                row[0]
                for row in db.execute(
                    "SELECT id FROM snapshots WHERE source=? ORDER BY rowid DESC",
                    (source,),
                )
            ]

    def publish(self, spec: SourceSpec, expected_revision=0):
        files = self._files({table.file_id for table in spec.tables})
        key = uuid4().hex
        target = self.snapshots / f"{key}.duckdb"
        with (
            self.import_lock(),
            TemporaryDirectory(prefix="publish-", dir=self.root) as temporary,
        ):
            path = Path(temporary) / "stage.duckdb"
            outcome = self._worker(
                {
                    "action": "publish",
                    "files": files,
                    "spec": spec.model_dump(mode="json"),
                    "database": str(path),
                }
            )
            if (
                not path.is_file()
                or path.stat().st_size > 512 * MIB
                or (
                    self._storage(self.snapshots)
                    + self._storage(self.uploads)
                    + path.stat().st_size
                    > 2048 * MIB
                )
            ):
                raise StudioError(
                    "import_limit", "Materialized data exceeds workspace limits."
                )
            digests = {name: item["sha256"] for name, item in files.items()}
            with self.db() as db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute(
                    "SELECT revision FROM sources WHERE id=?", (spec.source_id,)
                ).fetchone()
                actual = row["revision"] if row else 0
                if actual != expected_revision:
                    raise StudioError(
                        "version_conflict", "Source revision has changed."
                    )
                os.link(path, target)
                try:
                    db.execute(
                        "INSERT INTO snapshots VALUES(?,?,?,?,?,?)",
                        (
                            key,
                            spec.source_id,
                            spec.model_dump_json(),
                            json.dumps(outcome["profile"]),
                            json.dumps(digests),
                            json.dumps(database_stamp(target)),
                        ),
                    )
                    db.execute(
                        """INSERT INTO sources VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE
                        SET label=excluded.label,snapshot=excluded.snapshot,revision=excluded.revision""",
                        (spec.source_id, spec.label, key, actual + 1),
                    )
                    db.executemany(
                        "DELETE FROM uploads WHERE id=?", [(name,) for name in files]
                    )
                    db.commit()
                except BaseException:
                    target.unlink(missing_ok=True)
                    raise
            for name in files:
                (self.uploads / name).unlink(missing_ok=True)
        return self.snapshot(spec.source_id)

    def restore(self, source, snapshot, expected_revision):
        with self.db() as db:
            row = db.execute(
                "SELECT 1 FROM snapshots WHERE id=? AND source=?", (snapshot, source)
            ).fetchone()
            if row is None:
                raise StudioError("invalid_source", "Snapshot is outside this source.")
            active = db.execute(
                "SELECT snapshot FROM sources WHERE id=?", (source,)
            ).fetchone()
            previous = db.execute(
                "SELECT specification FROM snapshots WHERE id=?", (active[0],)
            ).fetchone()
            restored = db.execute(
                "SELECT specification FROM snapshots WHERE id=?", (snapshot,)
            ).fetchone()
            current_spec = SourceSpec.model_validate_json(previous[0])
            old_spec = SourceSpec.model_validate_json(restored[0])
            if self._grants(old_spec) - self._grants(current_spec):
                raise StudioError(
                    "permission_denied", "Restore would re-enable revoked fields."
                )
            edit = db.execute(
                "UPDATE sources SET snapshot=?,revision=revision+1 WHERE id=? AND revision=?",
                (snapshot, source, expected_revision),
            )
            if edit.rowcount != 1:
                raise StudioError("version_conflict", "Source revision has changed.")
        return self.snapshot(source)

    @staticmethod
    def _grants(spec):
        return {
            (table.name, col.name)
            for table in spec.tables
            for col in table.columns
            if col.allowed
        }

    def snapshot(self, source, expected_id=None):
        with self.db() as db:
            row = db.execute(
                "SELECT s.revision,d.* FROM sources s JOIN snapshots d ON d.id=s.snapshot WHERE s.id=?",
                (source,),
            ).fetchone()
        if row is None or (expected_id is not None and row["id"] != expected_id):
            raise StudioError(
                "version_conflict", "Active snapshot is missing or has changed."
            )
        spec = SourceSpec.model_validate_json(row["specification"])
        granted = self._grants(spec)
        catalog = []
        for table in spec.tables:
            columns = tuple(
                Column(c.name, SQL_TYPES[c.type]) for c in table.columns if c.allowed
            )
            links = tuple(
                (link.field, link.parent, link.key)
                for link in spec.relations
                if link.child == table.name
                and (link.child, link.field) in granted
                and (link.parent, link.key) in granted
            )
            if columns:
                catalog.append(
                    TableSchema(
                        table.name,
                        columns,
                        table.primary_key
                        if all(
                            (table.name, key) in granted for key in table.primary_key
                        )
                        else (),
                        links,
                        table.grain,
                    )
                )
        schema = SourceSchema(source, row["id"], tuple(catalog))
        registered = RegisteredSource(
            schema,
            self.snapshots / f"{row['id']}.duckdb",
            tuple(json.loads(row["stamp"])),
        )
        return Snapshot(
            row["id"],
            row["revision"],
            spec,
            json.loads(row["profile"]),
            json.loads(row["digests"]),
            registered,
        )
