"""Validate one published Bronze v1 line without retaining a rejected payload."""

import json
import re
from datetime import UTC, datetime
from pathlib import PurePosixPath
from urllib.parse import parse_qsl, unquote, urlsplit

from jobs.bronze_v1 import OPTIONAL_METADATA, OPTIONAL_TIMES, RECORD_TYPES

DECODED_SCHEMA = (
    "error_code STRING, schema_version INT, source STRING, record_type STRING, source_record_id STRING, "
    "collection_id STRING, target_region STRING, language STRING, event_region STRING, "
    "event_time TIMESTAMP, published_at TIMESTAMP, collected_at TIMESTAMP, ingest_date DATE, "
    "title STRING, canonical_url STRING, publisher STRING, approve_date_raw STRING, "
    "ministry_code STRING, license_code STRING"
)
IDENTIFIER = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})")
SOURCES = {"policy-news": "real", "mock": "mock"}
CREDENTIAL_QUERY_KEYS = frozenset({"servicekey", "api_key", "apikey", "access_token", "token", "authorization"})


class InvalidBronze(ValueError):
    """A stable reason code safe to publish in quality output."""


def json_object(text: str, error_code: str) -> dict[str, object]:
    def pairs(pairs_list: list[tuple[str, object]]) -> dict[str, object]:
        result = dict(pairs_list)
        if len(result) != len(pairs_list):
            raise InvalidBronze(error_code)
        return result

    def reject_constant(_: str) -> None:
        raise InvalidBronze(error_code)

    try:
        value = json.loads(text, object_pairs_hook=pairs, parse_constant=reject_constant)
    except (ValueError, RecursionError) as error:
        raise InvalidBronze(error_code) from error
    if not isinstance(value, dict):
        raise InvalidBronze(error_code)
    return value


def text_field(values: dict[str, object], field: str, *, required: bool = False) -> str | None:
    value = values.get(field)
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip():
        raise InvalidBronze(f"invalid_{field}")
    try:
        value.encode("utf-8")
    except UnicodeError as error:
        raise InvalidBronze(f"invalid_{field}") from error
    return value.strip()


def utc_field(values: dict[str, object], field: str, *, required: bool = False) -> datetime | None:
    value = text_field(values, field, required=required)
    if value is None:
        return None
    if not TIMESTAMP.fullmatch(value):
        raise InvalidBronze(f"invalid_{field}")
    try:
        return datetime.fromisoformat(value).astimezone(UTC)
    except (ValueError, OverflowError) as error:
        raise InvalidBronze(f"invalid_{field}") from error


def policy_news_metadata(payload: dict[str, object], source_id: str) -> dict[str, str | None]:
    if payload.get("KoglType") != "1" or payload.get("provider") != "대한민국 정책브리핑":
        raise InvalidBronze("unapproved_policy_news_metadata")
    if text_field(payload, "NewsItemId", required=True) != source_id:
        raise InvalidBronze("source_record_id_mismatch")
    url = text_field(payload, "OriginalUrl", required=True)
    assert url is not None
    try:
        link = urlsplit(url)
    except ValueError as error:
        raise InvalidBronze("invalid_OriginalUrl") from error
    if (
        link.scheme not in {"http", "https"}
        or link.netloc not in {"www.korea.kr", "korea.kr"}
        or any(key.casefold() in CREDENTIAL_QUERY_KEYS for key, _ in parse_qsl(link.query, keep_blank_values=True))
    ):
        raise InvalidBronze("invalid_OriginalUrl")
    return {
        "title": text_field(payload, "Title", required=True),
        "canonical_url": link._replace(fragment="").geturl(),
        "publisher": "대한민국 정책브리핑",
        "license_code": "KOGL-1",
        "approve_date_raw": text_field(payload, "ApproveDate"),
        "ministry_code": text_field(payload, "MinisterCode"),
    }


def decode_bronze(line: str, file_uri: str, dataset: str) -> dict[str, object]:
    """Return the validated Silver input or one error code for this row."""
    try:
        source_record = json_object(line, "invalid_bronze_json")
        version = source_record.get("schema_version")
        if type(version) is not int or version != 1:
            raise InvalidBronze("unsupported_schema_version")
        source = text_field(source_record, "source", required=True)
        if source not in SOURCES:
            raise InvalidBronze("unsupported_source")
        if SOURCES[source] != dataset:
            raise InvalidBronze("dataset_mismatch")
        record_type = text_field(source_record, "record_type", required=True)
        if record_type not in RECORD_TYPES or (source == "policy-news" and record_type != "news"):
            raise InvalidBronze("invalid_record_type")
        source_id = text_field(source_record, "source_record_id", required=True)
        collection_id = text_field(source_record, "collection_id", required=True)
        if collection_id is None or IDENTIFIER.fullmatch(collection_id) is None:
            raise InvalidBronze("invalid_collection_id")
        collected_at = utc_field(source_record, "collected_at", required=True)
        assert collected_at is not None
        ingest_date = collected_at.date()
        file_parts = PurePosixPath(unquote(urlsplit(file_uri).path)).parts
        if file_parts[-3:] != (f"source={source}", f"ingest_date={ingest_date}", f"{collection_id}.jsonl"):
            raise InvalidBronze("bronze_path_mismatch")

        # Read the inner JSON as data. Only source-specific permitted metadata reaches Silver.
        payload_text = source_record.get("payload")
        if not isinstance(payload_text, str):
            raise InvalidBronze("invalid_payload_type")
        payload = json_object(payload_text, "invalid_payload_json")
        assert source_id is not None
        metadata = (
            policy_news_metadata(payload, source_id)
            if source == "policy-news"
            else {"title": text_field(payload, "title", required=True)}
        )
        return {
            "schema_version": version,
            "source": source,
            "record_type": record_type,
            "source_record_id": source_id,
            "collection_id": collection_id,
            "collected_at": collected_at,
            "ingest_date": ingest_date,
            **{field: text_field(source_record, field) for field in OPTIONAL_METADATA},
            **{field: utc_field(source_record, field) for field in OPTIONAL_TIMES},
            **metadata,
        }
    except InvalidBronze as error:
        return {"error_code": str(error)}
