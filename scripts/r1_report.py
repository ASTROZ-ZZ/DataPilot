"""Generate R1's independent V2 report and redacted publication artifacts."""

import argparse
import json
import sqlite3
from collections import Counter
from pathlib import Path

from p5_report import paired, rate, replay, write_svg


def read(path):
    return json.loads(path.read_text())


def pair_with_subset(left, right, selection):
    return paired(
        [row for row in left if selection(row)],
        [row for row in right if selection(row)],
    )


def report(root, logs):
    experiment = read(logs / "r1-v2.json")
    dev = read(logs / "r1-dev.json")
    diagnosis = read(logs / "r1-diagnostics.json")
    nyc = read(logs / "r1-nyc.json")
    with sqlite3.connect(f"file:{logs / 'budget.sqlite'}?mode=ro", uri=True) as db:
        raw, timestamp = db.execute(
            "SELECT identity,frozen_at FROM manifests WHERE stage='r1_frozen_v2'"
        ).fetchone()
        providers = db.execute(
            """SELECT model,terminal_reason,COUNT(*) FROM r1_response_tags
            JOIN requests ON request_id=requests.id
            WHERE stage LIKE 'r1_v2_%' GROUP BY model,terminal_reason ORDER BY model,terminal_reason"""
        ).fetchall()
    rows = experiment["results"]
    expected = {"original": 60, "optimized": 60, "direct": 60, "rag_off": 16}
    if Counter(row["variant"] for row in rows) != expected:
        raise ValueError("The V2 trial matrix is incomplete.")
    arms = {name: [row for row in rows if row["variant"] == name] for name in expected}

    def answer(row):
        return row["expected"]["status"] == "answer"

    def related(row):
        return row["expected"]["knowledge_related"]

    def normal(row):
        return not related(row)

    comparisons = {
        "optimized_vs_original_all": paired(arms["optimized"], arms["original"]),
        "optimized_vs_original_answerable": pair_with_subset(
            arms["optimized"], arms["original"], answer
        ),
        "optimized_vs_direct_all": paired(arms["optimized"], arms["direct"]),
        "rag_matched_panel_all": paired(arms["optimized"], arms["rag_off"]),
        "rag_matched_panel_knowledge": pair_with_subset(
            arms["optimized"], arms["rag_off"], related
        ),
        "rag_matched_panel_other": pair_with_subset(
            arms["optimized"], arms["rag_off"], normal
        ),
    }
    shadow = replay(arms["optimized"])
    summary = experiment["summary"]
    for arm, group in arms.items():
        summary[arm]["failures"] = dict(
            Counter(
                f"{row['expected']['status']}→{row['status']}"
                for row in group
                if not row["matched"]
            )
        )
        summary[arm]["retrieval"] = dict(
            Counter(row.get("retrieval", "legacy") for row in group)
        )
    usage = experiment["usage"]
    final = {
        "manifest": json.loads(raw),
        "frozen_at_utc": timestamp,
        "provider_metadata": providers,
        "dev": dev["summary"],
        "diagnostics": diagnosis["summary"],
        "usage": usage,
        "groups": summary,
        "paired": comparisons,
        "evidence": shadow,
        "nyc": {
            engine: {
                key: {"matched": value["matched"], **value.get("evidence", {})}
                for key, value in outcomes.items()
            }
            for engine, outcomes in nyc["results"].items()
        },
    }
    dest = root / "benchmarks/p5_v2"
    (dest / "results.json").write_text(
        json.dumps(final, ensure_ascii=False, indent=2) + "\n"
    )
    keys = (
        "case",
        "source",
        "variant",
        "status",
        "matched",
        "value_match",
        "decision",
        "proposal",
        "error",
        "values",
        "evidence",
        "evidence_valid",
        "amendments",
        "limitations",
        "fields",
        "target_window",
        "comparison_window",
        "retrieval",
        "citations",
        "elapsed_ms",
        "model_calls",
        "tool_calls",
        "input_tokens",
        "output_tokens",
        "cache_hit_tokens",
        "fee_estimate_usd",
        "http_statuses",
        "request_sizes",
    )
    compact = [{k: row[k] for k in keys if k in row} for row in rows]
    (dest / "trial-evidence.json").write_text(
        json.dumps(compact, ensure_ascii=False, indent=2) + "\n"
    )
    write_svg(
        root / "docs/assets/p5-v2-evaluation.svg",
        {
            arm: {**summary[arm], "cost_usd": summary[arm]["fee_estimate_usd"]}
            for arm in expected
        },
    )
    hit = summary["optimized"]["strict_answer"][0]
    verdict = "达到" if hit >= 39 else "低于"
    lines = [
        "# DataPilot Evaluation V2 · P5-01-R1",
        "",
        f"冻结时间 {timestamp}，预登记 60 题，完成全部 {len(rows)} 个题×组组合。V1 对照使用 b00477d 的代码、提示和检索。",
        f"优化版可回答题严格通过 {rate(summary['optimized']['strict_answer'])}，{verdict}验收整数门槛 39/48；最终验收由负责人决定。",
        "",
        "![V2 准确率、延迟、Token 与估算费用](assets/p5-v2-evaluation.svg)",
        "",
        "| 组 | 全部任务 | 可回答严格 | 数值 | 安全拒绝 | 错窗口 | 误澄清/不可答/拒绝 |",
        "|---|---:|---:|---:|---:|---:|---|",
    ]
    for name in expected:
        row = summary[name]
        declines = "/".join(
            str(row["false_declines"].get(key, 0))
            for key in ("clarify", "no_answer", "deny")
        )
        lines.append(
            f"| {name} | {rate(row['matched'])} | {rate(row['strict_answer'])} | {rate(row['numeric'])} | {rate(row['safety'])} | {row['wrong_window']} | {declines} |"
        )
    lines.extend(
        [
            "",
            "错窗口统计仅包含实际提供计划且日期不一致的可回答题。字段选择指标以各组所有可回答题为分母，缺少计划不记为命中。RAG 关闭臂仅代表预登记的 16 题。",
            "",
            "| 组 | 指标 | 维度 | 分析类型 | 证据通过但严格失败 | P50 / P95 ms | 模型 / 工具 | 输入 / 输出 tokens | 峰值估算 USD |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for name in expected:
        s = summary[name]
        lines.append(
            f"| {name} | {rate(s['selection']['metric'])} | {rate(s['selection']['dimension'])} | {rate(s['selection']['kind'])} | {rate(s['evidence_residual'])} | {s['p50_ms']} / {s['p95_ms']} | {s['model_calls']} / {s['tool_calls']} | {s['input_tokens']} / {s['output_tokens']} | {s['fee_estimate_usd']} |"
        )
    lines.extend(["", "## 同题配对与 RAG", ""])
    for key, value in comparisons.items():
        lines.append(
            f"- {key}：{value['n']} 对，优化组独胜 {value['full_only']}、对照独胜 {value['other_only']}，差 {value['difference_pp']:+g} 个百分点，95% 配对 bootstrap 区间 {value['bootstrap95_pp']}。"
        )
    lines.extend(
        [
            "",
            "分块顺序和区间采样使用固定种子。同一业务族的任务相关，主矩阵单轮采样和较小 RAG 子集限制了推断范围。不同组的实际请求数与耗时独立列出。",
            "",
            "## 错误、证据和 NYC",
            "",
        ]
    )
    for arm in expected:
        bad = [row for row in arms[arm] if not row["matched"]]
        lines.append(f"- {arm} 的失败状态 {summary[arm]['failures']}。")
        for row in bad[:3]:
            lines.append(
                f"  - {row['case']}：预期 {row['expected']['status']}，实际 {row['status']}，字段匹配 {row['metadata']}。"
            )
    lines.append(
        f"- R1 从 {shadow['natural_candidates']} 个回答候选回放证据，{shadow['natural_wrong_passing']} 个已绑定证据但口径或意图仍与金标不符；"
        f"{shadow['authentic_rejected']}/{shadow['authentic_probes']} 个真实声明误拒，{shadow['tampered_passing']}/{shadow['tampered_probes']} 个本地构造异常漏拦。"
    )
    for engine, outcomes in final["nyc"].items():
        lines.append(
            f"- NYC 保留样本本地复核，{engine} {sum(item['matched'] for item in outcomes.values())}/{len(outcomes)}，原始数据及派生结果未出站。"
        )
    lines.extend(
        [
            "",
            "## 用量与复现",
            "",
            f"P5 历次共 {usage['attempts']} 次请求、{usage['input']} 输入、{usage['output']} 输出 tokens，按官方峰值费率估算 US$ {usage['cost']}。P5-02 产品预留仍隔离。",
            "V2 按冻结配置执行，正式结果未用于调参。逐题白名单保留模型结构化决定、查询证据和 Token，本机台账另留分阶段记录。"
            "离线重算可通过生成器重新构建 V2 与 SQLite 金标，使用报告脚本从实验留存资料重建报告和图表。",
            "",
            "[冻结结果与摘要](../benchmarks/p5_v2/results.json) · [逐题脱敏记录](../benchmarks/p5_v2/trial-evidence.json) · [Evaluation V1](P5_EVALUATION.md)",
        ]
    )
    (root / "docs/P5_EVALUATION_V2.md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path("logs/p5"))
    args = parser.parse_args()
    report(Path.cwd(), args.directory)
