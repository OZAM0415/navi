"""Measure the standalone CPU F01 path with deterministic synthetic vectors."""
import argparse
import json
import platform
import resource
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter

import faiss
import numpy as np

from analysis.events import EmbeddingSpace, canonical, digest
from analysis.search_contract import checksum
from analysis.source_rights import RightsSnapshot
from analysis.topic_search import DocumentRef, TopicRef, build_indexes
from analysis.topic_search_store import PAYLOADS, archived, publish, select
from jobs.batch.topic_search_inputs import search_allowed

SPACE = EmbeddingSpace("mock", "nabi/mock-embedding", "mock-v1", "title-v1", "mock", 1024)
PARENT = digest("benchmark-parent")


def statistics(samples):
    return {f"p{p}_ms": round(float(np.percentile(samples, p)) * 1000, 4) for p in (50, 95, 99)}


def measure_archives(root):
    topic = [(TopicRef("t"), np.eye(1, 1024, dtype=np.float32)[0])]
    indexes = build_indexes(SPACE, topic, [], [])
    capture = {"available_at": "2026-12-07T00:00:00+00:00"}
    at = "2026-12-08T00:00:00+00:00"
    binding = {"embedding_space": vars(SPACE), "topic_gold_generation": PARENT,
               "search_capture_sha256": digest(capture), "analysis_as_of": at, "input_as_of": at,
               "search_available_at": capture["available_at"]}

    @contextmanager
    def guard(identity, recorded, search_indexes):
        yield

    saved = publish(root, binding, capture, indexes, digest("archive-bench"), guard)
    publications = root / "publications"
    accepted = publications / saved["publication"]
    manifest = json.loads((accepted / "manifest.json").read_bytes())
    stats = {}
    number = 1
    for count in (1, 32, 128):
        while number < count:
            name = f'{saved["generation"]}-{number:08x}'
            folder = publications / name
            folder.mkdir()
            # Archive ranking reads manifests and file names before payload verification.
            for file in PAYLOADS:
                (folder / file).touch()
            (folder / "manifest.json").write_bytes(canonical({**manifest, "publication": name}))
            number += 1
        samples = []
        for i in range(23):
            start = perf_counter()
            assert len(archived(root, PARENT)) == count
            if i >= 3:
                samples.append(perf_counter() - start)
        stats[str(count)] = statistics(samples)
    return stats


def run(n, root, repeats):
    faiss.omp_set_num_threads(1)
    rng = np.random.default_rng(20261208)
    vectors = rng.standard_normal((n, SPACE.dimension), dtype=np.float32)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    vectors[::10] = vectors[0]
    ntopics = min(max(n // 16, 2), 256)
    docs = [DocumentRef("mock", "few" if i % 20 == 0 else "many", f"d{i:08}", "r1",
                        digest(i), digest(["synthetic-vector", i])) for i in range(n)]
    topics = [TopicRef(f"t{i:04}") for i in range(ntopics)]
    links = [(topics[i % ntopics].topic_id, *doc.revision_key) for i, doc in enumerate(docs)]
    links.extend((topics[(i + 1) % ntopics].topic_id, *doc.revision_key)
                 for i, doc in enumerate(docs) if i % 5 == 0)
    capture = {"available_at": "2026-12-07T00:00:00+00:00"}
    ending = "2026-12-08T00:00:00+00:00"
    bindings = {"embedding_space": vars(SPACE), "topic_gold_generation": PARENT,
                "search_capture_sha256": digest(capture), "analysis_as_of": ending, "input_as_of": ending,
                "search_available_at": capture["available_at"]}

    @contextmanager
    def guard(identity, captured, indexes):
        # This isolated publication measurement excludes upstream Gold and live rights I/O.
        yield

    start = perf_counter()
    data = build_indexes(SPACE, zip(topics, vectors[1:1 + ntopics], strict=True), zip(docs, vectors, strict=True), links)
    build_time = perf_counter() - start
    start = perf_counter()
    saved = publish(root, bindings, capture, data, digest("synthetic-bench"), guard)
    publication_time = perf_counter() - start
    folder = root / "publications" / saved["publication"]
    start = perf_counter()
    for path in folder.iterdir():
        checksum(path)
    checksum_time = perf_counter() - start
    start = perf_counter()
    loaded = select(root, PARENT, guard, active=True)
    load_time = perf_counter() - start
    start = perf_counter()
    archived(root, PARENT)
    scan_time = perf_counter() - start
    start = perf_counter()
    for name in ("topics", "documents"):
        faiss.read_index(str(folder / f"{name}.faiss"))
    faiss_load_time = perf_counter() - start

    rights = RightsSnapshot.parse({"schema_version": 1, "policies": [{
        "dataset": "mock", "source": source, "policy_id": source, "evidence_ref": "benchmark/synthetic",
        "effective_from": ending, "expires_at": None, "permissions": {"index_search": ["vector"]},
    } for source in ("few", "many")]})
    now = datetime(2026, 12, 8, 12, tzinfo=UTC)
    rights_samples = []
    rows = [vars(doc) for doc in docs]
    for _ in range(3):
        start = perf_counter()
        assert all(search_allowed(rights, row, now) for row in rows)
        rights_samples.append(perf_counter() - start)

    queries = rng.standard_normal((repeats + 3, SPACE.dimension), dtype=np.float32)
    queries /= np.linalg.norm(queries, axis=1, keepdims=True)
    modes = {"documents": ("documents", {}), "source_5pct": ("documents", {"sources": frozenset({"few"})}),
             "source_95pct": ("documents", {"sources": frozenset({"many"})}),
             "topic_filter": ("documents", {"topic_id": topics[0].topic_id}),
             "dense_tie": ("documents", {}), "topics": ("topics", {})}
    measured = {}
    for label, (target, filters) in modes.items():
        index = loaded.indexes.document_index if target == "documents" else loaded.indexes.topic_index
        raw_search, raw_range = index.search, index.range_search
        native = []

        def timed(operation):
            def call(*args, **kwargs):
                start = perf_counter()
                try:
                    return operation(*args, **kwargs)
                finally:
                    native.append(perf_counter() - start)
            return call

        index.search, index.range_search = timed(raw_search), timed(raw_range)
        whole, kernel, around = [], [], []
        for sample, query in enumerate(queries):
            native.clear()
            start = perf_counter()
            loaded.query(guard, SPACE, target, vectors[0] if label == "dense_tie" else query, 10, **filters)
            elapsed = perf_counter() - start
            if sample >= 3:
                whole.append(elapsed)
                kernel.append(sum(native))
                around.append(elapsed - sum(native))
        index.search, index.range_search = raw_search, raw_range
        measured[label] = {"full": statistics(whole), "native": statistics(kernel),
                           "python_and_result": statistics(around)}

    ru = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    rss_mib = ru / (1024**2 if platform.system() == "Darwin" else 1024)
    counts = data.counts()
    return {"counts": counts, "threads": 1, "warmup": 3, "repeat": repeats, "k": 10,
            "host": platform.system(), "arch": platform.machine(), "faiss": faiss.__version__,
            "vector_buffer_bytes": (counts["topic_vectors"] + counts["document_vectors"]) * 4096,
            "files_bytes": {path.name: path.stat().st_size for path in folder.iterdir()},
            "peak_rss_mib": round(rss_mib, 2), "build_s": round(build_time, 6),
            "publish_s": round(publication_time, 6), "checksum_s": round(checksum_time, 6),
            "verified_load_s": round(load_time, 6), "faiss_load_s": round(faiss_load_time, 6),
            "one_archive_manifest_scan_s": round(scan_time, 6), "one_policy_eligibility": statistics(rights_samples),
            "search_by_mode": measured}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("documents", type=int, help="Use zero for manifest scanning only")
    parser.add_argument("output", type=Path)
    parser.add_argument("--repeat", type=int, default=40)
    args = parser.parse_args()
    if args.documents == 0:
        print(json.dumps(measure_archives(args.output), sort_keys=True))
        parser.exit()
    if args.documents < 4 or args.repeat < 1:
        parser.error("Use at least four documents and one repetition")
    print(json.dumps(run(args.documents, args.output, args.repeat), sort_keys=True))
