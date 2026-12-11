"""Use the eight product requests reserved in the existing P5 ledger."""

from datapilot.llm.models import ModelError, ModelErrorCode
from datapilot.llm.p5_budget import (
    COST_CAP,
    INPUT_RESERVE,
    OUTPUT_CAP,
    OUTPUT_RESERVE,
    RESERVE,
)
from datapilot.llm.r1_budget import (
    ACTUAL_INPUT_CAP,
    NOMINAL_INPUT_CAP,
    PRODUCT_RESERVE,
    R1_STAGES,
    REQUEST_CAP,
    R1Ledger,
)


class ProductLedger(R1Ledger):
    def check_history(self):
        expected = dict.fromkeys(
            (f"r1_v2_{arm}" for arm in ("original", "optimized", "direct")), 60
        )
        expected.update(formal=240, r1_v2_rag_off=16)
        coverage = dict(
            self.db.execute("SELECT stage, COUNT(*) FROM trials GROUP BY stage")
        )
        counts = self.usage()["stage_attempts"]
        if (
            any(coverage.get(stage) != total for stage, total in expected.items())
            or sum(
                counts.get(stage, 0)
                for stage in (*R1_STAGES, "pilot", "formal", "repeat")
            )
            != 484
        ):
            raise ModelError(ModelErrorCode.CONFIG)

    def require_capacity(self, stage, count):
        usage = self.usage()
        attempts = usage["attempts"] + count
        if (
            stage != "product"
            or count < 0
            or usage["uncertain"]
            or usage["stage_attempts"].get("product", 0) + count > PRODUCT_RESERVE
            or attempts > REQUEST_CAP
            or attempts * INPUT_RESERVE > NOMINAL_INPUT_CAP
            or usage["input"] + count * INPUT_RESERVE > ACTUAL_INPUT_CAP
            or usage["output"] + count * OUTPUT_RESERVE > OUTPUT_CAP
            or usage["cost"] + count * RESERVE > COST_CAP
        ):
            raise ModelError(ModelErrorCode.BUDGET)
