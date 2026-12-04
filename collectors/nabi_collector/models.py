import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal, get_args


RecordType = Literal["news", "video", "post", "comment"]
SCHEMA_VERSION = 1
IDENTIFIER = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")


def validate_identifier(value: str) -> None:
    if not IDENTIFIER.fullmatch(value):
        raise ValueError("invalid source or collection identifier")


def _utc_text(value: datetime) -> str:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("a timestamp must include a UTC offset")
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class SourceRecord:
    record_type: RecordType
    payload: dict[str, object]
    source_record_id: str | None = None
    target_region: str | None = None
    language: str | None = None
    event_region: str | None = None
    event_time: datetime | None = None
    published_at: datetime | None = None


@dataclass(frozen=True)
class BronzeRecord:
    source: str
    record_type: RecordType
    source_record_id: str | None
    collection_id: str
    target_region: str | None
    language: str | None
    event_region: str | None
    event_time: str | None
    published_at: str | None
    collected_at: str
    payload: str
    schema_version: int = field(init=False, default=SCHEMA_VERSION)

    @classmethod
    def from_source(
        cls,
        record: SourceRecord,
        *,
        source: str,
        collection_id: str,
        collected_at: datetime,
    ) -> "BronzeRecord":
        if record.record_type not in get_args(RecordType):
            raise ValueError("invalid record type")
        if not isinstance(record.payload, dict):
            raise ValueError("payload must be a JSON object")
        for value in (
            record.source_record_id, record.target_region, record.language, record.event_region
        ):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError("record metadata must be a nonempty string or null")
        return cls(
            source=source,
            record_type=record.record_type,
            source_record_id=record.source_record_id,
            collection_id=collection_id,
            target_region=record.target_region,
            language=record.language,
            event_region=record.event_region,
            event_time=_utc_text(record.event_time) if record.event_time is not None else None,
            published_at=_utc_text(record.published_at) if record.published_at is not None else None,
            collected_at=_utc_text(collected_at),
            payload=json.dumps(
                record.payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")
            ),
        )
