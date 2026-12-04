import json
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from nabi_collector.runner import run_collection
from nabi_collector.sources import MockCollector

if TYPE_CHECKING:
    from pyspark.sql import SparkSession


BRONZE_SCHEMA = (
    "schema_version INT, source STRING, record_type STRING, source_record_id STRING, "
    "collection_id STRING, target_region STRING, language STRING, event_region STRING, "
    "event_time TIMESTAMP, published_at TIMESTAMP, collected_at TIMESTAMP, payload STRING, "
    "ingest_date DATE"
)


@pytest.fixture(scope="module")
def spark(tmp_path_factory: pytest.TempPathFactory) -> Iterator["SparkSession"]:
    sql = pytest.importorskip(
        "pyspark.sql", reason="the existing environment has no PySpark installation"
    )
    warehouse = tmp_path_factory.mktemp("spark-warehouse")
    session = (
        sql.SparkSession.builder.master("local[2]")
        .appName("nabi-bronze-integration")
        .config("spark.ui.enabled", "false")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.shuffle.partitions", "2")
        .config("spark.sql.warehouse.dir", str(warehouse))
        .getOrCreate()
    )
    try:
        yield session
    finally:
        session.stop()


def test_spark_batch_reads_bronze_v1(spark: "SparkSession", tmp_path: Path) -> None:
    result = run_collection(MockCollector(), tmp_path, "batch-test")
    bronze = tmp_path / "bronze/v1"
    rows = spark.read.schema(BRONZE_SCHEMA).json(str(bronze)).collect()

    assert len(rows) == 2
    assert {row.record_type for row in rows} == {"news", "video"}
    for row in rows:
        assert (row.schema_version, row.source, row.collection_id) == (1, "mock", "batch-test")
        assert isinstance(row.ingest_date, date)
        assert row.ingest_date == result.completion.ingest_date
        assert row.collected_at is not None
        assert "별빛시" in json.loads(row.payload)["title"]


def test_spark_streaming_discovers_new_file(spark: "SparkSession", tmp_path: Path) -> None:
    run_collection(MockCollector(), tmp_path, "stream-first")
    bronze = tmp_path / "bronze/v1"
    records = spark.readStream.schema(BRONZE_SCHEMA).json(str(bronze))
    query = (
        records.writeStream.format("memory")
        .queryName("nabi_bronze_stream")
        .option("checkpointLocation", str(tmp_path / "checkpoints"))
        .start()
    )
    try:
        query.processAllAvailable()
        assert spark.table("nabi_bronze_stream").count() == 2
        run_collection(MockCollector(), tmp_path, "stream-second")
        query.processAllAvailable()
        rows = spark.table("nabi_bronze_stream").groupBy("collection_id").count().collect()
        assert {row.collection_id: row["count"] for row in rows} == {
            "stream-first": 2, "stream-second": 2,
        }
    finally:
        query.stop()
