"""Measure bounded Topic discovery with synthetic normalized 1,024-dimensional vectors."""

import argparse
import json
import math
import platform
import resource
import time
from pathlib import Path

from ai.contract import DIMENSION
from analysis.events import EmbeddingSpace, canonical, digest
from analysis.topic_batch import BatchInputs, rebuild
from analysis.topic_discovery import Evidence
from analysis.topic_inputs import TopicInput
from analysis.topics import TopicDocument, load_policy

OBSERVED = "2026-11-30T12:00:00.000000+00:00"
CUTOFF = "2026-12-01T00:00:00.000000+00:00"


def sample(count: int, space: EmbeddingSpace) -> tuple[TopicInput, dict]:
    documents, evidence = {}, {}
    for index in range(count):
        identity = f"synthetic-{index:05d}"
        angle = index / count * 0.06
        vector = (math.cos(angle), math.sin(angle), *([0.0] * (DIMENSION - 2)))
        documents[identity] = TopicDocument(
            space, "mock", identity, "r1", identity, "fixture", digest(identity),
            OBSERVED, digest(["embedding", identity]), digest(vector), vector, {},
        )
        evidence[identity] = Evidence(origin_ref=f"fixture/{identity}")
    manifest = {"generation": digest(["synthetic", count]), "identity": {
        "rights_generation": digest("fixture"), "silver_as_of": CUTOFF,
    }}
    return TopicInput(manifest, documents, []), evidence


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sizes", type=int, nargs="+")
    parser.add_argument("--policy", type=Path, default=Path("analysis/topic_policy.synthetic.json"))
    args = parser.parse_args()
    policy = load_policy(args.policy)
    space = EmbeddingSpace("mock", "fixture/benchmark", "r1", "fixture-v1", "fixture", DIMENSION)
    for count in args.sizes:
        if not 1 <= count <= 1000:
            parser.error("Use 1–1000 synthetic documents")
        view, evidence = sample(count, space)
        inputs = BatchInputs(view, policy, {}, evidence, {})
        start = time.perf_counter()
        catalog = rebuild({}, inputs, "benchmark")
        elapsed = time.perf_counter() - start
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        rss_bytes = rss if platform.system() == "Darwin" else rss * 1024
        print(json.dumps({
            "documents": count, "dimension": DIMENSION, "seconds": round(elapsed, 6),
            "documents_per_second": round(count / elapsed, 2),
            "driver_process_peak_rss_bytes": rss_bytes, "catalog_payload_bytes": len(canonical(catalog)),
            **catalog["metrics"],
        }))


if __name__ == "__main__":
    main()
