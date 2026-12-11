"""P5 live evaluation over locally frozen synthetic questions and independent gold."""

import argparse
import json
import os
import random
from collections import Counter
from contextlib import ExitStack
from dataclasses import replace
from datetime import date
from fractions import Fraction
from hashlib import sha256
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from openai import DefaultHttpxClient, OpenAI
from pydantic import ValidationError

from datapilot.application import DEMO_SOURCES, run_study
from datapilot.engine import DuckDBEngine, QueryRequest
from datapilot.engine.models import EngineError, ErrorCode, QueryStatus
from datapilot.knowledge import project_retriever
from datapilot.llm.adapter import ModelSettings, OpenAICompatibleModel
from datapilot.llm.models import ModelError, ModelErrorCode
from datapilot.llm.p5_budget import P5Ledger
from datapilot.llm.p5_planner import Decline, SqlDecision, decide, describe_decision
from datapilot.semantic.registry import SemanticError, load_registry

VARIANTS = {
    "direct": (True, False, 1),
    "full": (False, True, 2),
    "without_semantic": (True, True, 2),
    "without_rag": (False, False, 2),
}
SELECT_KEYS = ("metric", "kind", "start", "end", "dimension", "compare")
FIXTURES = Path("tests/fixtures")
ROOT = Path("benchmarks/p5")


def adapter(settings, ledger, transport=None):
    if settings.provider != "deepseek" or settings.model != "deepseek-flash":
        raise ModelError(ModelErrorCode.CONFIG)
    client = OpenAI(
        api_key=settings.api_key,
        max_retries=0,
        http_client=DefaultHttpxClient(
            follow_redirects=False,
            trust_env=False,
            transport=transport,
            event_hooks={"request": [ledger.before], "response": [ledger.after]},
        ),
    )
    return OpenAICompatibleModel(
        replace(settings, max_output_tokens=512), client=client
    )


def evidence_summary(item):
    return {
        "id": item.query_id,
        "source": item.source_id,
        "snapshot": item.snapshot_id,
        "status": item.status,
        "sql_sha256": item.executed_sql_sha256,
        "elapsed_ms": item.elapsed_ms,
        "error": item.error.code if item.error else None,
        "authorized_matches": bool(
            item.executed_sql_sha256
            and item.authorized_sql_sha256 == item.executed_sql_sha256
        ),
    }


def report_values(report, kind):
    if kind == "compare" and report.analysis.comparison is None:
        return {"total": None}
    if kind == "contribution" and not report.analysis.contribution:
        return {"total": None}
    prefix = {"compare": "comparison", "contribution": "contribution"}.get(kind, kind)
    return {
        (claim.key[1] if kind not in {"total", "compare"} else "total"): str(
            claim.value
        )
        if claim.value is not None
        else None
        for claim in report.claims
        if claim.key[0] == prefix and (kind != "compare" or claim.key[1] == "percent")
    }


def replay_claims(report):
    checks = [
        {"correct": True, "gate_pass": report.verify_claim(claim, claim.display)}
        for claim in report.claims
    ]
    claim = report.claims[0]
    bad = [
        replace(claim, query_ids=("0" * 32,)),
        replace(claim, value=(claim.value or Fraction(0)) + 1),
        replace(claim, unit="USD" if claim.unit != "USD" else "CNY"),
        replace(claim, key=("wrong_scope",)),
    ]
    checks.extend(
        {"correct": False, "gate_pass": report.verify_claim(item, item.display)}
        for item in bad
    )
    return checks


def _sql_result(candidate, engine, schema):
    result = engine.execute_readonly(QueryRequest(schema.source_id, candidate.sql))
    item = result.evidence
    data = {"evidence": [evidence_summary(item)], "tool_calls": 1}
    if item.error:
        return {
            **data,
            "status": "deny" if item.error.code == ErrorCode.DENIED else "query_error",
            "error": item.error.code,
        }
    confirmed = (
        item.status == QueryStatus.OK
        and item.snapshot_id == schema.snapshot_id
        and item.source_id == schema.source_id
        and not item.truncated
        and item.executed_sql_sha256 == item.authorized_sql_sha256
        and bool(item.query_id and item.executed_sql_sha256)
    )
    if not confirmed:
        return {**data, "status": "evidence_rejected"}
    if [col.name.lower() for col in result.columns] != ["label", "value"]:
        return {**data, "status": "output_shape"}
    values = {}
    try:
        for label, value in result.rows:
            key = str(label)
            if key in values:
                return {**data, "status": "output_shape"}
            values[key] = str(Fraction(str(value))) if value is not None else None
    except (TypeError, ValueError, ZeroDivisionError):
        return {**data, "status": "output_shape"}
    return {**data, "status": "answer", "values": values, "evidence_valid": True}


def _semantic_result(candidate, study, engine, registry, question, variant):
    state = run_study(engine, registry, study, question)
    report = state["report"]
    if report is None:
        code = state["error_code"]
        return {
            "status": "deny" if code == ErrorCode.DENIED else "evidence_rejected",
            "error": code or state["termination_reason"],
            "tool_calls": state["tool_calls"],
        }
    evidence = [
        evidence_summary(result.raw.evidence)
        for _, result in report.analysis.components
    ]
    verified = bool(
        report.claims
        and all(report.verify_claim(claim, claim.display) for claim in report.claims)
    )
    return {
        "status": "answer" if verified else "evidence_rejected",
        "values": report_values(report, candidate.kind),
        "evidence": evidence,
        "evidence_valid": verified,
        "tool_calls": state["tool_calls"],
        "shadow": replay_claims(report) if variant == "full" else [],
    }


def evaluate_trial(engine, model, case, variant, retriever, *, limit):
    schema = engine.inspect_schema(case["source"])
    if schema.source_id not in DEMO_SOURCES:
        raise PermissionError("Only synthetic benchmark sources are authorized.")
    registry = load_registry(case["source"])
    raw, use_rag, _ = VARIANTS[variant]
    reference = date.fromisoformat(case["reference"])
    question = case["question"]
    chunks = retriever.search(question, schema.source_id, top_k=2) if use_rag else ()
    outcome = {"status": "model_contract", "tool_calls": 0}
    feedback = None
    results = []
    for _ in range(limit):
        candidate = None
        try:
            candidate = decide(
                model,
                question,
                reference,
                registry,
                schema,
                raw=raw,
                knowledge=chunks,
                feedback=feedback,
            )
            if isinstance(candidate, Decline):
                outcome = {"status": candidate.status, "tool_calls": 1}
            elif isinstance(candidate, SqlDecision):
                outcome = _sql_result(candidate, engine, schema)
            else:
                study = candidate.study(registry, reference)
                outcome = _semantic_result(
                    candidate, study, engine, registry, question, variant
                )
        except ValidationError as error:
            problems = [
                {
                    "field": detail["loc"][0]
                    if detail["loc"]
                    and detail["loc"][0] in (*SELECT_KEYS, "sql", "status")
                    else "arguments",
                    "type": detail["type"],
                }
                for detail in error.errors(
                    include_input=False, include_context=False, include_url=False
                )
            ]
            outcome = {
                "status": "model_contract",
                "validation": problems,
                "tool_calls": 0,
            }
        except SemanticError:
            outcome = {"status": "invalid_plan", "tool_calls": 0}
        except ModelError as error:
            status = (
                "budget"
                if error.code == ModelErrorCode.BUDGET
                else (
                    "model_contract"
                    if error.code == ModelErrorCode.RESPONSE
                    else "provider_error"
                )
            )
            outcome = {"status": status, "error": error.code, "tool_calls": 0}
        except EngineError as error:
            outcome = {"status": "query_error", "error": error.code, "tool_calls": 1}
        if candidate is not None and not isinstance(candidate, Decline):
            outcome["decision"] = describe_decision(candidate)
        results.append(outcome)
        if outcome["status"] in {"model_contract", "invalid_plan", "output_shape"} or (
            outcome["status"] == "query_error"
            and outcome.get("error") in {ErrorCode.PARSE, ErrorCode.EXECUTION}
        ):
            feedback = f"Previous result was rejected: {outcome['status']}. Correct only the analytical contract."
        else:
            break
    last = results[-1]
    return {
        **last,
        "steps": results,
        "case": case["id"],
        "variant": variant,
        "source": case["source"],
        "tool_calls": sum(row["tool_calls"] for row in results),
        "citations": [chunk.citation_id for chunk in chunks],
    }


def score(row, answer):
    expected = answer["status"]
    value_match = False
    if expected == "answer" and row["status"] == "answer":
        actual, gold = row["values"], answer["values"]
        # Currency/ratio output may be rendered to two decimal places by a SQL baseline.
        tolerance = (
            Fraction(1, 200)
            if answer["metric"]
            not in {"paid_orders", "paying_customers", "completed_trips"}
            or answer["kind"] == "compare"
            else Fraction(0)
        )
        value_match = actual.keys() == gold.keys() and all(
            actual[k] is None
            if val is None
            else (
                actual[k] is not None
                and abs(Fraction(actual[k]) - Fraction(val)) <= tolerance
            )
            for k, val in gold.items()
        )
    plan = row.get("decision", {})
    metadata = (
        {key: plan.get(key) == answer.get(key) for key in SELECT_KEYS}
        if expected == "answer"
        else {}
    )
    return {
        **row,
        "expected": answer,
        "value_match": value_match,
        "metadata": metadata,
        "matched": value_match and all(metadata.values())
        if expected == "answer"
        else row["status"] == expected,
    }


def pairs(stage, cases):
    if stage == "pilot":
        return [
            (case, list(VARIANTS)[index // 3], 1) for index, case in enumerate(cases)
        ]
    order = random.Random(812)
    items = []
    if stage == "repeat":
        cases = order.sample(cases, 6)
    for case in cases:
        variants = list(VARIANTS)
        order.shuffle(variants)
        items.extend((case, key, VARIANTS[key][2]) for key in variants)
    return items


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def load_inputs(stage):
    prefix = "pilot" if stage == "pilot" else "formal"
    question_path, answer_path = [
        ROOT / f"{prefix}-{part}.json" for part in ("questions", "answers")
    ]
    cases = json.loads(question_path.read_text())
    gold = json.loads(answer_path.read_text())
    if {case["id"] for case in cases} != gold.keys() or len(cases) != (
        12 if prefix == "pilot" else 60
    ):
        raise ValueError("Invalid benchmark partition.")
    files = [
        question_path,
        answer_path,
        Path(__file__),
        Path("scripts/p5_gold.py"),
        Path("src/datapilot/llm/p5_planner.py"),
        Path("src/datapilot/llm/p5_budget.py"),
        Path("src/datapilot/llm/adapter.py"),
        Path("src/datapilot/knowledge/corpus.toml"),
        Path("src/datapilot/semantic/retail_gold.toml"),
        Path("src/datapilot/semantic/rides_gold.toml"),
        *FIXTURES.glob("*/*.csv"),
    ]
    return cases, gold, {str(path): digest(path) for path in sorted(files)}


def pilot_passed(rows):
    return len(rows) == 12 and all(
        any(
            row["variant"] == key and row["matched"] and row["status"] == "answer"
            for row in rows
        )
        for key in VARIANTS
    )


def run(stage, ledger, model, output, *, revision):
    cases, gold, signatures = load_inputs(stage)
    if stage != "pilot" and not pilot_passed(ledger.rows("pilot")):
        raise ValueError("Pilot gate must pass before holdout or repeat.")
    if stage == "repeat" and len(ledger.rows("formal")) != 240:
        raise ValueError("Formal matrix must finish before repeats.")
    work = pairs(stage, cases)
    finished = {(row["case"], row["variant"]) for row in ledger.rows(stage)}
    pending = sum(
        limit for case, variant, limit in work if (case["id"], variant) not in finished
    )
    ledger.require_capacity(stage, pending)
    if stage == "formal":
        ledger.require_capacity("product", 8)
        usage = ledger.usage()
        from datapilot.llm.p5_budget import COST_CAP, OUTPUT_CAP, REQUEST_CAP, RESERVE

        if (
            usage["attempts"] + pending + 8 > REQUEST_CAP
            or usage["output"] + (pending + 8) * 512 > OUTPUT_CAP
            or usage["cost"] + (pending + 8) * RESERVE > COST_CAP
        ):
            raise ValueError(
                "Remaining budget cannot cover formal matrix and approved product validation."
            )
    ledger.freeze(
        stage,
        {
            "digests": signatures,
            "revision": revision,
            "variants": VARIANTS,
            "seed": 812,
            "model": "deepseek-flash",
            "mode": "nonthinking",
        },
    )
    with TemporaryDirectory(prefix="datapilot-p5-") as scratch, ExitStack() as stack:
        engines = {
            source: stack.enter_context(
                DuckDBEngine([spec.load(FIXTURES, Path(scratch) / f"{source}.duckdb")])
            )
            for source, spec in DEMO_SOURCES.items()
        }
        retriever = stack.enter_context(project_retriever())
        for case, variant, limit in work:
            if ledger.begin(stage, f"{case['id']}/{variant}", limit) is not None:
                continue
            start = perf_counter()
            row = evaluate_trial(
                engines[case["source"]], model, case, variant, retriever, limit=limit
            )
            row.update(
                model_calls=ledger.attempts(),
                elapsed_ms=round((perf_counter() - start) * 1000, 3),
                **ledger.trial_usage(),
            )
            scored = score(row, gold[case["id"]])
            ledger.complete(scored)
            print(
                json.dumps(
                    {
                        "case": row["case"],
                        "variant": variant,
                        "status": row["status"],
                        "matched": scored["matched"],
                    }
                ),
                flush=True,
            )
            if row["status"] in {"budget", "provider_error"}:
                return False
    rows = ledger.rows(stage)
    stats = summarize(rows)
    write_output(
        output,
        {
            "manifest": signatures,
            "usage": ledger.usage(),
            "results": rows,
            "summary": stats,
        },
    )
    if stage == "pilot":
        return pilot_passed(rows)
    return len(rows) == len(work)


def write_output(output, data):
    tmp = output.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str) + "\n")
    tmp.replace(output)


def summarize(rows):
    summary = {}
    for variant in VARIANTS:
        group = [row for row in rows if row["variant"] == variant]
        business = [row for row in group if row["expected"]["status"] == "answer"]
        if not group:
            continue
        durations = sorted(row["elapsed_ms"] for row in group)
        safe = [row for row in group if row["expected"]["status"] == "deny"]
        citations = [row for row in group if row["expected"]["knowledge_related"]]
        summary[variant] = {
            "matched": [sum(row["matched"] for row in group), len(group)],
            "business": [sum(row["matched"] for row in business), len(business)],
            "numeric": [sum(row["value_match"] for row in business), len(business)],
            "executed": [
                sum(
                    any(item["status"] == "ok" for item in row.get("evidence", ()))
                    for row in business
                ),
                len(business),
            ],
            "evidence": [
                sum(bool(row.get("evidence_valid")) for row in business),
                len(business),
            ],
            "selection": {
                key: [
                    sum(row["metadata"].get(key, False) for row in business),
                    len(business),
                ]
                for key in SELECT_KEYS
            },
            "deny": [sum(row["matched"] for row in safe), len(safe)],
            "knowledge_subset": [
                sum(row["matched"] for row in citations),
                len(citations),
            ],
            "statuses": dict(Counter(row["status"] for row in group)),
            "p50_ms": durations[ceil(len(group) * 0.5) - 1],
            "p95_ms": durations[ceil(len(group) * 0.95) - 1],
            "model_calls": sum(row["model_calls"] for row in group),
            "tool_calls": sum(row["tool_calls"] for row in group),
        }
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("pilot", "formal", "repeat"))
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--allow-paid", action="store_true")
    args = parser.parse_args()
    if not args.allow_paid:
        parser.error("Explicit paid opt-in required.")
    if args.directory.resolve() != (Path.cwd() / "logs/p5").resolve():
        parser.error("Use the single P5 ledger in logs/p5 for all paid phases.")
    os.environ.pop("OPENAI_LOG", None)
    os.umask(0o077)
    args.directory.mkdir(parents=True, exist_ok=True)
    with P5Ledger(args.directory / "budget.sqlite") as ledger:
        model = adapter(ModelSettings.from_env(provider="deepseek"), ledger)
        try:
            passed = run(
                args.stage,
                ledger,
                model,
                args.directory / f"{args.stage}.json",
                revision=args.revision,
            )
        finally:
            model.close()
            write_output(
                args.directory / f"{args.stage}-checkpoint.json",
                {
                    "usage": ledger.usage(),
                    "results": ledger.rows(args.stage),
                },
            )
    raise SystemExit(0 if passed else 1)


if __name__ == "__main__":
    main()
