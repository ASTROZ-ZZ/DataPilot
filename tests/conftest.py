from pathlib import Path

import pytest

from datapilot.engine import DuckDBEngine, import_retail

GOLD = Path(__file__).parent / "fixtures" / "retail_gold"


@pytest.fixture(scope="module")
def retail_engine(tmp_path_factory):
    source = import_retail(
        GOLD,
        tmp_path_factory.mktemp("semantic") / "gold.duckdb",
        source_id="retail_gold",
        kind="csv",
    )
    with DuckDBEngine([source]) as engine:
        yield engine
