"""Prepare and verify a frozen Spark search snapshot with synthetic vectors."""

import argparse
import json
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

from pyspark.sql import functions as F

from ai.contract import DIMENSION, MOCK_MODEL_ID, MOCK_REVISION, PREPROCESSING
from analysis.event_catalog import atomic_json
from analysis.events import EmbeddingSpace
from tests.spark_gold_scenario import prepare, run_job, session

SPACE = EmbeddingSpace("mock", MOCK_MODEL_ID, MOCK_REVISION, PREPROCESSING, "mock", DIMENSION)


def prepare_pending(root: Path) -> None:
    spark = session("prepare-search-pending")
    try:
        for batch in (root / "silver/v1/mock/batches").iterdir():
            if not batch.is_dir():
                continue
            documents = spark.read.parquet(str(batch / "documents")).select("doc_id", "revision_id", "is_mock")
            documents.withColumn("status", F.when(F.col("doc_id") == "c", "blocked_source_rights")
                                 .otherwise("pending")).write.parquet(str(batch / "embedding_pending"))
    finally:
        spark.stop()
    state = root / "embeddings/v1/mock/mock/ab"
    state.mkdir(parents=True)
    for doc, revision, first, second in (("a", "v1", 1, 0), ("b", "v1", 0, 1), ("b", "v2", 0.8, 0.6), ("c", "v1", 1, 0)):
        # Even a forged completion record for the blocked synthetic document must be ignored.
        record = {**asdict(SPACE), "doc_id": doc, "revision_id": revision, "status": "embedded",
                  "vector": [first, second] + [0.0] * (DIMENSION - 2)}
        atomic_json(state / f"{doc}-{revision}.json", record)
    atomic_json(state / "b-foreign.json", {**record, "doc_id": "b", "revision_id": "v2", "model_revision": "wrong"})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    root = parser.parse_args().root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    prepare(root, SPACE)
    prepare_pending(root)
    gold = run_job(root)
    output = root / "snapshot"
    subprocess.run([
        sys.executable, "-B", "-m", "jobs.batch.search_snapshot", "--silver-root", str(root / "silver"),
        "--gold-root", gold["gold_path"], "--catalog-root", str(root / "catalog"),
        "--embedding-state", str(root / "embeddings"), "--space", str(root / "space.json"),
        "--event-policy", str(root / "policy.json"), "--output", str(output),
    ], check=True)
    spark = session("verify-search-snapshot")
    try:
        docs = spark.read.parquet(str(output / "parquet/documents")).orderBy("doc_id").collect()
        assert [(row.doc_id, row.revision_id) for row in docs] == [("a", "v1"), ("b", "v2")]
        assert docs[1].vector[:2] == [0.8, 0.6] and len(docs[1].vector) == DIMENSION
        event, = spark.read.parquet(str(output / "parquet/events")).collect()
        assert event.doc_id == "a" and event.event_id == docs[0].event_id
        assert json.loads((output / "snapshot.json").read_bytes())["references"]["gold_generation"] == gold["generation"]
        print(json.dumps({"exported_document_revisions": [[doc.doc_id, doc.revision_id] for doc in docs],
                          "events": 1, "blocked_exported": 0, "dimension": DIMENSION}), flush=True)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
