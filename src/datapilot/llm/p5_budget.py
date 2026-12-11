"""Shared, durable wire budget for the authorized P5 evaluation batches."""

import json
import sqlite3
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from datapilot.llm.deepseek_budget import VerificationBudget
from datapilot.llm.models import ModelError, ModelErrorCode

REQUEST_CAP = 482
OUTPUT_CAP = 246_784
INPUT_RESERVE = 8192
OUTPUT_RESERVE = 512
COST_CAP = Decimal("1.50")
STAGES = {"pilot": 12, "formal": 420, "repeat": 42, "product": 8}
RESERVE = VerificationBudget.estimate(INPUT_RESERVE, OUTPUT_RESERVE)
URL = "https://api.deepseek.com/chat/completions"


class P5Ledger:
    def __init__(self, path: Path):
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS requests(
                id INTEGER PRIMARY KEY,
                stage TEXT NOT NULL, trial TEXT NOT NULL, started_at TEXT NOT NULL,
                bytes INTEGER NOT NULL, state TEXT NOT NULL,
                http INTEGER, input INTEGER, output INTEGER, hits INTEGER, cost TEXT
            );
            CREATE TABLE IF NOT EXISTS trials(
                stage TEXT NOT NULL, trial TEXT NOT NULL, result TEXT NOT NULL,
                PRIMARY KEY(stage, trial)
            );
            CREATE TABLE IF NOT EXISTS manifests(
                stage TEXT PRIMARY KEY, identity TEXT NOT NULL, frozen_at TEXT NOT NULL
            );
        """)
        self.active = None
        self.trace = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.db.close()

    def usage(self) -> dict:
        records = self.db.execute("SELECT * FROM requests").fetchall()
        return {
            "attempts": len(records),
            "input": sum(row["input"] or 0 for row in records),
            "output": sum(row["output"] or 0 for row in records),
            "hits": sum(row["hits"] or 0 for row in records),
            "cost": sum((Decimal(row["cost"] or "0") for row in records), Decimal(0)),
            "stage_attempts": {
                stage: sum(row["stage"] == stage for row in records) for stage in STAGES
            },
            "uncertain": sum(row["state"] != "reported" for row in records),
        }

    def require_capacity(self, stage: str, count: int) -> None:
        usage = self.usage()
        if (
            usage["uncertain"]
            or usage["attempts"] + count > REQUEST_CAP
            or (usage["attempts"] + count) * INPUT_RESERVE > 3_948_544
            or usage["output"] + count * OUTPUT_RESERVE > OUTPUT_CAP
            or usage["cost"] + count * RESERVE > COST_CAP
            or usage["stage_attempts"][stage] + count > STAGES[stage]
        ):
            raise ModelError(ModelErrorCode.BUDGET)

    def freeze(self, stage: str, identity: dict) -> None:
        encoded = json.dumps(identity, sort_keys=True, ensure_ascii=False)
        self.db.execute(
            "INSERT OR IGNORE INTO manifests VALUES (?,?,?)",
            (stage, encoded, datetime.now(timezone.utc).isoformat()),
        )
        if (
            encoded
            != self.db.execute(
                "SELECT identity FROM manifests WHERE stage=?", (stage,)
            ).fetchone()[0]
        ):
            raise ValueError("Existing ledger has a different run manifest.")

    def begin(self, stage: str, trial: str, limit: int):
        self.trace = (stage, trial, limit)
        self.active = None
        row = self.db.execute(
            "SELECT result FROM trials WHERE stage=? AND trial=?", (stage, trial)
        ).fetchone()
        if row:
            return json.loads(row[0])
        if self.attempts():
            raise ValueError(
                "Interrupted trial has a recorded request. Reconcile before resuming."
            )
        return None

    def attempts(self):
        return self.db.execute(
            "SELECT COUNT(*) FROM requests WHERE stage=? AND trial=?", self.trace[:2]
        ).fetchone()[0]

    def complete(self, result: dict):
        self.db.execute(
            "INSERT INTO trials VALUES (?, ?, ?)",
            (*self.trace[:2], json.dumps(result, ensure_ascii=False)),
        )

    def trial_usage(self):
        records = self.db.execute(
            "SELECT * FROM requests WHERE stage=? AND trial=?", self.trace[:2]
        ).fetchall()
        return {
            "input_tokens": sum(row["input"] or 0 for row in records),
            "output_tokens": sum(row["output"] or 0 for row in records),
            "cache_hit_tokens": sum(row["hits"] or 0 for row in records),
            "fee_estimate_usd": str(
                sum((Decimal(row["cost"] or "0") for row in records), Decimal(0))
            ),
            "http_statuses": [row["http"] for row in records],
            "request_sizes": [row["bytes"] for row in records],
        }

    def rows(self, stage: str) -> list[dict]:
        return [
            json.loads(row[0])
            for row in self.db.execute(
                "SELECT result FROM trials WHERE stage=? ORDER BY rowid", (stage,)
            )
        ]

    def before(self, request):
        if self.trace is None:
            raise ModelError(ModelErrorCode.BUDGET)
        stage, trial, limit = self.trace
        payload = json.loads(request.content)
        if (
            request.method != "POST"
            or str(request.url) != URL
            or len(request.content) > INPUT_RESERVE
            or payload.get("model") != "deepseek-flash"
            or payload.get("thinking") != {"type": "disabled"}
            or payload.get("max_tokens") != OUTPUT_RESERVE
        ):
            raise ModelError(ModelErrorCode.BUDGET)
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self.require_capacity(stage, 1)
            if self.attempts() >= limit:
                raise ModelError(ModelErrorCode.BUDGET)
            self.active = self.db.execute(
                """INSERT INTO requests(stage,trial,started_at,bytes,state)
                VALUES (?,?,?,?,'reserved')""",
                (
                    stage,
                    trial,
                    datetime.now(timezone.utc).isoformat(),
                    len(request.content),
                ),
            ).lastrowid
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def after(self, response):
        if self.active is None:
            raise ModelError(ModelErrorCode.BUDGET)
        if response.status_code != 200:
            self.db.execute(
                "UPDATE requests SET state='http_error',http=? WHERE id=?",
                (response.status_code, self.active),
            )
            return
        response.read()
        try:
            usage = response.json()["usage"]
            used_in = usage["prompt_tokens"]
            used_out = usage["completion_tokens"]
            hits = usage.get("prompt_cache_hit_tokens", 0)
            if not all(type(n) is int for n in (used_in, used_out, hits)):
                raise ValueError
            if not 0 <= hits <= used_in or used_out < 0:
                raise ValueError
        except (KeyError, ValueError, TypeError):
            self.db.execute(
                "UPDATE requests SET state='usage_missing',http=200 WHERE id=?",
                (self.active,),
            )
            raise ModelError(ModelErrorCode.PROVIDER) from None
        over = used_in > INPUT_RESERVE or used_out > OUTPUT_RESERVE
        self.db.execute(
            """UPDATE requests SET state=?,http=200,input=?,output=?,hits=?,cost=?
            WHERE id=?""",
            (
                "over_cap" if over else "reported",
                used_in,
                used_out,
                hits,
                str(VerificationBudget.estimate(used_in, used_out, hits)),
                self.active,
            ),
        )
        self.active = None
        if over:
            raise ModelError(ModelErrorCode.BUDGET)
