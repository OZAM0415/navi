"""Read committed Silver Pending on Spark and deliver eligible titles from the Driver."""
import argparse
import json
import os
from collections.abc import Iterator
from pathlib import Path

from pyspark.sql import SparkSession, functions as F

from ai.consumer import EmbeddingClient, PendingConsumer
from ai.contract import REAL_PREVIEW_SOURCE, ContractError, Item, Model, make_item, model_for, validate_silver_ids
from analysis.source_rights import RightsStore
from jobs.streaming.bronze_to_silver import batch_directories, read_current_documents

KEYS = ["doc_id", "revision_id"]


def read_items(
    spark: SparkSession, target: Path, model: Model, counts: dict, *, enable_real_preview: bool = False,
) -> Iterator[Item]:
    batches = batch_directories(target)
    if not batches:
        return
    queue = spark.read.parquet(*(str(batch / "embedding_pending") for batch in batches))
    blocked = queue.where(F.col("status") == "blocked_source_rights").count()
    counts["blocked_source_rights"] = blocked
    dataset = target.name
    if dataset == "mock":
        eligible, status = "source = 'mock' AND is_mock = true", "pending"
        documents = spark.read.parquet(*(str(batch / "documents") for batch in batches))
    elif dataset == "real" and enable_real_preview:
        if model != model_for("cuda"):
            raise ValueError("Real preview requires the pinned CUDA model")
        eligible, status = f"source = '{REAL_PREVIEW_SOURCE}' AND is_mock = false", "blocked_source_rights"
        documents = read_current_documents(spark, target, batches=batches)
    else:
        return
    queue = queue.where(f"{eligible} AND status = '{status}'").select(*KEYS)
    documents = documents.where(eligible).select(*KEYS, "title")
    if dataset == "real":
        candidates = queue.distinct().join(documents, KEYS)
    else:
        candidates = queue.join(documents, KEYS, "left")
    for row in candidates.toLocalIterator():
        try:
            if dataset == "real":
                validate_silver_ids(row.doc_id, row.revision_id)
            yield make_item(model, dataset, row.doc_id, row.revision_id, row.title)
        except ContractError:
            counts["invalid_silver_item"] = counts.get("invalid_silver_item", 0) + 1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--silver-root", type=Path, required=True)
    parser.add_argument("--state-root", type=Path, required=True)
    parser.add_argument("--dataset", choices=("mock", "real"), required=True)
    parser.add_argument("--inference-mode", choices=("mock", "cpu", "cuda"), default="mock")
    parser.add_argument("--endpoint")
    parser.add_argument("--enable-real-preview", action="store_true")
    parser.add_argument("--rights", type=Path)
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
    rights = None
    if args.enable_real_preview:
        if args.dataset != "real" or args.inference_mode != "cuda" or args.rights is None:
            parser.error("Real preview requires --dataset real, --inference-mode cuda and --rights")
        if not args.endpoint or not os.getenv("NABI_AI_REAL_PREVIEW_TOKEN"):
            parser.error("Provide --endpoint and NABI_AI_REAL_PREVIEW_TOKEN for real preview delivery")
        rights = RightsStore(args.rights)
        if any(rights.path.is_relative_to(path) or path.is_relative_to(rights.path) for path in (silver_root, state_root)):
            parser.error("Rights, Silver and embedding state must have separate paths")
        with rights.locked(read_only=True):
            rights.load()
    elif args.rights is not None:
        parser.error("--rights requires --enable-real-preview")

    model = model_for(args.inference_mode)
    session = SparkSession.builder.appName("nabi-embedding-pending").getOrCreate()
    session.conf.set("spark.sql.session.timeZone", "UTC")
    counts: dict = {}
    try:
        items = read_items(session, target, model, counts, enable_real_preview=args.enable_real_preview)
        if args.dataset == "mock":
            client = EmbeddingClient(args.endpoint, os.environ["NABI_AI_TOKEN"])
            counts.update(PendingConsumer(state_root, model, client).run(items))
        elif rights is not None:
            client = EmbeddingClient(args.endpoint, os.environ["NABI_AI_REAL_PREVIEW_TOKEN"])
            delivery = PendingConsumer(state_root, model, client, dataset="real", rights=rights).run(items)
            counts["delivery_blocked_source_rights"] = delivery.pop("blocked_source_rights", 0)
            counts.update(delivery)
        else:
            # Inspection never constructs a client or a consumer.
            for _ in items:
                raise AssertionError("Real inspection cannot yield items")
        print(json.dumps({"event": "embedding_pending_run", "dataset": args.dataset, **counts}, sort_keys=True), flush=True)
    finally:
        session.stop()


if __name__ == "__main__":
    main()
