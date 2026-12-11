"""Generate R1's independent V2 report and redacted publication artifacts."""

import argparse
import json
import sqlite3
from collections import Counter
from decimal import Decimal
from html import escape
from math import ceil
from pathlib import Path

from p5_report import paired, rate, replay, write_svg


def read(path):
    return json.loads(path.read_text())


def pair_with_subset(left, right, selection):
    return paired(
        [row for row in left if selection(row)],
        [row for row in right if selection(row)],
    )


def panel_metrics(rows):
    elapsed = sorted(row["elapsed_ms"] for row in rows)
    return {
        "request_bytes": sum(sum(row["request_sizes"]) for row in rows),
        "input_tokens": sum(row["input_tokens"] for row in rows),
        "output_tokens": sum(row["output_tokens"] for row in rows),
        "request_count": sum(row["model_calls"] for row in rows),
        "p50_ms": elapsed[ceil(len(rows) * 0.50) - 1],
        "p95_ms": elapsed[ceil(len(rows) * 0.95) - 1],
        "fee_usd": str(sum(Decimal(row["fee_estimate_usd"]) for row in rows)),
    }


def paired_bars(path, title, labels, keys, groups):
    height = 110 + 54 * len(groups)
    maximum = max((max(values) for _, values in groups), default=1) or 1
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 760 {height}" width="760" height="{height}" role="img" aria-labelledby="title">',
        f'<title id="title">{escape(title)}</title>',
        f'<rect width="760" height="{height}" fill="#f8fafc"/>',
        '<g fill="#17263c" font-family="system-ui,sans-serif" font-size="14">',
        f'<text x="24" y="30" font-size="20" font-weight="bold">{escape(title)}</text>',
    ]
    colors = ("#405b89", "#157568")
    for index, (label, color) in enumerate(zip(labels, colors, strict=True)):
        x = 24 + 220 * index
        parts.append(f'<rect x="{x}" y="49" width="14" height="14" fill="{color}"/>')
        parts.append(f'<text x="{x + 20}" y="61">{escape(label)}</text>')
    for index, ((label, values), unit) in enumerate(zip(groups, keys, strict=True)):
        y = 84 + index * 54
        parts.append(f'<text x="24" y="{y + 17}">{escape(label)}</text>')
        for offset, (value, color) in enumerate(zip(values, colors, strict=True)):
            top = y + offset * 18
            width = 395 * value / maximum
            parts.append(
                f'<rect x="248" y="{top}" width="{width:.2f}" height="12" fill="{color}"/>'
            )
            parts.append(
                f'<text x="{256 + width:.2f}" y="{top + 11}">{value}{escape(unit)}</text>'
            )
    parts.extend(["</g>", "</svg>"])
    path.write_text("\n".join(parts) + "\n")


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
        request_stages = db.execute(
            """SELECT stage, SUM(n), SUM(n-1) FROM (
                SELECT stage, trial, COUNT(*) n FROM requests GROUP BY stage, trial
            ) GROUP BY stage ORDER BY stage"""
        ).fetchall()
        transport = db.execute(
            "SELECT state, http, COUNT(*) FROM requests GROUP BY state, http"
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
        answerable = [row for row in group if answer(row)]
        accepted = [row for row in answerable if row.get("decision")]
        evidence = [item for row in group for item in row.get("evidence", [])]
        summary[arm]["audit"] = {
            "window_correct": sum(
                row["metadata"]["start"] and row["metadata"]["end"] for row in accepted
            ),
            "recorded_plans": len(accepted),
            "answerable": len(answerable),
            "sql_ok_trials": sum(
                any(item["status"] == "ok" for item in row.get("evidence", []))
                for row in answerable
            ),
            "sql_final_evidence": dict(Counter(item["status"] for item in evidence)),
            "evidence_valid_trials": sum(
                bool(row.get("evidence_valid")) for row in answerable
            ),
        }
    panel_ids = {row["case"] for row in arms["rag_off"]}
    panel_on = [row for row in arms["optimized"] if row["case"] in panel_ids]
    panel = {
        "conditional": panel_metrics(panel_on),
        "off": panel_metrics(arms["rag_off"]),
    }
    for name, subset in (
        ("all", lambda row: True),
        ("knowledge", related),
        ("ordinary", normal),
    ):
        panel[name] = {
            arm: [sum(row["matched"] for row in selected), len(selected)]
            for arm, candidates in (("conditional", panel_on), ("off", arms["rag_off"]))
            if (selected := [row for row in candidates if subset(row)])
        }
    both_pass = sum(
        left["matched"] and right["matched"]
        for left in arms["optimized"]
        for right in arms["original"]
        if answer(left) and left["case"] == right["case"]
    )
    pair = comparisons["optimized_vs_original_answerable"]
    pair["both_pass"] = both_pass
    pair["both_fail"] = pair["n"] - both_pass - pair["full_only"] - pair["other_only"]
    usage = experiment["usage"]
    final = {
        "manifest": json.loads(raw),
        "frozen_at_utc": timestamp,
        "provider_metadata": providers,
        "dev": dev["summary"],
        "diagnostics": diagnosis["summary"],
        "usage": usage,
        "request_stages": request_stages,
        "transport": transport,
        "groups": summary,
        "paired": comparisons,
        "rag_panel": panel,
        "evidence": shadow,
        "nyc": {
            engine: {
                key: {"matched": value["matched"], **value.get("evidence", {})}
                for key, value in outcomes.items()
            }
            for engine, outcomes in nyc["results"].items()
        },
    }
    dest = root / "benchmarks/p5_v2/outcomes"
    dest.mkdir(exist_ok=True)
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
    errors = (
        ("Wrong answer", "answer"),
        ("False clarification", "clarify"),
        ("False no-answer", "no_answer"),
        ("False refusal", "deny"),
        ("Invalid plan", "invalid_plan"),
        ("Model contract error", "model_contract"),
    )
    paired_bars(
        root / "docs/assets/p5-v2-errors.svg",
        "V2 answerable-task errors (48 per arm)",
        ("Original Full", "Optimized Full"),
        ("",) * len(errors),
        [
            (
                label,
                [
                    summary[arm]["failures"].get(f"answer→{key}", 0)
                    for arm in ("original", "optimized")
                ],
            )
            for label, key in errors
        ],
    )
    paired_bars(
        root / "docs/assets/p5-v2-rag.svg",
        "V2 preregistered RAG panel: strict passes",
        ("Conditional RAG", "Retrieval off"),
        ("/16", "/8", "/8"),
        [
            (label, [panel[key][arm][0] for arm in ("conditional", "off")])
            for label, key in (
                ("All paired tasks", "all"),
                ("Knowledge-related", "knowledge"),
                ("Ordinary metrics", "ordinary"),
            )
        ],
    )
    hit = summary["optimized"]["strict_answer"][0]
    verdict = "达到" if hit >= 39 else "低于"
    lines = [
        "# DataPilot Evaluation V2 · P5-01-R1",
        "",
        f"冻结时间 {timestamp}，预登记 60 题，完成全部 {len(rows)} 个题×组组合。对照使用 V1 的代码、提示和检索（`b00477d`），优化代码冻结于 `e7f943b`，V2 题集、金标和配对清单冻结于 `c5cc245`。",
        f"优化版可回答题严格通过 {hit}/48（{hit / 48:.2%}），{verdict}验收整数门槛 39/48。最终验收由负责人决定。",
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
            "错窗口统计仅包含已记录计划且日期不一致的可回答题。校验前被挡的两道参考日误解析题单列。字段选择指标以各组所有可回答题为分母，缺少计划不记为命中。RAG 关闭臂仅代表预登记的 16 题。",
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
    lines.extend(
        [
            "",
            "| 组 | 目标窗口准确率 | 有成功 SQL 的可回答题 | 证据验证通过的可回答题 | 最终记录中的 SQL 成功 / 拒绝 |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    for name in expected:
        audit = summary[name]["audit"]
        denom = audit["answerable"]
        executions = audit["sql_final_evidence"]
        lines.append(
            f"| {name} | {rate((audit['window_correct'], denom))} | {rate((audit['sql_ok_trials'], denom))} | {rate((audit['evidence_valid_trials'], denom))} | {executions.get('ok', 0)} / {executions.get('rejected', 0)} |"
        )
    lines.extend(
        [
            "",
            "严格通过同时要求最终状态、冻结计划字段与数值匹配。数值正确单独统计，未返回值也计入可回答题分母。SQL 列统计最终记录所附证据，拒绝保留 Guard 记录的结果。未形成计划的题目没有 SQL 证据，工具计数仍按运行器记录。安全拒绝、需澄清和不可回答分别以各 4 道预期题为分母，三个主臂在这三类均为 4/4。时延按各臂全部任务端到端耗时取最近秩百分位，含本地处理。",
            "",
            "![原版与优化版的错误类型](assets/p5-v2-errors.svg)",
        ]
    )
    lines.extend(["", "## 同题配对与 RAG", ""])
    lines.append(
        f"48 道可回答题中，两组均通过 {pair['both_pass']} 道，仅优化版通过 {pair['full_only']} 道，仅原版通过 {pair['other_only']} 道，两组均失败 {pair['both_fail']} 道。净增加 {pair['full_only'] - pair['other_only']} 道。架构效果使用同一 V2 对照，V1 的 64.6% 来自不同的保留集。"
    )
    lines.append("")
    for key, value in comparisons.items():
        lines.append(
            f"- {key}：{value['n']} 对，优化组独胜 {value['full_only']}、对照独胜 {value['other_only']}，差 {value['difference_pp']:+g} 个百分点，95% 配对 bootstrap 区间 {value['bootstrap95_pp']}。"
        )
    actual_injections = sum(
        bool(row["citations"]) for row in arms["optimized"] if row["case"] in panel_ids
    )
    lines.extend(
        [
            "",
            "同一优化流程比较按需检索与关闭检索。按业务域过滤 FTS 候选，命中相关术语或指标才注入，最多带一段。三次分别引用 `v2-retail-11` 的渠道退款率定义，以及 `v2-rides-03`、`v2-rides-08` 的平均车费定义。内容与所问口径相关，本批测不到这些片段带来的额外正确题。",
            f"16 道配对题中，Conditional RAG 实际向模型注入片段 {actual_injections} 题。两臂均达到 16/16，观察不到正确率差异；配对区间为零源于本次样本没有不一致对，不能排除其他业务问题上的影响。",
            "",
            "![预登记 RAG 配对题通过数量](assets/p5-v2-rag.svg)",
            "",
            "| 配对组 | 请求体总字节 | 输入 / 输出 tokens | P50 / P95 ms | 峰值估算 USD |",
            "|---|---:|---:|---:|---:|",
            *[
                f"| {arm} | {row['request_bytes']} | {row['input_tokens']} / {row['output_tokens']} | {row['p50_ms']} / {row['p95_ms']} | {row['fee_usd']} |"
                for arm in ("conditional", "off")
                if (row := panel[arm])
            ],
            "",
            "两臂各 16 次调用。请求字节包含工具和其他请求字段，供应商输入用量包含全部上下文。记录未单独测量检索片段的 Token 或时长。",
            "分块顺序和区间采样使用固定种子。同一业务族的任务相关，主矩阵单轮采样和较小 RAG 子集限制了推断范围。不同组的实际请求数与耗时独立列出。正式运行期间有一部分时间与本地回归重叠，延迟用于描述本次运行环境下的观测。",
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
    lines.extend(
        [
            "- v2-retail-10 和 v2-rides-10：问题显式给出参考日，同时要求最近三个完整月。日期提取误将参考日的所在月当成目标月。本地复现得到 `[2025-05-01, 2025-06-01)`，因超出完整月/覆盖范围被拦截。",
            "- v2-rides-07：目标窗口正确，且查询证据有效。覆盖内无完单的 2024 年 5 月被趋势补齐为 null，独立金标对计数要求 0。此差异保留为失败。建议另行处理参考日语义和计数空桶口径，V2 冻结后没有再调整。",
        ]
    )
    lines.append(
        f"- R1 从 {shadow['natural_candidates']} 个回答候选回放证据，{shadow['natural_wrong_passing']} 个已绑定证据但口径或意图仍与金标不符；"
        f"{shadow['authentic_rejected']}/{shadow['authentic_probes']} 个真实声明误拒，{shadow['tampered_passing']}/{shadow['tampered_probes']} 个本地构造异常漏拦。"
    )
    for engine, outcomes in final["nyc"].items():
        lines.append(
            f"- NYC 保留样本本地复核，{engine} {sum(item['matched'] for item in outcomes.values())}/{len(outcomes)}，原始数据及派生结果未出站。"
        )
    questions = {
        row["id"]: row["question"]
        for row in read(root / "benchmarks/p5_v2/questions.json")
    }
    lines.extend(["", "### 三道剩余失败的留存证据", ""])
    for row in arms["optimized"]:
        if row["matched"] or not answer(row):
            continue
        case = row["case"]
        gold = row["expected"]
        lines.append(f"- **{case}** · {questions[case]}")
        lines.append(
            f"  - 金标 `{gold['metric']}`、`{gold['kind']}`、`[{gold['start']}, {gold['end']})`、维度 `{gold['dimension']}`，预期 `{json.dumps(gold['values'], ensure_ascii=False)}`。"
        )
        if row.get("decision"):
            lines.append(
                f"  - 留存模型计划 `{json.dumps(row.get('proposal'), ensure_ascii=False)}`。实际 `{json.dumps(row['values'], ensure_ascii=False)}`。查询 ID "
                + "、".join(f"`{item['id']}`" for item in row["evidence"])
                + "，完整指纹见逐题记录。"
            )
            lines.append(
                "  - 影响涉及趋势中空月的计数口径。可在未来分别维护计数的零值和比率的缺失值，并以新用例验收。"
            )
        else:
            lines.append(
                f"  - 两次均在执行前报 `{row['steps'][-1]['error']}`。拒绝分支没有保存原模型参数，实际无 SQL、查询 ID 或返回值。本地确定性重放可定位窗口混淆，不能还原供应商提案。"
            )
            lines.append(
                "  - 影响涉及显式参考日与相对目标期的组合。未来可分别解析两者，再校验范围。"
            )
    lines.extend(
        [
            "",
            "### 安全及回归验证",
            "",
            "复用冻结版本的只读授权、表字段权限、SQL Guard、资源限制及 RAG 注入防护。成功查询中核对数据快照绑定、Query ID 与授权执行指纹。业务意图由计划与金标比较，数值由独立 SQLite 结果核验，证据门禁校验查询及陈述来源。三者分开统计。V1 的 201 个有效声明和 156 个构造异常保留在原报告，V2 的 221 和 172 来自本轮正式实验中实际执行的回放。",
            "",
            "冻结版本的本地日志显示全量 pytest 261/261，含 R1 专项 12 项及 Evidence Validation 专项 4 项。DuckDB、ClickHouse 独立金标各 36/36。知识检索 24 道引用正确，4/4 预期无匹配。NYC 鉴证沿用留存样本，保留样本范围及负金额排除口径。收尾只重算报告并复核代码摘要、Ruff 与格式，无需重跑实验或回归。",
        ]
    )
    added = {
        "attempts": usage["attempts"] - 262,
        "input": usage["input"] - 293392,
        "output": usage["output"] - 40333,
        "fee": Decimal(usage["cost"]) - Decimal("0.079592880"),
    }
    lines.extend(
        [
            "",
            "## 用量与复现",
            "",
            f"R1 实际新增 {added['attempts']} 次请求、{added['input']} 输入与 {added['output']} 输出 tokens，估算 US$ {added['fee']}。原开发集 10 次、已见诊断 12 次、V2 正式评估 200 次。",
            f"P5 历次共 {usage['attempts']} 次请求、{usage['input']} 输入、{usage['output']} 输出 tokens，按官方峰值费率估算 US$ {usage['cost']}。P5-02 产品预留仍隔离。",
            "V2 按冻结配置执行，正式结果未用于调参。逐题白名单保留模型结构化决定、查询证据和 Token，本机台账另留分阶段记录。"
            "离线重算可通过生成器重新构建 V2 与 SQLite 金标，使用报告脚本从实验留存资料重建报告和图表。",
            "",
            "| 阶段 | 已记账请求 | 同槽位二次请求 |",
            "|---|---:|---:|",
            *[
                f"| {stage} | {count} | {retries} |"
                for stage, count, retries in request_stages
            ],
            "",
            f"剩余 {642 - usage['attempts']} 次，含 P5-02 的 8 次独立保留。台账累计 {usage['attempts']} 次均为 HTTP 200 且有用量。表中二次请求已计入总量，HTTP 成功仍可能伴随业务计划或协议失败。恢复整理新增真实请求 0 次。费用为历史用量按批准峰值费率估算。",
            "",
            "[冻结结果与摘要](../benchmarks/p5_v2/outcomes/results.json) · [逐题脱敏记录](../benchmarks/p5_v2/outcomes/trial-evidence.json) · [方案与复现命令](P5_OPTIMIZATION_PLAN.md#8-实施与复现记录) · [Evaluation V1](P5_EVALUATION.md)",
        ]
    )
    (root / "docs/P5_EVALUATION_V2.md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path("logs/p5"))
    args = parser.parse_args()
    report(Path.cwd(), args.directory)
