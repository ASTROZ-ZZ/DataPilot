"""Score the local retriever against independently specified citations."""

import argparse
import json
from pathlib import Path
from statistics import median
from time import perf_counter

from datapilot.knowledge import project_retriever


def evaluate(cases):
    rows = []
    with project_retriever() as retriever:
        for domain, question, expected in cases:
            start = perf_counter()
            hits = retriever.search(question, domain)
            actual = [f"{item.document_id}:{item.section}" for item in hits]
            ranks = [index for index, key in enumerate(actual, 1) if key in expected]
            rows.append(
                {
                    "domain": domain,
                    "question": question,
                    "expected": expected,
                    "actual": actual,
                    "latency_ms": (perf_counter() - start) * 1000,
                    "rank": min(ranks, default=0),
                    "recalled": len(ranks),
                    "citation_correct": all(
                        item.domain == domain and len(item.content_sha256) == 64
                        for item in hits
                    ),
                }
            )
    answerable = [row for row in rows if row["expected"]]
    empty = [row for row in rows if not row["expected"]]
    return {
        "questions": len(rows),
        "hit_rate_at_3": sum(bool(row["rank"]) for row in answerable) / len(answerable),
        "recall_at_3": sum(row["recalled"] / len(row["expected"]) for row in answerable)
        / len(answerable),
        "mrr": sum(1 / row["rank"] for row in answerable if row["rank"])
        / len(answerable),
        "median_ms": median(row["latency_ms"] for row in rows),
        "citation_correct": sum(row["citation_correct"] for row in rows),
        "no_answer": sum(not row["actual"] for row in empty),
        "no_answer_total": len(empty),
        "cases": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cases", type=Path, default=Path("benchmarks/p4_knowledge_cases.json")
    )
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    results = evaluate(json.loads(options.cases.read_text()))
    options.output.write_text(json.dumps(results, ensure_ascii=False, indent=2))
    print(json.dumps({key: value for key, value in results.items() if key != "cases"}))


if __name__ == "__main__":
    main()
