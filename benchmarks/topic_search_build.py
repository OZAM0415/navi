"""Measure a first CPU publish from an existing prepared synthetic G01/F01 scenario."""
import argparse
import json
import platform
import resource
from pathlib import Path
from time import perf_counter

from analysis.events import EmbeddingSpace
from analysis.source_rights import RightsStore
from analysis.topic_catalog import TopicCatalog
from analysis.topics import load_policy
from jobs.batch.topic_gold_inputs import Inputs
from jobs.batch.topic_input import TopicInputs
from jobs.batch.topic_search import build
from jobs.batch.topic_search_inputs import Scope


def measure(root: Path, output: Path, policy_path: Path) -> dict:
    space = EmbeddingSpace("mock", "nabi/mock-embedding", "mock-v1", "title-v1", "mock", 1024)
    policy = load_policy(policy_path)
    rights = RightsStore(root / "rights.json")
    inputs = Inputs(root / "silver/v1/mock", root / "collection", TopicInputs(root / "topic-input", rights, space),
                    TopicCatalog(root / "catalog", space, policy))
    active = next(row for row in json.loads((root / "search-scenario.json").read_bytes()) if row["active"])
    scope = Scope(inputs, Path(active["gold_dir"]), active["generation"], "pit", True)
    if output.exists():
        raise ValueError("Measure with a new publication root")
    start = perf_counter()
    result = build(scope, Path(active["snapshot"]), output)
    elapsed = perf_counter() - start
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    divisor = 1024 ** (2 if platform.system() == "Darwin" else 1)
    return {"build_and_publish_seconds": round(elapsed, 6), "peak_rss_mib": round(peak / divisor, 3), **result}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--policy", type=Path, default=Path("analysis/topic_policy.synthetic.json"))
    args = parser.parse_args()
    print(json.dumps(measure(args.scenario, args.output, args.policy), sort_keys=True))
