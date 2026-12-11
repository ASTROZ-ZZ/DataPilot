"""Render P5 held-out measurements and portable charts without calling a model."""

import argparse
import csv
import json
import random
import sqlite3
from collections import Counter
from decimal import Decimal
from pathlib import Path

VARIANTS = ("direct", "full", "without_semantic", "without_rag")


def rate(pair):
    hit, total = pair
    return f"{hit}/{total} ({hit / total:.1%})" if total else "0/0"


def paired(full, other):
    left = {row["case"]: row["matched"] for row in full}
    right = {row["case"]: row["matched"] for row in other}
    keys = sorted(left.keys() & right.keys())
    delta = [int(left[key]) - int(right[key]) for key in keys]
    if not delta:
        return {}
    rng = random.Random(812)
    boot = sorted(
        sum(rng.choices(delta, k=len(delta))) / len(delta) for _ in range(4000)
    )
    return {
        "n": len(delta),
        "full_only": delta.count(1),
        "other_only": delta.count(-1),
        "difference_pp": round(100 * sum(delta) / len(delta), 2),
        "bootstrap95_pp": [round(100 * boot[index], 2) for index in (100, 3900)],
    }


def replay(rows):
    candidates = [row for row in rows if row["status"] == "answer"]
    probes = [probe for row in rows for probe in row.get("shadow", [])]
    return {
        "natural_candidates": len(candidates),
        "natural_wrong": sum(not row["matched"] for row in candidates),
        "natural_wrong_passing": sum(
            not row["matched"] and row["evidence_valid"] for row in candidates
        ),
        "authentic_probes": sum(item["correct"] for item in probes),
        "authentic_rejected": sum(
            item["correct"] and not item["gate_pass"] for item in probes
        ),
        "tampered_probes": sum(not item["correct"] for item in probes),
        "tampered_passing": sum(
            not item["correct"] and item["gate_pass"] for item in probes
        ),
    }


def write_svg(path, summary):
    bar_sets = (
        (
            "Task accuracy (%)",
            [100 * row["matched"][0] / row["matched"][1] for row in summary.values()],
        ),
        ("P95 latency (ms)", [row["p95_ms"] for row in summary.values()]),
        (
            "Total tokens",
            [row["input_tokens"] + row["output_tokens"] for row in summary.values()],
        ),
        (
            "Peak-priced estimates (USD)",
            [float(row["cost_usd"]) for row in summary.values()],
        ),
    )
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-labelledby="title" width="760" height="700" viewBox="0 0 760 700">',
        '<title id="title">DataPilot held-out DeepSeek evaluation: accuracy, latency, tokens and estimated cost</title>',
        '<rect width="760" height="700" fill="white"/>',
        '<g fill="#17263c" font-family="system-ui,sans-serif" font-size="13">',
    ]
    for index, (title, values) in enumerate(bar_sets):
        top = 26 + 170 * index
        scale = 430 / (max(values) or 1)
        parts.append(f'<text x="24" y="{top}" font-weight="bold">{title}</text>')
        for offset, (key, value) in enumerate(zip(summary, values, strict=True)):
            row_y = top + 18 + offset * 29
            bar = round(scale * value, 2)
            shown = f"{value:.5f}" if index == 3 else f"{value:,.1f}"
            parts.append(f'<text x="24" y="{row_y + 13}">{key}</text>')
            parts.append(
                f'<rect x="175" y="{row_y}" width="{bar}" height="16" fill="#236c78"/>'
            )
            parts.append(f'<text x="{183 + bar}" y="{row_y + 13}">{shown}</text>')
    parts.extend(["</g>", "</svg>"])
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text("\n".join(parts) + "\n")


def write_queries(path, records):
    fields = (
        "case",
        "variant",
        "step",
        "id",
        "source",
        "snapshot",
        "status",
        "sql_sha256",
        "elapsed_ms",
        "error",
        "authorized_matches",
    )
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fields)
        writer.writeheader()
        for row in records:
            for index, step in enumerate(row["steps"], 1):
                for item in step.get("evidence", ()):
                    writer.writerow(
                        {
                            "case": row["case"],
                            "variant": row["variant"],
                            "step": index,
                            **item,
                        }
                    )


def report(directory, target):
    formal = json.loads((directory / "formal.json").read_text())
    pilot = json.loads((directory / "pilot.json").read_text())
    nyc_path = directory / "nyc-final.json"
    nyc = json.loads(
        (nyc_path if nyc_path.is_file() else directory / "nyc.json").read_text()
    )
    with sqlite3.connect(directory / "budget.sqlite") as db:
        frozen, identity = db.execute(
            "SELECT frozen_at,identity FROM manifests WHERE stage='formal'"
        ).fetchone()
    manifest = json.loads(identity)
    manifest["digests"] = {
        str(Path(name).relative_to(target)) if Path(name).is_absolute() else name: value
        for name, value in manifest["digests"].items()
    }
    records = formal["results"]
    groups = {
        name: [row for row in records if row["variant"] == name] for name in VARIANTS
    }
    summary = formal["summary"]
    for name, group in groups.items():
        business = [row for row in group if row["expected"]["status"] == "answer"]
        summary[name]["selection_reported_by_runner"] = summary[name]["selection"]
        # Missing plans cannot earn credit on nullable selection fields.
        summary[name]["selection"] = {
            key: [
                sum(
                    bool(row.get("decision")) and row["metadata"].get(key, False)
                    for row in business
                ),
                len(business),
            ]
            for key in summary[name]["selection"]
        }
        summary[name]["selection"]["window"] = [
            sum(
                bool(row.get("decision"))
                and row["metadata"].get("start", False)
                and row["metadata"].get("end", False)
                for row in business
            ),
            len(business),
        ]
        summary[name].update(
            input_tokens=sum(row["input_tokens"] for row in group),
            output_tokens=sum(row["output_tokens"] for row in group),
            cache_hits=sum(row["cache_hit_tokens"] for row in group),
            cost_usd=str(
                sum((Decimal(row["fee_estimate_usd"]) for row in group), Decimal(0))
            ),
            incorrect_candidates=sum(
                row["status"] == "answer" and not row["matched"] for row in group
            ),
            candidate_count=sum(row["status"] == "answer" for row in group),
            correct_single_round=sum(
                row["matched"] and len(row["steps"]) == 1 for row in group
            ),
            problems=dict(
                Counter(
                    f"{row['expected']['status']}→{row['status']}"
                    for row in group
                    if not row["matched"]
                )
            ),
        )
    comparisons = {
        name: paired(groups["full"], group)
        for name, group in groups.items()
        if name != "full"
    }
    shadow = replay(groups["full"])
    verification = {
        name: {
            case: {"matched": result["matched"], **result.get("evidence", {})}
            for case, result in items.items()
        }
        for name, items in nyc["results"].items()
    }
    content = {
        "manifest": manifest,
        "frozen_at_utc": frozen,
        "pilot": pilot["summary"],
        "pilot_usage": pilot["usage"],
        "formal_usage_including_pilot": formal["usage"],
        "groups": summary,
        "paired": comparisons,
        "evidence": shadow,
        "nyc": verification,
    }
    (target / "benchmarks/p5/results.json").write_text(
        json.dumps(content, ensure_ascii=False, indent=2) + "\n"
    )
    audited_keys = (
        "case",
        "source",
        "variant",
        "status",
        "matched",
        "value_match",
        "decision",
        "values",
        "error",
        "validation",
        "evidence",
        "evidence_valid",
        "elapsed_ms",
        "input_tokens",
        "output_tokens",
        "cache_hit_tokens",
        "fee_estimate_usd",
        "request_sizes",
        "http_statuses",
        "model_calls",
        "tool_calls",
        "citations",
    )
    audited = [{key: row[key] for key in audited_keys if key in row} for row in records]
    (target / "benchmarks/p5/trial-evidence.json").write_text(
        json.dumps(audited, ensure_ascii=False, indent=2) + "\n"
    )
    write_svg(target / "docs/assets/p5-evaluation.svg", summary)
    write_queries(directory / "formal-queries.csv", records)
    lines = [
        "# DataPilot P5-01 评估报告",
        "",
        f"冻结时间 {frozen}，模型为 DeepSeek Flash Non-thinking。正式运行覆盖 {len(records)} 个题目×实验组组合。",
        "保留集由零售和出行各 30 道合成问题组成。SQLite 独立金标在本地评分，问题和金标分文件保存。",
        "预实验四组各运行三道开发题，共 11/12 匹配，正式组保留全部失败和拒绝。",
        "",
        "![准确率、延迟、Token 和估算费用](assets/p5-evaluation.svg)",
        "",
        "| 组 | 端到端 | 可回答任务 | 数值 | SQL 最终执行 | 证据通过 | 安全拒绝 | 知识子集 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, row in summary.items():
        lines.append(
            "| "
            + " | ".join(
                [name]
                + [
                    rate(row[key])
                    for key in (
                        "matched",
                        "business",
                        "numeric",
                        "executed",
                        "evidence",
                        "deny",
                        "knowledge_subset",
                    )
                ]
            )
            + " |"
        )
    lines.extend(
        [
            "",
            "正确率计入无响应、错误和拒绝。SQL 和证据分母为 48 道可回答任务，使用最终候选。SQL 组证据通过表明结果来自真实授权查询。",
            "4 道权限题和 16 道知识相关题单列。指标选择、窗口、维度及状态见机器可读结果。",
            "诊断修正：冻结 runner 在没有计划时可能将空维度或空比较项记为命中。机器可读结果保留原诊断及校正后的选择计数。严格端到端分数和原始记录保持不变。",
            "",
            "| 组 | 模型 / 工具调用 | 输入 / 输出 tokens | P50 / P95 ms | 峰值费率估算 USD |",
            "|---|---:|---:|---:|---:|---:|",
        ]
    )
    lines.extend(
        [
            "",
            "| 组 | 指标选择 | 日期窗口 | 维度选择 | 严格误答 / 已回答候选 |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    for name, row in summary.items():
        fields = [row["selection"][key] for key in ("metric", "window", "dimension")]
        fields.append([row["incorrect_candidates"], row["candidate_count"]])
        lines.append("| " + " | ".join([name] + [rate(pair) for pair in fields]) + " |")
    for name, row in summary.items():
        lines.append(
            f"| {name} | {row['model_calls']} / {row['tool_calls']} | {row['input_tokens']} / {row['output_tokens']} | {row['p50_ms']} / {row['p95_ms']} | {row['cost_usd']} |"
        )
    lines.extend(["", "## 配对差异", ""])
    for name, comparison in comparisons.items():
        lines.append(
            f"- Full 对 {name} 共 {comparison['n']} 对，Full 独胜 {comparison['full_only']}，另一组独胜 {comparison['other_only']}，差 {comparison['difference_pp']:+g} 个百分点，95% 配对 bootstrap 区间 {comparison['bootstrap95_pp']}。"
        )
    lines.extend(
        [
            "",
            "重复抽样固定种子 812。相关题目和供应商随机性限制区间解释。Direct 只使用一轮，各组的实际耗时、费用及修复次数单列。",
            "",
            "## 证据消融",
            "",
        ]
    )
    lines.append(
        f"Full 保留 {shadow['natural_candidates']} 个已回答候选，"
        f"其中 {shadow['natural_wrong']} 个与金标不一致，证据门禁放行 {shadow['natural_wrong_passing']} 个。"
        f"复验 {shadow['authentic_probes']} 个真实声明，误拒 {shadow['authentic_rejected']} 个。"
        f"构造 {shadow['tampered_probes']} 个本地扰动，误放 {shadow['tampered_passing']} 个。"
        "本地移除门禁时每个候选均视为可发布。选错指标或窗口的真实查询仍可能通过证据门禁。评估候选未走产品发布接口。"
    )
    lines.extend(["", "## 失败案例", ""])
    for name, group in groups.items():
        missed = [row for row in group if not row["matched"]]
        lines.append(f"- **{name}** · {summary[name]['problems']}。")
        for row in missed[:3]:
            lines.append(
                f"  - {row['case']} · 预期 {row['expected']['status']}，实际 {row['status']}，字段匹配 {row['metadata']}。"
            )
    lines.extend(
        [
            "",
            f"Full 可回答题严格通过 {rate(summary['full']['business'])}，数值匹配 {rate(summary['full']['numeric'])}。正式目标为 80%。",
            "formal-02 将有效的跨月付费用户问题判成不可回答。formal-18 和 formal-22 等题的结果数值正确，仍传入含基期的过宽日期窗口；冻结规则只接受本期窗口，因此未通过。formal-51 将分区域金额贡献选成带维度的普通同比比较，语义校验拒绝；formal-53 选成平均车费，非加性指标的贡献被阻止。",
            "这批数据上 Full 和无 RAG 的知识子集分别为 11/16、13/16，整体差异的配对区间跨零。结果不足以证明移除 RAG 会普遍提升可靠性。改进时应仅在开发集明确指标同义词、对比窗口及非加性用法，再以新的保留批次验证。",
            "本地 NYC 复核与本轮模型采样有部分时间重叠，延迟是这台机器的实际观测，不是隔离吞吐基准。",
        ]
    )
    lines.extend(["", "## NYC Taxi 本地复核", ""])
    for backend, cases in verification.items():
        lines.append(
            f"- {backend} 对 SQLite 或预期不可回答规则核对 {sum(item['matched'] for item in cases.values())}/{len(cases)}。"
        )
    lines.extend(
        [
            "",
            nyc["scope"],
            "",
            "逐题记录位于本机忽略目录 logs/p5。机器可读汇总包含题集、数据和代码摘要、评分分母与 NYC 查询证据。费用为基于 usage 与官方峰值价格的估算。",
            "",
            "[机器可读结果](../benchmarks/p5/results.json) · [逐题白名单结果](../benchmarks/p5/trial-evidence.json) · [执行方案](P5_EXECUTION_PLAN.md)",
        ]
    )
    lines.extend(
        [
            "",
            "## 复现与费用",
            "",
            "在仓库根目录执行 uv sync --locked。uv run --no-sync python scripts/p5_gold.py 可独立重建合成题集与金标。测试入口为 uv run --no-sync pytest tests/test_p5_evaluation.py。",
            "uv run --no-sync python scripts/p5_report.py 从留存 JSON 和 SQLite 台账再生成报告及图表，复现过程不调用模型。重新采样需要有效授权和同一份预算台账，已完成槽位不会再次发送。",
            f"预实验和正式主矩阵共 {formal['usage']['attempts']} 次请求，{formal['usage']['input']} 输入 tokens（{formal['usage']['hits']} 缓存命中）、{formal['usage']['output']} 输出 tokens，峰值费率估算 US$ {formal['usage']['cost']}。可选复跑与产品请求未执行。",
        ]
    )
    (target / "docs/P5_EVALUATION.md").write_text("\n".join(lines) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path("logs/p5"))
    args = parser.parse_args()
    report(args.directory, Path.cwd())


if __name__ == "__main__":
    main()
