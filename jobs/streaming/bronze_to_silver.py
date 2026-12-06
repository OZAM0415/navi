"""Validate Bronze v1 and publish restart-safe Silver microbatches."""

import argparse
import fcntl
import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from pyspark.sql import Column, DataFrame, SparkSession, Window, functions as F

from jobs.streaming.bronze_decode import DECODED_SCHEMA, decode_bronze

VERSION = 1
PROCESSING_VERSION = "bronze-to-silver-v1"
BATCH_MEMBERS = ("documents", "quarantine", "lineage", "embedding_pending", "metrics.json")
CONTENT_FIELDS = (
    "record_type", "title", "canonical_url", "publisher", "license_code", "approve_date_raw",
    "ministry_code", "language", "target_region", "event_region", "event_time", "published_at",
)
LINEAGE_FIELDS = (
    "doc_id", "revision_id", "source", "source_record_id", "collection_id", "collected_at",
    "bronze_file", "bronze_sha256", "batch_id",
)


def decoded_rows(batch: DataFrame, dataset: str) -> DataFrame:
    decoder = F.udf(decode_bronze, DECODED_SCHEMA)
    return batch.select(
        "bronze_file", F.sha2("value", 256).alias("bronze_sha256"),
        decoder("value", "bronze_file", F.lit(dataset)).alias("decoded"),
    ).select("bronze_file", "bronze_sha256", "decoded.*")


def hash_struct(*fields: str) -> Column:
    canonical = F.to_json(
        F.struct(*fields), {"ignoreNullFields": "false", "timeZone": "UTC",
                            "timestampFormat": "yyyy-MM-dd'T'HH:mm:ss.SSSSSSXXX"}
    )
    return F.sha2(canonical, 256)


def identify_documents(valid: DataFrame, dataset: str, batch_id: int, processed_at: datetime) -> DataFrame:
    return (
        valid.drop("error_code")
        .withColumnRenamed("schema_version", "bronze_schema_version")
        .withColumn("schema_version", F.lit(VERSION))
        .withColumn("processing_version", F.lit(PROCESSING_VERSION))
        .withColumn("is_mock", F.lit(dataset == "mock"))
        .withColumn("batch_id", F.lit(batch_id).cast("long"))
        .withColumn("processed_at", F.lit(processed_at))
        .withColumn("event_time_basis", F.when(F.col("event_time").isNotNull(), "source_event_time")
                    .otherwise("unavailable"))
        .withColumn("doc_id", hash_struct("source", "source_record_id"))
        .withColumn("content_hash", hash_struct(*CONTENT_FIELDS))
        .withColumn("revision_id", hash_struct("doc_id", "content_hash"))
    )


def classify_revisions(documents: DataFrame, previous: DataFrame | None) -> DataFrame:
    order = Window.partitionBy("revision_id").orderBy("collected_at", "bronze_file", "bronze_sha256")
    ranked = documents.withColumn("ordinal", F.row_number().over(order))
    if previous is not None:
        known = previous.select("revision_id").distinct().withColumn("seen", F.lit(True))
        ranked = ranked.join(known, "revision_id", "left")
        duplicate = (F.col("ordinal") > 1) | F.coalesce(F.col("seen"), F.lit(False))
    else:
        duplicate = F.col("ordinal") > 1
    return ranked.withColumn("is_duplicate", duplicate).drop("ordinal", "seen")


def batch_directories(target: Path) -> list[Path]:
    return sorted(
        path for path in (target / "batches").glob("*")
        if path.is_dir() and path.name.isascii() and path.name.isdecimal()
    )


def read_current_documents(
    session: SparkSession, target: Path, *, batches: list[Path] | None = None, observed_through: datetime | None = None,
) -> DataFrame:
    """Resolve one current row per document from one listing of committed batches."""
    if batches is None:
        batches = batch_directories(target)
    if not batches:
        raise FileNotFoundError(f"No Silver batches published at {target}")
    documents = session.read.parquet(*(str(batch / "documents") for batch in batches))
    observations = session.read.parquet(*(str(batch / "lineage") for batch in batches))
    if observed_through is not None:
        observations = observations.where(F.col("collected_at") <= F.lit(observed_through))
    latest = Window.partitionBy("doc_id").orderBy(
        F.desc("collected_at"), F.desc("batch_id"), F.desc("bronze_file"), F.desc("bronze_sha256")
    )
    heads = observations.withColumn("ordinal", F.row_number().over(latest)).where("ordinal = 1")
    return documents.join(
        heads.select("doc_id", "revision_id", F.col("collected_at").alias("last_observed_at")),
        ["doc_id", "revision_id"],
    )


class SilverWriter:
    def __init__(self, source: Path, target: Path, checkpoint: Path, dataset: str) -> None:
        self.source = source
        self.target = target
        self.checkpoint = checkpoint
        self.dataset = dataset

    def binding(self) -> dict[str, str]:
        metadata = json.loads((self.checkpoint / "metadata").read_text(encoding="utf-8"))
        return {
            "spark_query_id": metadata["id"],
            "bronze_path": str(self.source),
            "dataset": self.dataset,
            "processing_version": PROCESSING_VERSION,
        }

    def check_state(self) -> None:
        checkpoint_target = self.checkpoint / "_silver_target"
        if checkpoint_target.exists() and checkpoint_target.read_text(encoding="utf-8") != str(self.target):
            raise RuntimeError("The Spark checkpoint is bound to a different Silver output")
        batches = batch_directories(self.target)
        published = {int(path.name) for path in batches}
        committed = {
            int(path.name) for path in (self.checkpoint / "commits").glob("*")
            if path.is_file() and path.name.isascii() and path.name.isdecimal()
        }
        ledger = self.target / "_stream.json"
        if (published or committed) and not ledger.is_file():
            raise RuntimeError("Silver and checkpoint history require their stream binding")
        if committed - published:
            raise RuntimeError("A Spark checkpoint commit is missing its Silver batch")
        if published and (min(published) != 0 or max(published) + 1 != len(published)):
            raise RuntimeError("Silver batch history has a gap")
        if any(not (batch / member).exists() for batch in batches for member in BATCH_MEMBERS):
            raise RuntimeError("A published Silver batch is incomplete")
        if ledger.is_file():
            if not (self.checkpoint / "metadata").is_file():
                raise RuntimeError("The Silver output is bound to a missing checkpoint")
            if json.loads(ledger.read_text(encoding="utf-8")) != self.binding():
                raise RuntimeError("Silver source, dataset, processing version or checkpoint changed")
        if not checkpoint_target.exists():
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", prefix="._silver_target-", dir=self.checkpoint, delete=False
            ) as marker:
                marker.write(str(self.target))
            os.rename(marker.name, checkpoint_target)

    def publish(self, batch: DataFrame, batch_id: int) -> None:
        final = self.target / "batches" / f"{batch_id:020d}"
        if final.is_dir():
            print(json.dumps({"event": "silver_batch_reused", "dataset": self.dataset, "batch_id": batch_id}), flush=True)
            return

        staging = self.target / ".staging"
        staging.mkdir(mode=0o700, parents=True, exist_ok=True)
        stage = Path(tempfile.mkdtemp(prefix=f"{batch_id:020d}-", dir=staging))
        binding_file = self.target / "_stream.json"
        if not binding_file.exists():
            temporary_binding = stage / "_stream.json"
            temporary_binding.write_text(json.dumps(self.binding(), sort_keys=True), encoding="utf-8")
            temporary_binding.chmod(0o600)
            os.rename(temporary_binding, binding_file)

        processed_at = datetime.now(UTC)
        rows = decoded_rows(batch, self.dataset).persist()
        classified = None
        try:
            session = batch.sparkSession
            previous_paths = [str(path / "documents") for path in batch_directories(self.target)]
            previous = session.read.parquet(*previous_paths) if previous_paths else None
            valid = identify_documents(rows.where("error_code IS NULL"), self.dataset, batch_id, processed_at)
            classified = classify_revisions(valid, previous).persist()
            accepted = classified.where("NOT is_duplicate").drop("is_duplicate")
            quarantine = rows.where("error_code IS NOT NULL").select("bronze_file", "bronze_sha256", "error_code")
            quarantine = quarantine.withColumn("dataset", F.lit(self.dataset)).withColumn(
                "batch_id", F.lit(batch_id).cast("long")
            ).withColumn("processed_at", F.lit(processed_at))
            pending = accepted.select("doc_id", "revision_id", "source", "is_mock", "processed_at").withColumn(
                "pending_id", hash_struct("doc_id", "revision_id")
            ).withColumn(
                "status", F.lit("pending" if self.dataset == "mock" else "blocked_source_rights")
            ).withColumn(
                "reason", F.lit("ai_endpoint_unconfigured" if self.dataset == "mock" else "embedding_permission_unverified")
            )
            lineage = classified.select(*LINEAGE_FIELDS, "is_duplicate")

            errors = {row.error_code: row["count"] for row in quarantine.groupBy("error_code").count().collect()}
            counts = {row.is_duplicate: row["count"] for row in classified.groupBy("is_duplicate").count().collect()}
            inserted, duplicates, rejected = counts.get(False, 0), counts.get(True, 0), sum(errors.values())
            metrics = {
                "event": "silver_batch_published", "schema_version": VERSION, "processing_version": PROCESSING_VERSION,
                "dataset": self.dataset, "batch_id": batch_id, "processed_at": processed_at.isoformat(),
                "input_count": inserted + duplicates + rejected,
                "document_revision_count": inserted, "duplicate_count": duplicates,
                "quarantine_count": rejected, "error_counts": errors, "embedding_queue_count": inserted,
            }

            for name, output in (
                ("documents", accepted), ("quarantine", quarantine), ("lineage", lineage), ("embedding_pending", pending)
            ):
                output.write.parquet(str(stage / name))
            (stage / "metrics.json").write_text(json.dumps(metrics, sort_keys=True) + "\n", encoding="utf-8")
            os.rename(stage, final)
            print(json.dumps(metrics, sort_keys=True), flush=True)
        finally:
            if classified is not None:
                classified.unpersist()
            rows.unpersist()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bronze-root", type=Path, required=True, help="published .../bronze/v1 directory")
    parser.add_argument("--silver-root", type=Path, required=True)
    parser.add_argument("--checkpoint-root", type=Path, required=True)
    parser.add_argument("--dataset", choices=("real", "mock"), required=True)
    parser.add_argument("--available-now", action="store_true", help="drain available files and exit")
    args = parser.parse_args()

    source = args.bronze_root.resolve()
    target = (args.silver_root / f"v{VERSION}" / args.dataset).resolve()
    checkpoint = (args.checkpoint_root / f"silver-v{VERSION}" / args.dataset).resolve()
    roots = (source, target, checkpoint)
    if any(
        path.is_relative_to(other) or other.is_relative_to(path)
        for index, path in enumerate(roots) for other in roots[index + 1:]
    ):
        parser.error("Bronze, Silver and checkpoint directories must be separate")
    if not source.is_dir():
        parser.error("Expected an existing Bronze root")

    target.mkdir(mode=0o700, parents=True, exist_ok=True)
    (target / "batches").mkdir(mode=0o700, exist_ok=True)
    checkpoint.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (target / ".writer.lock").open("a") as output_lock, (checkpoint / ".writer.lock").open("a") as checkpoint_lock:
        fcntl.flock(output_lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(checkpoint_lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        writer = SilverWriter(source, target, checkpoint, args.dataset)
        writer.check_state()
        session = SparkSession.builder.appName(f"nabi-bronze-to-silver-{args.dataset}").getOrCreate()
        session.conf.set("spark.sql.session.timeZone", "UTC")
        try:
            bronze = (
                session.readStream.schema("value STRING").format("text")
                .option("recursiveFileLookup", "true").option("pathGlobFilter", "*.jsonl")
                .load(str(source)).select("value", F.input_file_name().alias("bronze_file"))
            )
            stream = bronze.writeStream.foreachBatch(writer.publish).option("checkpointLocation", str(checkpoint))
            stream = stream.trigger(availableNow=True) if args.available_now else stream.trigger(processingTime="60 seconds")
            query = stream.start()
            try:
                query.awaitTermination()
            finally:
                if query.isActive:
                    query.stop()
        finally:
            session.stop()


if __name__ == "__main__":
    main()
