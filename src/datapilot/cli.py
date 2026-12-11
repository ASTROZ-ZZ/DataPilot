"""Offline retail analysis entry point."""

import argparse
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from datapilot.agent import AgentStatus, QueryAgent
from datapilot.agent.analysis import (
    RETAIL_ANALYSIS_COLUMNS,
    OfflineRetailModel,
    is_denial_demo,
    retail_question,
)
from datapilot.application import DEMO_SOURCES
from datapilot.data.nyc_taxi import SOURCE_ID as NYC_SOURCE
from datapilot.engine import DuckDBEngine, import_retail
from datapilot.engine.models import EngineError
from datapilot.product import ProductError
from datapilot.semantic.registry import SemanticError
from datapilot.service import ApplicationService


def ask(args: argparse.Namespace) -> int:
    print(f"问题：{args.question}\n数据源：{args.source}\n参考日：{args.as_of}")
    try:
        analysis = retail_question(args.question, args.as_of)
    except ValueError:
        print(
            "状态：invalid_date\n答案：查询日期和参考日须有效，单日查询须早于参考日。"
        )
        return 2
    if analysis is None and not is_denial_demo(args.question):
        print(
            "状态：clarification\n答案：当前离线入口支持完整月份、线上渠道或指定单日的净营收问题。"
        )
        return 2

    try:
        with TemporaryDirectory(prefix="datapilot-ask-") as directory:
            source = import_retail(
                args.fixture,
                Path(directory) / "retail.duckdb",
                source_id=args.source,
                kind="csv",
                grants=RETAIL_ANALYSIS_COLUMNS,
            )
            with DuckDBEngine([source]) as engine:
                state = QueryAgent(
                    engine,
                    OfflineRetailModel(),
                    source_id=args.source,
                    analysis_date=args.as_of,
                    analysis=analysis,
                ).run(args.question)
    except (EngineError, OSError):
        print("状态：source_error\n答案：无法加载已授权的零售金标。")
        return 1

    claim = state["claim"]
    verdict = state["status"]
    print(f"状态：{verdict}")
    if claim is not None and analysis is not None:
        print(f"答案：{analysis.render(claim)}")
    else:
        print(
            f"答案：无法执行或核实本次查询（{state['error_code'] or state['termination_reason']}）。"
        )
    if analysis is not None:
        print(f"数据时间范围：[{analysis.start}, {analysis.end})")
    else:
        print("数据时间范围：未执行日期范围查询")
    for item in state["records"]:
        if item.result is None:
            continue
        evidence = item.result.evidence
        print(
            f"Query ID：{evidence.query_id}（{evidence.status}，已执行={evidence.execution_started}）"
        )
        print(
            f"证据：{evidence.operation}，快照 {evidence.snapshot_id}，返回 {evidence.returned_rows} 行，截断={evidence.truncated}"
        )
        print(f"执行 SQL 指纹：{evidence.executed_sql_sha256 or '未执行，无执行指纹'}")
        if evidence.error is not None:
            print(
                f"错误：{evidence.error.code}，引擎 retryable={evidence.error.retryable}"
            )
    if claim is not None:
        print(
            f"已绑定字段：{claim.field}，原值={claim.value_cents} 分，Query ID={claim.query_id}"
        )
    print("SQL：当前证据策略仅保存指纹，未保留可供回显的实际执行文本。")
    print(
        f"统计：模型 {state['model_calls']} 次，工具 {state['tool_calls']} 次，SQL 修复 {state['sql_repairs']} 次"
    )
    for repair in state["repairs"]:
        print(
            f"修复记录：工具尝试 {repair.attempt}，{repair.error_code}，Agent 可修复，Query ID={repair.query_id}"
        )
    print(
        "限制：离线零售合成金标，固定问题范围。按 UTC 订单日期归属，区间右端不含。完整月为日历口径，数据覆盖度未验证。"
    )
    return 0 if verdict == AgentStatus.COMPLETED else 1


def analyze(args: argparse.Namespace) -> int:
    service = ApplicationService.from_env(fixture_root=args.fixtures)
    try:
        result = service.product_analyze(
            args.source,
            args.question,
            args.as_of,
            mode=args.mode,
            backend=args.engine,
            include_knowledge=True,
        )
        report = result.markdown()
        if args.output:
            with args.output.open("x", encoding="utf-8") as handle:
                handle.write(report)
    except PermissionError:
        print("permission_denied：请使用已授权的数据源、引擎和聚合指标。")
        return 1
    except ProductError as exc:
        print(f"{exc.code}：{exc}")
        return 1 if exc.http_status in {403, 503} else 2
    except (EngineError, SemanticError, OSError):
        print("分析未发布。请检查指标、日期、维度、数据源配置或输出路径。")
        return 2
    print(report, end="")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(prog="datapilot")
    commands = parser.add_subparsers(required=True)
    command = commands.add_parser("ask", help="Run a supported retail question offline")
    command.add_argument("--source", choices=("retail_gold",), default="retail_gold")
    command.add_argument("--as-of", type=date.fromisoformat, default=date(2025, 5, 15))
    command.add_argument(
        "--fixture", type=Path, default=Path("tests/fixtures/retail_gold")
    )
    command.add_argument("question")
    command.set_defaults(run=ask)
    study = commands.add_parser("analyze", help="Run a verified business analysis")
    study.add_argument(
        "--source", choices=(*DEMO_SOURCES, NYC_SOURCE), default="retail_gold"
    )
    study.add_argument("--as-of", type=date.fromisoformat)
    study.add_argument("--fixtures", type=Path, default=Path("tests/fixtures"))
    study.add_argument("--mode", choices=("offline", "deepseek"), default="offline")
    study.add_argument("--engine", choices=("duckdb", "clickhouse"), default="duckdb")
    study.add_argument("--output", type=Path)
    study.add_argument("question")
    study.set_defaults(run=analyze)
    from datapilot.studio.entrypoints import configure_cli

    configure_cli(commands.add_parser("studio"), ApplicationService.from_env())
    args = parser.parse_args()
    raise SystemExit(args.run(args))
