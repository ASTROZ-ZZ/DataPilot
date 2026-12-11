"""Rescore frozen V1 and V2 publications without a provider, ledger or data download."""

import json
from decimal import Decimal
from pathlib import Path

from p5_report import paired

from datapilot.p5_evaluation import score
from datapilot.p5_evaluation import summarize as summarize_v1
from datapilot.r1_evaluation import summarize as summarize_v2


def read(root, name):
    return json.loads((root / name).read_text())


def rescore(root, evidence, gold, summarize):
    answers = read(root, gold)
    rows = []
    for record in read(root, evidence):
        row = score(record, answers[record["case"]])
        if (record["matched"], record["value_match"]) != (
            row["matched"],
            row["value_match"],
        ):
            raise ValueError(
                f"Stored score differs for {row['case']} / {row['variant']}"
            )
        rows.append(row)
    stats = summarize(rows)
    for arm, result in stats.items():
        group = [row for row in rows if row["variant"] == arm]
        result["input_tokens"] = sum(row["input_tokens"] for row in group)
        result["output_tokens"] = sum(row["output_tokens"] for row in group)
        result["estimated_usd"] = str(
            sum((Decimal(row["fee_estimate_usd"]) for row in group), Decimal(0))
        )
    return rows, stats


def main():
    _, v1 = rescore(
        Path("benchmarks/p5"),
        "trial-evidence.json",
        "formal-answers.json",
        summarize_v1,
    )
    rows, v2 = rescore(
        Path("benchmarks/p5_v2"),
        "outcomes/trial-evidence.json",
        "gold.json",
        summarize_v2,
    )
    answerable = [row for row in rows if row["expected"]["status"] == "answer"]
    difference = paired(
        [row for row in answerable if row["variant"] == "optimized"],
        [row for row in answerable if row["variant"] == "original"],
    )
    print(
        json.dumps({"v1": v1, "v2": v2, "v2_paired_answerable": difference}, indent=2)
    )


if __name__ == "__main__":
    main()
