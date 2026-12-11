from datetime import datetime

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from datapilot.data.nyc_parquet import _amount, scan


def test_streaming_sample_preserves_source_position_and_quality(tmp_path):
    dates = [datetime(2025, 1, 1)] * 8 + [datetime(2025, 2, 1), None]
    path = tmp_path / "fixture.parquet"
    pq.write_table(
        pa.table(
            {
                "tpep_pickup_datetime": dates,
                "fare_amount": [
                    1.25,
                    -2.0,
                    None,
                    2.125,
                    0.0,
                    3.200000000000001,
                    1.0,
                    2.0,
                    1.0,
                    1.0,
                ],
                "total_amount": [3.0] * len(dates),
            }
        ),
        path,
        row_group_size=2,
    )
    rows, quality, population = scan(path, limit=3)
    assert scan(path, limit=3) == (rows, quality, population)
    assert len({row[0] for row in rows}) == 3
    assert (
        quality["scanned"] == 10
        and quality["eligible"] == 5
        and quality["excluded"] == 5
    )
    for label in (
        "missing_amount",
        "negative_amount",
        "precision_anomaly",
        "zero_amount",
        "rounded_noise",
        "outside_january",
        "missing_pickup_date",
    ):
        assert quality[label] == 1
    assert population == {"2025-01-01": 5}
    assert {row[0] for row in rows} <= {1, 5, 6, 7, 8}


def test_cent_conversion_does_not_silently_quantize_subcent_charge():
    assert _amount(3.200000000000001) == (320, True)
    assert _amount(12.34) == (1234, False)
    with pytest.raises(ValueError, match="off_cent"):
        _amount(1.235)
