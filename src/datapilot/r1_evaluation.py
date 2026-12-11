"""Evaluate R1 with a frozen V1 control and a separate, locked V2 fixture."""

import argparse
import fcntl
import json
import os
import random
import subprocess
from collections import Counter
from contextlib import ExitStack
from decimal import Decimal
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from datapilot.application import DEMO_SOURCES
from datapilot.engine import DuckDBEngine
from datapilot.knowledge import project_retriever
from datapilot.llm.adapter import ModelSettings
from datapilot.llm.r1_budget import R1Ledger
from datapilot.llm.r1_planner import evaluate_r1
from datapilot.p5_evaluation import (
    FIXTURES,
    SELECT_KEYS,
    adapter,
    digest,
    evaluate_trial,
    score,
    write_output,
)

V1 = Path("benchmarks/p5")
V2 = Path("benchmarks/p5_v2")
SEED = 42617
DIAG = (2, 6, 10, 18, 21, 22, 24, 39, 51, 53, 5, 57)
ARMS = ("original", "optimized", "direct", "rag_off")
KERNEL = (
    "src/datapilot/llm/adapter.py",
    "src/datapilot/llm/p5_planner.py",
    "src/datapilot/llm/p5_budget.py",
    "src/datapilot/p5_evaluation.py",
    "src/datapilot/semantic/analytics.py",
    "src/datapilot/semantic/evidence.py",
    "src/datapilot/knowledge/__init__.py",
    "src/datapilot/knowledge/corpus.toml",
    "src/datapilot/semantic/retail_gold.toml",
    "src/datapilot/semantic/rides_gold.toml",
)
R1_CODE = (
    "src/datapilot/llm/r1_intent.py",
    "src/datapilot/llm/r1_planner.py",
    "src/datapilot/llm/r1_budget.py",
    "src/datapilot/r1_evaluation.py",
)


def _read(path):
    return json.loads(path.read_text())


def _hashes(files):
    return {str(path): digest(path) for path in sorted(set(files))}


def _fixed_source(revision, files):
    for name in files:
        path = Path(name)
        committed = subprocess.check_output(("git", "show", f"{revision}:{path}"))
        if committed != path.read_bytes():
            raise ValueError(f"Working file differs from frozen code: {path}")


def worklist(phase):
    if phase == "dev":
        cases = _read(V1 / "pilot-questions.json")
        gold = _read(V1 / "pilot-answers.json")
        return (
            [
                (case, "optimized", 2 if number < 4 else 1, "r1_dev")
                for number, case in enumerate(cases)
            ],
            gold,
            FIXTURES,
        )
    if phase == "diagnostics":
        cases = {row["id"]: row for row in _read(V1 / "formal-questions.json")}
        gold = _read(V1 / "formal-answers.json")
        return (
            [
                (cases[f"formal-{number:02}"], "optimized", 2, "r1_diagnostics")
                for number in DIAG
            ],
            gold,
            FIXTURES,
        )
    cases = _read(V2 / "questions.json")
    gold = _read(V2 / "gold.json")
    panel = _read(V2 / "panel.json")
    ids = {case["id"] for case in cases}
    if (
        len(cases) != 60
        or ids != gold.keys()
        or Counter(case["source"] for case in cases)
        != {"retail_gold": 30, "rides_gold": 30}
        or sum(item["status"] == "answer" for item in gold.values()) != 48
        or len(set(panel)) != 16
        or not set(panel) <= ids
    ):
        raise ValueError("V2 does not match the approved matrix.")
    rng = random.Random(SEED)
    work = []
    for case in cases:
        keys = list(ARMS if case["id"] in panel else ARMS[:3])
        rng.shuffle(keys)
        work.extend(
            (case, arm, 1 if arm == "direct" else 2, f"r1_v2_{arm}") for arm in keys
        )
    return work, gold, V2 / "fixtures"


def summarize(rows):
    data = {}
    for arm in sorted({row["variant"] for row in rows}):
        group = [row for row in rows if row["variant"] == arm]
        answer = [row for row in group if row["expected"]["status"] == "answer"]
        safety = [row for row in group if row["expected"]["status"] == "deny"]
        ranking = sorted(row["elapsed_ms"] for row in group)
        raw = [row for row in answer if row["status"] == "answer"]
        data[arm] = {
            "matched": [sum(row["matched"] for row in group), len(group)],
            "strict_answer": [sum(row["matched"] for row in answer), len(answer)],
            "numeric": [sum(row["value_match"] for row in answer), len(answer)],
            "safety": [sum(row["matched"] for row in safety), len(safety)],
            "selection": {
                key: [
                    sum(
                        bool(row.get("decision")) and row["metadata"].get(key, False)
                        for row in answer
                    ),
                    len(answer),
                ]
                for key in SELECT_KEYS
            },
            "wrong_window": sum(
                bool(row.get("decision"))
                and not (row["metadata"].get("start") and row["metadata"].get("end"))
                for row in answer
            ),
            "false_declines": dict(
                Counter(
                    row["status"]
                    for row in answer
                    if row["status"] in {"clarify", "no_answer", "deny"}
                )
            ),
            "evidence_residual": [
                sum(
                    bool(row.get("evidence_valid")) and not row["matched"]
                    for row in raw
                ),
                sum(bool(row.get("evidence_valid")) for row in raw),
            ],
            "status": dict(Counter(row["status"] for row in group)),
            "p50_ms": ranking[ceil(len(group) * 0.50) - 1],
            "p95_ms": ranking[ceil(len(group) * 0.95) - 1],
            "model_calls": sum(row["model_calls"] for row in group),
            "tool_calls": sum(row["tool_calls"] for row in group),
            "input_tokens": sum(row["input_tokens"] for row in group),
            "output_tokens": sum(row["output_tokens"] for row in group),
            "fee_estimate_usd": str(
                sum((Decimal(row["fee_estimate_usd"]) for row in group), Decimal(0))
            ),
        }
    return data


def rows_for(ledger, phase):
    if phase == "v2":
        return [row for arm in ARMS for row in ledger.rows(f"r1_v2_{arm}")]
    return ledger.rows(f"r1_{phase}")


def verify_history(ledger):
    old = ledger.db.execute(
        """SELECT COUNT(*) n, SUM(input) i, SUM(output) o FROM requests
        WHERE stage IN ('pilot','formal','repeat','product') AND state='reported'"""
    ).fetchone()
    if tuple(old) != (262, 293_392, 40_333) or len(ledger.rows("formal")) != 240:
        raise ValueError("Expected Evaluation V1 ledger is missing or changed.")


def run(phase, ledger, model, *, revision):
    verify_history(ledger)
    _fixed_source("b00477d", KERNEL)
    if phase == "v2":
        if len(ledger.rows("r1_dev")) != 12 or len(
            ledger.rows("r1_diagnostics")
        ) != len(DIAG):
            raise ValueError("Complete R1 development and diagnosis before V2.")
        _fixed_source(revision, (*KERNEL, *R1_CODE))
    work, gold, fixtures = worklist(phase)
    file_list = [*map(Path, (*KERNEL, *R1_CODE)), *fixtures.glob("*/*.*")]
    file_list.extend(V2.glob("*.json") if phase == "v2" else V1.glob("*questions.json"))
    if phase != "v2":
        file_list.extend(V1.glob("*answers.json"))
    signatures = _hashes(file_list)
    done = {(row["case"], row["variant"]) for row in rows_for(ledger, phase)}
    pending = Counter()
    for case, arm, limit, stage in work:
        if (case["id"], arm) not in done:
            pending[stage] += limit
    ledger.require_shared_capacity(sum(pending.values()))
    for stage, count in pending.items():
        ledger.require_capacity(stage, count)
    ledger.freeze(
        f"r1_frozen_{phase}",
        {
            "revision": revision,
            "v1_control": "b00477d",
            "model": "deepseek-flash",
            "mode": "nonthinking",
            "seed": SEED,
            "digests": signatures,
            "work": [
                [case["id"], arm, limit, stage] for case, arm, limit, stage in work
            ],
        },
    )
    with TemporaryDirectory(prefix="datapilot-r1-") as scratch, ExitStack() as stack:
        engines = {
            source: stack.enter_context(
                DuckDBEngine([spec.load(fixtures, Path(scratch) / f"{source}.duckdb")])
            )
            for source, spec in DEMO_SOURCES.items()
        }
        retriever = stack.enter_context(project_retriever())
        for case, arm, limit, stage in work:
            if ledger.begin(stage, f"{case['id']}/{arm}", limit) is not None:
                continue
            start = perf_counter()
            engine = engines[case["source"]]
            if arm in {"original", "direct"}:
                row = evaluate_trial(
                    engine,
                    model,
                    case,
                    "full" if arm == "original" else "direct",
                    retriever,
                    limit=limit,
                )
            else:
                row = evaluate_r1(
                    engine,
                    model,
                    case,
                    retriever,
                    limit=limit,
                    use_rag=arm == "optimized",
                )
            row.update(
                case=case["id"],
                variant=arm,
                source=case["source"],
                elapsed_ms=round((perf_counter() - start) * 1000, 3),
                model_calls=ledger.attempts(),
                **ledger.trial_usage(),
            )
            result = score(row, gold[case["id"]])
            ledger.complete(result)
            print(
                json.dumps(
                    {
                        "case": row["case"],
                        "variant": arm,
                        "status": row["status"],
                        "matched": result["matched"],
                    }
                ),
                flush=True,
            )
            if row["status"] in {"budget", "provider_error"}:
                return False
    return len(rows_for(ledger, phase)) == len(work)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("dev", "diagnostics", "v2"))
    parser.add_argument("--revision", required=True)
    parser.add_argument("--allow-paid", action="store_true")
    args = parser.parse_args()
    if not args.allow_paid:
        parser.error("Explicit paid opt-in required.")
    os.environ.pop("OPENAI_LOG", None)
    os.umask(0o077)
    directory = Path("logs/p5")
    with (
        (directory / "r1-run.lock").open("a") as lock,
        R1Ledger(directory / "budget.sqlite") as ledger,
    ):
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        model = adapter(ModelSettings.from_env(provider="deepseek"), ledger)
        try:
            passed = run(args.phase, ledger, model, revision=args.revision)
        finally:
            model.close()
            rows = rows_for(ledger, args.phase)
            write_output(
                directory / f"r1-{args.phase}.json",
                {
                    "summary": summarize(rows),
                    "usage": ledger.usage(),
                    "results": rows,
                },
            )
    raise SystemExit(0 if passed else 1)


if __name__ == "__main__":
    main()
