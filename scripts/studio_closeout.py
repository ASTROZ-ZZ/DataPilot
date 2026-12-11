"""Checkpointed, permit-bound closeout rechecks. Gold is never loaded here."""

import argparse
import json
import os
from hashlib import sha256
from pathlib import Path

from datapilot.studio.analyst_service import analyze
from datapilot.studio.metrics import metrics
from datapilot.studio.store import StudioStore
from datapilot.studio.workflow import AnalysisInput

BENCH = Path("benchmarks/p5_studio")
ORIGINAL = Path("data/studio-acceptance-v1")
OUTPUT = Path("data/studio-closeout")
IDS = ("cart-recheck", "service-recheck", "cart-traffic", "service-quality")


def load(path):
    return json.loads(path.read_bytes())


def create(path, value):
    encoded = json.dumps(value, ensure_ascii=False, indent=2).encode() + b"\n"
    with os.fdopen(
        os.open(path, os.O_WRONLY | os.O_EXCL | os.O_CREAT, 0o600), "wb"
    ) as out:
        out.write(encoded)
        out.flush()
        os.fsync(out.fileno())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=IDS)
    case_id = parser.parse_args().case
    frozen = load(BENCH / "closeout-frozen.json")
    original = load(BENCH / frozen["fixtures"])
    for name, digest in original["fixtures"].items():
        if sha256((ORIGINAL / name).read_bytes()).hexdigest() != digest:
            raise SystemExit("Frozen dataset digest differs.")
    recheck = case_id.endswith("-recheck")
    if recheck:
        case = original["holdout"][0 if case_id == "cart-recheck" else 1]
    else:
        if not all((OUTPUT / f"{key}.json").is_file() for key in IDS[:2]):
            raise SystemExit("Complete and record both original rechecks first.")
        case = next(item for item in frozen["independent"] if item["id"] == case_id)
    source = case["source"]
    store = StudioStore(ORIGINAL / "workspace")
    policy = load(ORIGINAL / "policy.json")
    for permit in policy["permits"]:
        permit["questions"] += [
            item["question"]
            for item in frozen["independent"]
            if item["source"] == permit["source"]
        ]
    snapshot = frozen["snapshots"][source]
    store.snapshot(source, snapshot)
    if any(
        version != frozen["metric_version"]
        for version, _ in metrics(store, source).values()
    ):
        raise SystemExit("Published metric version differs from the frozen version.")

    OUTPUT.mkdir(mode=0o700, exist_ok=True)
    policy_path = OUTPUT / "policy.json"
    if not policy_path.exists():
        create(policy_path, policy)
    elif load(policy_path) != policy:
        raise SystemExit("Closeout policy differs from the frozen allowance.")
    os.environ["DATAPILOT_STUDIO_POLICY"] = str(policy_path)
    target = OUTPUT / f"{case_id}.json"
    if target.exists():
        print(f"{case_id}: saved report retained")
        return

    request = AnalysisInput.model_validate(
        {
            "source": source,
            "snapshot": snapshot,
            "question": case["question"],
            "window": frozen["window"],
        }
    )
    run_id = sha256(f"closeout-v1:{case_id}".encode()).hexdigest()[:32]
    started = OUTPUT / f"{case_id}.start.json"
    registration = {
        "id": case_id,
        "run_id": run_id,
        "source": source,
        "snapshot": snapshot,
    }
    if not started.exists():
        create(started, registration)
    elif load(started) != registration:
        raise SystemExit("Persisted case identity differs.")
    result = analyze(
        store,
        request,
        mode="deepseek",
        purpose="closeout_recheck" if recheck else "closeout_holdout",
        run_id=run_id,
        request_cap=8 if recheck else 6,
    )
    create(target, result)
    print(
        case_id,
        result["report_status"],
        result["stop_reason"],
        result["model_calls"],
        result["query_calls"],
        result["run_id"],
        flush=True,
    )


if __name__ == "__main__":
    main()
