"""The existing Collector envelope and the fields used to decode it."""

BRONZE_SCHEMA = (
    "schema_version INT, source STRING, record_type STRING, source_record_id STRING, "
    "collection_id STRING, target_region STRING, language STRING, event_region STRING, "
    "event_time TIMESTAMP, published_at TIMESTAMP, collected_at TIMESTAMP, payload STRING, "
    "ingest_date DATE"
)

OPTIONAL_METADATA = ("target_region", "language", "event_region")
OPTIONAL_TIMES = ("event_time", "published_at")
RECORD_TYPES = frozenset({"news", "video", "post", "comment"})
