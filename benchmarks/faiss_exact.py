"""Measure a single synthetic IndexFlatIP workload in an isolated process."""

import argparse
import json
import platform
import resource
import sys
import time
from pathlib import Path

import faiss
import numpy as np

from ai.contract import DIMENSION
from analysis.events import EmbeddingSpace
from analysis.search_contract import References
from analysis.search_store import publish
from analysis.vector_search import Evidence, Record, build_index


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("size", type=int, choices=(1000, 10000, 100000))
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    rng = np.random.default_rng(142)
    threads, k, searches = 1, 10, 40
    faiss.omp_set_num_threads(threads)
    space = EmbeddingSpace("mock", "fixture/benchmark", "seed-142", "norm-v1", "fixture", DIMENSION)
    vectors = rng.standard_normal((args.size, DIMENSION), dtype=np.float32)
    vectors /= np.sqrt(np.einsum("ij,ij->i", vectors, vectors))[:, None]
    queries = rng.standard_normal((searches + 3, DIMENSION), dtype=np.float32)
    queries /= np.linalg.norm(queries, axis=1, keepdims=True)

    start = time.perf_counter()
    records = (Record(space, Evidence(f"{i:06d}", f"{i:06d}", "v1", "synthetic", f"{i:06d}", "bench", "fixture"),
                      vector, "eligible") for i, vector in enumerate(vectors))
    docs = build_index(space, "documents", records)
    built = time.perf_counter()
    publish(args.output, space, References("1" * 64, "2" * 64, "3" * 64), docs, build_index(space, "events", []))
    published = time.perf_counter()
    first = docs.search(queries[0], k)
    scores = vectors @ queries[0]
    expected = np.argsort(-scores, kind="stable")[:k]
    assert [int(hit.evidence.key) for hit in first] == expected.tolist()
    assert np.allclose([hit.score for hit in first], scores[expected], atol=1e-6)
    for query in queries[1:3]:
        docs.search(query, k)
    latencies = []
    for query in queries[3:]:
        started = time.perf_counter()
        docs.search(query, k)
        latencies.append(time.perf_counter() - started)
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024)
    index_bytes = sum(path.stat().st_size for path in (args.output / "publications").glob("*/*.faiss"))
    disk_bytes = sum(path.stat().st_size for path in args.output.rglob("*") if path.is_file())
    print(json.dumps({
        "platform": platform.platform(), "python": platform.python_version(), "faiss": faiss.__version__,
        "numpy": np.__version__, "vectors": args.size, "dimension": DIMENSION, "dtype": "float32", "top_k": k,
        "faiss_threads": threads, "queries": searches, "build_s": round(built - start, 4),
        "publish_and_verify_s": round(published - built, 4), "p50_ms": round(float(np.median(latencies)) * 1000, 4),
        "p95_ms": round(float(np.percentile(latencies, 95)) * 1000, 4), "queries_per_second": round(searches / sum(latencies), 2),
        "peak_process_rss_bytes": rss, "index_bytes": index_bytes, "published_bytes": disk_bytes, "numpy_top_k": "matched",
    }, sort_keys=True))


if __name__ == "__main__":
    main()
