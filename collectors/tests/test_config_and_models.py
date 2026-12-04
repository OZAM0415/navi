import json
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from nabi_collector.config import DEFAULT_DATA_DIR, data_directory
from nabi_collector.models import BronzeRecord, SourceRecord


def test_data_directory_configuration(tmp_path: Path) -> None:
    environment = {"NABI_DATA_DIR": str(tmp_path / "env")}
    assert data_directory(str(tmp_path / "cli"), environment) == tmp_path / "cli"
    assert data_directory(None, environment) == tmp_path / "env"
    assert data_directory(None, {}) == DEFAULT_DATA_DIR
    with pytest.raises(ValueError):
        data_directory(None, {"NABI_DATA_DIR": " "})


def test_bronze_v1_preserves_payload_and_distinct_metadata() -> None:
    korea_time = timezone(timedelta(hours=9))
    source_record = SourceRecord(
        record_type="news",
        payload={"title": "연구팀 모의 기사", "stats": {"views": 0}},
        target_region="KR",
        language="ko",
        event_region="JP",
        event_time=datetime(2026, 1, 1, 8, 30, tzinfo=korea_time),
    )
    record = BronzeRecord.from_source(
        source_record,
        source="mock",
        collection_id="example",
        collected_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    assert record.schema_version == 1
    assert record.event_time == "2025-12-31T23:30:00Z"
    assert record.collected_at == "2026-01-01T00:00:00Z"
    assert record.published_at is None
    assert record.source_record_id is None
    assert (record.target_region, record.language, record.event_region) == ("KR", "ko", "JP")
    assert isinstance(record.payload, str)
    assert json.loads(record.payload) == source_record.payload


@pytest.mark.parametrize(
    "source_record",
    [
        SourceRecord("news", {"score": float("nan")}),
        SourceRecord("news", {}, published_at=datetime(2026, 1, 1)),
        SourceRecord("news", {}, source_record_id=" "),
    ],
)
def test_bronze_rejects_invalid_source_records(source_record: SourceRecord) -> None:
    with pytest.raises(ValueError):
        BronzeRecord.from_source(
            source_record,
            source="mock",
            collection_id="example",
            collected_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
