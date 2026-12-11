"""Authorized Evaluation R1 extension of the existing P5 wire ledger."""

from pathlib import Path

from datapilot.llm.models import ModelError, ModelErrorCode
from datapilot.llm.p5_budget import (
    COST_CAP,
    INPUT_RESERVE,
    OUTPUT_CAP,
    OUTPUT_RESERVE,
    RESERVE,
    P5Ledger,
)

REQUEST_CAP = 642
NOMINAL_INPUT_CAP = 5_259_264
ACTUAL_INPUT_CAP = 3_948_544
PRODUCT_RESERVE = 8
R1_STAGES = {
    "r1_dev": 16,
    "r1_diagnostics": 24,
    "r1_v2_original": 120,
    "r1_v2_optimized": 120,
    "r1_v2_direct": 60,
    "r1_v2_rag_off": 32,
}


class R1Ledger(P5Ledger):
    """Use the existing transactions, endpoint guard and usage response hooks."""

    def __init__(self, path: Path):
        super().__init__(path)
        self.db.execute("""CREATE TABLE IF NOT EXISTS r1_response_tags(
            request_id INTEGER PRIMARY KEY, model TEXT, terminal_reason TEXT, tool_count INTEGER
        )""")

    def after(self, response):
        attempt = self.active
        super().after(response)
        if response.status_code != 200:
            return
        try:
            payload = response.json()
            first = payload["choices"][0]
            model = payload.get("model")
            finish = first.get("finish_reason")
            calls = first["message"].get("tool_calls") or []
        except (KeyError, IndexError, TypeError, ValueError, AttributeError):
            return
        self.db.execute(
            "INSERT INTO r1_response_tags VALUES (?,?,?,?)",
            (
                attempt,
                model if model == "deepseek-flash" else "not_reported_or_other",
                finish
                if finish in ("stop", "tool_calls", "length", "content_filter")
                else None,
                len(calls) if isinstance(calls, list) else None,
            ),
        )

    def usage(self):
        usage = super().usage()
        counts = self.db.execute("SELECT stage, COUNT(*) FROM requests GROUP BY stage")
        usage["stage_attempts"].update(dict(counts))
        return usage

    def require_capacity(self, stage, count):
        summary = self.usage()
        if stage not in R1_STAGES or count < 0:
            raise ModelError(ModelErrorCode.BUDGET)
        if summary["stage_attempts"].get(stage, 0) + count > R1_STAGES[stage]:
            raise ModelError(ModelErrorCode.BUDGET)
        self.require_shared_capacity(count, summary)

    def require_shared_capacity(self, count, summary=None):
        usage = self.usage() if summary is None else summary
        held = PRODUCT_RESERVE - usage["stage_attempts"].get("product", 0)
        reserved = count + max(held, 0)
        if (
            count < 0
            or usage["uncertain"]
            or usage["attempts"] + reserved > REQUEST_CAP
            or (usage["attempts"] + reserved) * INPUT_RESERVE > NOMINAL_INPUT_CAP
            or usage["input"] + reserved * INPUT_RESERVE > ACTUAL_INPUT_CAP
            or usage["output"] + reserved * OUTPUT_RESERVE > OUTPUT_CAP
            or usage["cost"] + reserved * RESERVE > COST_CAP
        ):
            raise ModelError(ModelErrorCode.BUDGET)
