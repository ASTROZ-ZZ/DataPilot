"""Host-owned schema for the small, hand-authored synthetic ride fixture."""

import pyarrow as pa

from datapilot.data.schema import TableSpec, _required_schema

RIDES_TABLES = {
    "trip_markets": TableSpec(
        _required_schema(market_id=pa.int64(), name=pa.string()),
        ("market_id",),
        "one row per trip market",
    ),
    "trips": TableSpec(
        _required_schema(
            trip_id=pa.int64(),
            market_id=pa.int64(),
            trip_date=pa.date32(),
            status=pa.string(),
            charged_cents=pa.int64(),
        ),
        ("trip_id",),
        "one row per synthetic trip",
        (("market_id", "trip_markets", "market_id"),),
    ),
}
