"""Filesystem references shared by Spark jobs and local derived-data readers."""
import json
from pathlib import Path

from analysis.events import digest, utc

PROCESSING_VERSION = "bronze-to-silver-v1"
BATCH_TABLES = ("documents", "quarantine", "lineage", "embedding_pending")


def batch_directories(target: Path) -> list[Path]:
    return sorted(
        path for path in (target / "batches").glob("*")
        if path.is_dir() and path.name.isascii() and path.name.isdecimal()
    )


def select_silver(target: Path, as_of: str) -> tuple[list[Path], str]:
    batches, fingerprints = [], []
    for batch in batch_directories(target):
        metrics = json.loads((batch / "metrics.json").read_bytes())
        if utc(metrics["processed_at"]) <= as_of:
            batches.append(batch)
            fingerprints.append((batch.name, digest(metrics)))
    if not batches:
        raise ValueError("No Silver batches eligible at analysis as_of")
    binding = json.loads((target / "_stream.json").read_bytes())
    return batches, digest({"root": str(target), "binding": binding, "batches": fingerprints})
