"""Read committed Silver Pending on Spark and deliver eligible titles from the Driver."""
import argparse
import json
import os
from collections.abc import Iterator
from pathlib import Path

from pyspark.sql import SparkSession, functions as F

from ai.consumer import LEGACY_BLOCKED_STATUS, DeliveryError, EmbeddingClient, PendingConsumer, document_embedding_token
from ai.contract import REAL_PREVIEW_SOURCE, ContractError, Item, Model, make_item, model_for, validate_silver_ids
from jobs.streaming.bronze_to_silver import batch_directories, read_current_documents

KEYS = ["doc_id", "revision_id"]


def read_items(spark: SparkSession, target: Path, model: Model, counts: dict) -> Iterator[Item]:
    counts.update(queue_candidates=0, legacy_queue_count=0)
    batches = batch_directories(target)
    if not batches:
        return
    queue = spark.read.parquet(*(str(batch / "embedding_pending") for batch in batches))
    dataset = target.name
    if dataset == "mock":
        eligible = "source = 'mock' AND is_mock = true"
        queue = queue.where(f"{eligible} AND status = 'pending'").select(*KEYS).withColumn("legacy", F.lit(False))
        documents = spark.read.parquet(*(str(batch / "documents") for batch in batches))
        candidates = queue.join(documents.where(eligible).select(*KEYS, "title"), KEYS, "left")
    elif dataset == "real":
        if model != model_for("cuda"):
            raise ValueError("Real document embedding requires the pinned CUDA model")
        eligible = f"source = '{REAL_PREVIEW_SOURCE}' AND is_mock = false"
        # Old Silver used this marker for every real row, regardless of the current source policy.
        queue = queue.where(eligible).where(F.col("status").isin("pending", LEGACY_BLOCKED_STATUS)).groupBy(*KEYS).agg(
            F.min(F.when(F.col("status") == LEGACY_BLOCKED_STATUS, 1).otherwise(0)).alias("legacy"),
        )
        documents = read_current_documents(spark, target, batches=batches)
        candidates = queue.join(documents.where(eligible).select(*KEYS, "title"), KEYS)
    else:
        raise ValueError("Unknown Silver dataset")
    for row in candidates.toLocalIterator():
        try:
            if dataset == "real":
                validate_silver_ids(row.doc_id, row.revision_id)
            item = make_item(model, dataset, row.doc_id, row.revision_id, row.title)
        except ContractError:
            counts["invalid_silver_item"] = counts.get("invalid_silver_item", 0) + 1
            continue
        counts["queue_candidates"] += 1
        counts["legacy_queue_count"] += int(row.legacy)
        yield item


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--silver-root", type=Path, required=True)
    parser.add_argument("--state-root", type=Path, required=True)
    parser.add_argument("--dataset", choices=("mock", "real"), required=True)
    parser.add_argument("--inference-mode", choices=("mock", "cpu", "cuda"))
    parser.add_argument("--endpoint")
    parser.add_argument("--dry-run", action="store_true", help="report the current queue and saved state without delivery")
    args = parser.parse_args()
    target = args.silver_root.resolve() / "v1" / args.dataset
    state_root = args.state_root.resolve()
    silver_root = args.silver_root.resolve()
    if state_root.is_relative_to(silver_root) or silver_root.is_relative_to(state_root):
        parser.error("Silver and embedding state directories must be separate")
    if not target.is_dir():
        parser.error("Expected an existing Silver dataset directory")
    real = args.dataset == "real"
    model = model_for(args.inference_mode or ("cuda" if real else "mock"))
    if real and model != model_for("cuda"):
        parser.error("Real document embedding requires the pinned CUDA model")
    token = document_embedding_token() if real else os.getenv("NABI_AI_TOKEN")
    token_name = "NABI_AI_REAL_DOCUMENT_TOKEN" if real else "NABI_AI_TOKEN"
    if not args.dry_run and (not args.endpoint or not token):
        parser.error(f"Provide --endpoint and {token_name} for document delivery")
    client = None if args.dry_run else EmbeddingClient(args.endpoint, token)
    if real and client is not None:
        try:
            client.verify_document_access(model)
        except DeliveryError as error:
            parser.exit(75, json.dumps({"event": "embedding_pending_blocked", "reason": str(error)}) + "\n")

    session = SparkSession.builder.appName("nabi-embedding-pending").getOrCreate()
    session.conf.set("spark.sql.session.timeZone", "UTC")
    counts: dict = {}
    try:
        items = read_items(session, target, model, counts)
        consumer = PendingConsumer(state_root, model, client, dataset=args.dataset)
        if args.dry_run:
            delivery = consumer.inspect(items)
            delivery.setdefault("would_embed", 0)
        else:
            delivery = consumer.run(items, with_receipt=True)
            counts.setdefault("invalid_silver_item", 0)
            for outcome in ("embedded", "already_embedded", "already_failed", "already_final", "deferred",
                            "retryable_error", "permanent_error"):
                delivery.setdefault(outcome, 0)
        counts.update(delivery)
        event = "embedding_pending_plan" if args.dry_run else "embedding_pending_run"
        print(json.dumps({"event": event, "dataset": args.dataset, **counts}, sort_keys=True), flush=True)
    finally:
        session.stop()


if __name__ == "__main__":
    main()
