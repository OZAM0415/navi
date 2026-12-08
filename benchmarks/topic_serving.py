"""Measure parsed JSONL and request costs without external services."""
import argparse
import json
import resource
import sys
from contextlib import nullcontext
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from analysis.topic_serving_store import (
    CORE_KEYS, INDUSTRY_KEYS, binding, candidates, publish, read_manifest, stage_table, verify_table,
)
from api.topic_serving import LoadedGeneration, TopicServingRepository
from tests.topic_serving_scenario import SPACE, scenarios


def timed(operation):
    at = perf_counter()
    result = operation()
    return result, (perf_counter() - at) * 1000


def metrics(operation, repetitions):
    operation()
    samples = sorted(timed(operation)[1] for _ in range(repetitions))
    return {"p50": round(median(samples), 3), "p95": round(samples[int(0.95 * (len(samples) - 1))], 3)}


def max_rss_mib():
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return rss / (1024 * 1024 if sys.platform == "darwin" else 1024)


def actual(root, repetitions):
    row, authority = next(scenarios(root))
    repo = TopicServingRepository(root / "serving-out", authority)
    view, startup = timed(repo.open_active)
    folder, manifest = read_manifest(repo.root, view.generation)
    parent = authority.parent(row["generation"])[0]
    reference = manifest["identity"]["features"]["search"]["reference"]
    _, search_load = timed(lambda: view._loaded.indexes(authority.search(row["generation"], parent, reference["publication"])))
    vector = [1.0] + [0.0] * 1023
    indexes = view._loaded.search_index
    index_only = metrics(lambda: indexes.search(SPACE, "documents", vector, 10), repetitions)

    def rights():
        with authority.guard(row["generation"], parent, active=True):
            pass

    overview = view.overview()
    return {
        "repetitions": repetitions, "cold_selection_ms": startup, "cold_faiss_and_proof_ms": search_load,
        "faiss_only_ms": index_only, "exact_pinned_inputs_ms": metrics(lambda: authority.pinned(parent), repetitions),
        "current_rights_ms": metrics(rights, repetitions), "warm_overview_ms": metrics(view.overview, repetitions),
        "warm_internal_search_ms": metrics(lambda: view.search(SPACE, "documents", vector, 10), repetitions),
        "serialize_overview_ms": metrics(lambda: json.dumps(overview, ensure_ascii=False), repetitions),
        "archives": len(list((repo.root / "generations").iterdir())),
        "archive_select_ms": metrics(lambda: repo.open_archive(row["generation"]), repetitions),
        "artifact_files": sum(1 for path in folder.iterdir() if path.is_file()),
        "artifact_bytes": sum(path.stat().st_size for path in folder.iterdir() if path.is_file()),
        "max_rss_mib": max_rss_mib(),
    }


def scaled(root, count, strategy):
    _, authority = next(scenarios(root))
    repo = TopicServingRepository(root / "serving-out", authority)
    view = repo.open_active()
    get_rows = view._loaded.rows
    names = tuple((*CORE_KEYS, *INDUSTRY_KEYS))
    with TemporaryDirectory(prefix="nabi-serving-read-benchmark-") as temporary:
        folder = Path(temporary)

        def copies(name):
            if name == "topic_latest_windows":
                fields = ("topic_id", "topic_window_id")
            else:
                fields = tuple(key for key in ("topic_id", "topic_window_id") if key in (
                    get_rows(name)[0] if get_rows(name) else {}
                ))
            multiplier = count if fields else 1
            for index in range(multiplier):
                for row in get_rows(name):
                    yield {**row, **{key: f"{index}:{row[key]}" for key in fields}}

        table_specs = {name: verify_table(folder, name, stage_table(folder, name, copies(name))) for name in names}
        manifest = {"identity": {"tables": table_specs}}
        initial = names if strategy == "eager" else ("topics", "topic_latest_windows")
        samples = []
        loaded = None
        before = max_rss_mib()
        for _ in range(4):
            loaded = LoadedGeneration(folder, manifest)
            _, milliseconds = timed(lambda: [loaded.rows(name) for name in initial])
            samples.append(milliseconds)
        _, detail = timed(lambda: loaded.rows("topic_industry_paths"))
        # A new request may hold the next parsed view while an older request still uses this one.
        following = LoadedGeneration(folder, manifest)
        _, overlap = timed(lambda: [following.rows(name) for name in initial])
        return {"strategy": strategy, "topics": count, "paths": table_specs["topic_industry_paths"]["count"],
                "artifact_bytes": sum(path.stat().st_size for path in folder.iterdir()), "repetitions": len(samples),
                "load_p50_ms": median(samples), "first_path_access_ms": detail, "overlap_load_ms": overlap,
                "before_load_max_rss_mib": before, "overlap_max_rss_mib": max_rss_mib()}



def archive_scale(count, repetitions):
    with TemporaryDirectory(prefix="nabi-serving-archive-benchmark-") as temporary:
        folder = Path(temporary)
        parent = {"topic_gold_generation": "1" * 64, "g01_settings_id": "2" * 64,
                  "analysis_mode": "backfill", "dataset": "mock", "namespace": "backfill",
                  "analysis_as_of": "2026-01-01T00:00:00Z", "input_as_of": "2026-01-01T00:00:00Z"}
        features = {name: binding("not_ready") for name in ("industry", "search")}
        for index in range(count):
            example = [{"topic_id": f"synthetic-{index}"}]

            def write(stage):
                return {name: stage_table(stage, name, example if name == "topics" else ()) for name in CORE_KEYS}

            publish(folder, parent, features, write, lambda _: nullcontext())
        return {"archives": count, "repetitions": repetitions,
                "manifest_enumeration_ms": metrics(lambda: candidates(folder, parent["topic_gold_generation"]), repetitions)}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--repetitions", type=int, default=20)
    parser.add_argument("--topics", type=int)
    parser.add_argument("--archives", type=int)
    parser.add_argument("--strategy", choices=("eager", "lazy"), default="lazy")
    args = parser.parse_args()
    if args.archives is not None:
        result = archive_scale(args.archives, args.repetitions)
    elif args.topics is not None:
        result = scaled(args.root, args.topics, args.strategy)
    else:
        result = actual(args.root, args.repetitions)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
