import argparse
import json
from dataclasses import asdict
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from datapilot.agent.graph import QueryAgent
from datapilot.agent.state import AgentState, AgentStatus
from datapilot.engine import DuckDBEngine, import_retail
from datapilot.llm.models import ModelInput, ScriptedModel, ToolCall

_GOLD_SQL = """
SELECT SUM(paid_amount_cents - refund_amount_cents) AS net_revenue_cents
FROM orders
WHERE order_date >= DATE '2025-02-01' AND order_date < DATE '2025-05-01'
  AND status IN ('paid', 'refunded')
"""


def _finish(context: ModelInput) -> ToolCall:
    query_id = next(
        item["query_id"] for item in context.observations if "query_id" in item
    )
    return ToolCall("finish", json.dumps({"query_ids": [query_id]}))


def _output(state: AgentState) -> dict:
    fields = (
        "request_id",
        "source_id",
        "analysis_date",
        "status",
        "termination_reason",
        "error_code",
        "trace",
        "model_calls",
        "tool_calls",
        "sql_repairs",
        "references",
    )
    return {
        **{name: state[name] for name in fields},
        "records": [asdict(item) for item in state["records"]],
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the offline LangGraph retail demonstration."
    )
    parser.add_argument(
        "--fixture", type=Path, default=Path("tests/fixtures/retail_gold")
    )
    args = parser.parse_args()
    with TemporaryDirectory(prefix="datapilot-agent-") as directory:
        source = import_retail(
            args.fixture,
            Path(directory) / "gold.duckdb",
            source_id="retail_gold",
            kind="csv",
        )
        with DuckDBEngine([source]) as engine:
            accepted_model = ScriptedModel(
                [
                    ToolCall("get_schema", "{}"),
                    ToolCall("execute_sql", json.dumps({"sql": _GOLD_SQL})),
                    _finish,
                ]
            )
            denied_model = ScriptedModel(
                [
                    ToolCall(
                        "execute_sql", json.dumps({"sql": "SELECT * FROM orders"})
                    ),
                ]
            )
            normal = QueryAgent(
                engine,
                accepted_model,
                source_id="retail_gold",
                analysis_date=date(2025, 5, 15),
            ).run("最近三个完整月的净营收是多少？")
            denied = QueryAgent(engine, denied_model, source_id="retail_gold").run(
                "演示查询拒绝。"
            )
    print(
        json.dumps(
            {
                "mode": "offline_scripted",
                "normal": _output(normal),
                "denied": _output(denied),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    if (
        normal["status"] != AgentStatus.COMPLETED
        or denied["status"] != AgentStatus.DENIED
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
