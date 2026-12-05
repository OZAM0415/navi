"""Exercise the Standalone cluster with published Bronze v1 files."""

import argparse
import json
import platform
import socket
from pathlib import Path

from pyspark.sql import DataFrame, SparkSession

BRONZE_SCHEMA = (
    "schema_version INT, source STRING, record_type STRING, source_record_id STRING, "
    "collection_id STRING, target_region STRING, language STRING, event_region STRING, "
    "event_time TIMESTAMP, published_at TIMESTAMP, collected_at TIMESTAMP, payload STRING, "
    "ingest_date DATE"
)


def executor_runtime(_: int) -> tuple[str, str]:
    return socket.gethostname(), platform.python_version()


def collection_counts(records: DataFrame) -> list[dict[str, str | int]]:
    return [
        row.asDict()
        for row in records.groupBy("source", "collection_id").count()
        .orderBy("source", "collection_id")
        .collect()
    ]


def verify_runtime(session: SparkSession) -> list[tuple[str, str]]:
    context = session.sparkContext
    driver = (socket.gethostname(), platform.python_version())
    executors = sorted(set(context.parallelize(range(2), 2).map(executor_runtime).collect()))
    if driver[0] != "spark-driver" or executors != [("spark-worker", driver[1])]:
        raise RuntimeError(f"Spark driver and worker Python runtime check failed: {driver}, {executors}")
    if context.master != "spark://spark-master:7077" or session.conf.get("spark.sql.session.timeZone") != "UTC":
        raise RuntimeError("Expected the configured Standalone master and UTC Spark session")
    return executors


def run_stream(session: SparkSession, data_root: Path, bronze: str) -> tuple[list[dict[str, str | int]], int]:
    output = str(data_root / "smoke" / "stream-output")
    checkpoint = str(data_root / "checkpoints" / "bronze-smoke")
    records = session.readStream.schema(BRONZE_SCHEMA).json(bronze)
    projected = records.select(
        "schema_version", "source", "collection_id", "source_record_id", "collected_at", "ingest_date"
    )
    query = (
        projected.writeStream.format("parquet")
        .outputMode("append")
        .option("checkpointLocation", checkpoint)
        .trigger(availableNow=True)
        .start(output)
    )
    try:
        if not query.awaitTermination(120):
            raise TimeoutError("Bronze file streaming verification did not finish in 120 seconds")
        input_rows = sum(progress.numInputRows for progress in query.recentProgress)
    finally:
        if query.isActive:
            query.stop()
    return collection_counts(session.read.parquet(output)), input_rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("batch", "stream"))
    parser.add_argument("--data-root", type=Path, default=Path("/nabi/data"))
    args = parser.parse_args()
    bronze = str(args.data_root / "bronze" / "v1")
    session = SparkSession.builder.appName(f"nabi-standalone-{args.mode}").getOrCreate()
    try:
        executors = verify_runtime(session)
        summary = {
            "mode": args.mode,
            "master": session.sparkContext.master,
            "spark_version": session.version,
            "driver_python": platform.python_version(),
            "executor_runtimes": executors,
            "session_timezone": session.conf.get("spark.sql.session.timeZone"),
        }
        if args.mode == "batch":
            summary["collections"] = collection_counts(session.read.schema(BRONZE_SCHEMA).json(bronze))
        else:
            summary["collections"], summary["input_rows"] = run_stream(session, args.data_root, bronze)
        print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    finally:
        session.stop()


if __name__ == "__main__":
    main()
