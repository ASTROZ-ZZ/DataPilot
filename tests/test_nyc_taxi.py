import json

import pytest

from datapilot.data.nyc_taxi import verify


def test_public_sample_has_independent_snapshot_and_no_outside_rows(tmp_path):
    sample = tmp_path / "fixture.json"
    sample.write_text(
        json.dumps(
            [
                {
                    "pickup_date": "2025-01-01T00:00:00",
                    "fare_amount": "4.25",
                    "total_amount": "6.50",
                },
                {
                    "pickup_date": "2025-01-02T00:00:00",
                    "fare_amount": "-1.00",
                    "total_amount": "4",
                },
                {
                    "pickup_date": "2025-02-01T00:00:00",
                    "fare_amount": "2",
                    "total_amount": "4",
                },
            ]
        )
    )
    result = verify(sample)
    assert result["source"] == "nyc_taxi_yellow_sample"
    assert result["downloaded_rows"] == 3 and result["accepted_rows"] == 1
    assert result["excluded"] == {
        "malformed_or_outside_period": 1,
        "invalid_or_negative_amount": 1,
    }
    assert (
        result["metered_fare_cents"] == 425 and result["recorded_charge_cents"] == 650
    )
    assert result["evidence"]["status"] == "ok" and result["evidence"]["snapshot_id"]


def test_public_sample_rejects_fields_outside_projection(tmp_path):
    sample = tmp_path / "fixture.json"
    sample.write_text('[{"pickup_date":"2025-01-01", "unexpected": "value"}]')
    with pytest.raises(ValueError, match="Unexpected field"):
        verify(sample)
