"""Read committed Silver Pending on Spark and deliver synthetic titles from the Driver."""
import argparse
import json
import os
from collections.abc import Iterator
from pathlib import Path

from pyspark.sql import SparkSession, functions as F

from ai.consumer import EmbeddingClient, PendingConsumer
from ai.contract import ContractError, Item, Model, make_item, model_for
from jobs.streaming.bronze_to_silver import batch_directories

KEYS = ["doc_id", "revision_id"]


def read_items(spark: SparkSession, target: Path, model: Model, counts: dict) -> Iterator[Item]:
    batches = batch_directories(target)
    if not batches:
        return
    queue = spark.read.parquet(*(str(batch / "embedding_pending") for batch in batches))
    blocked = queue.where(F.col("status") == "blocked_source_rights").count()
    counts["blocked_source_rights"] = blocked
    if target.name != "mock":
        return
    eligible = "source = 'mock' AND is_mock = true"
    queue = queue.where(f"{eligible} AND status = 'pending'").select(*KEYS)
    documents = spark.read.parquet(*(str(batch / "documents") for batch in batches))
    documents = documents.where(eligible).select(*KEYS, "title")
    for row in queue.join(documents, KEYS, "left").toLocalIterator():
        try:
            yield make_item(model, "mock", row.doc_id, row.revision_id, row.title)
        except ContractError:
            counts["invalid_silver_item"] = counts.get("invalid_silver_item", 0) + 1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--silver-root", type=Path, required=True)
    parser.add_argument("--state-root", type=Path, required=True)
    parser.add_argument("--dataset", choices=("mock", "real"), required=True)
    parser.add_argument("--inference-mode", choices=("mock", "cpu", "cuda"), default="mock")
    parser.add_argument("--endpoint")
    args = parser.parse_args()
    target = args.silver_root.resolve() / "v1" / args.dataset
    state_root = args.state_root.resolve()
    silver_root = args.silver_root.resolve()
    if state_root.is_relative_to(silver_root) or silver_root.is_relative_to(state_root):
        parser.error("Silver and embedding state directories must be separate")
    if not target.is_dir():
        parser.error("Expected an existing Silver dataset directory")
    if args.dataset == "mock" and (not args.endpoint or not os.getenv("NABI_AI_TOKEN")):
        parser.error("Provide --endpoint and NABI_AI_TOKEN for synthetic delivery")

    model = model_for(args.inference_mode)
    session = SparkSession.builder.appName("nabi-embedding-pending").getOrCreate()
    session.conf.set("spark.sql.session.timeZone", "UTC")
    counts: dict = {}
    try:
        items = read_items(session, target, model, counts)
        if args.dataset == "mock":
            client = EmbeddingClient(args.endpoint, os.environ["NABI_AI_TOKEN"])
            counts.update(PendingConsumer(state_root, model, client).run(items))
        else:
            # In MVP, inspection of the real queue is read-only. No client is constructed.
            for _ in items:
                raise AssertionError("Real items must never be sent")
        print(json.dumps({"event": "embedding_pending_run", "dataset": args.dataset, **counts}, sort_keys=True), flush=True)
    finally:
        session.stop()


if __name__ == "__main__":
    main()
