"""One bounded live DeepSeek run through the same service entry as Strategy Advisor."""

import json
import os
import sys
from pathlib import Path

from datapilot.service import ApplicationService
from datapilot.studio.model_config import _load_env_file
from datapilot.studio.workflow import AnalysisInput

root = Path(__file__).resolve().parents[1]
for key, value in _load_env_file(root / ".env").items():
    os.environ.setdefault(key, value)
os.environ["DATAPILOT_STUDIO_ROOT"] = str(root / "data/studio-acceptance-v1/workspace")
os.environ["DATAPILOT_ENABLE_DEEPSEEK"] = "1"
os.environ["DATAPILOT_STUDIO_POLICY"] = str(root / "logs/v1/final-live-policy.json")

QUESTION = (
    "三月购买用户变动对运营意味着什么？先和上月比，若下滑请定位渠道并建议如何查证。"
)
service = ApplicationService.from_env()
snapshot = service.studio().snapshot("custom_storefront")
request = AnalysisInput(
    source="custom_storefront",
    snapshot=snapshot.id,
    question=QUESTION,
    window={"start": "2025-03-01", "end": "2025-04-01"},
    required_metrics=("payers", "purchase_rate"),
)
report = service.analyst(request, mode="deepseek")
out = root / "logs/v1" / f"live-run-{sys.argv[1]}-{report['run_id']}.json"
out.write_text(json.dumps(report, ensure_ascii=False, indent=2))
print(
    report["run_id"],
    report["status"],
    report["stop_reason"],
    report["report_status"],
    report["model_calls"],
    report["query_calls"],
    len(report["facts"]),
)
print(out)
