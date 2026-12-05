"""Verify persisted search artifacts from the Spark search fixture."""

import argparse
import json
from pathlib import Path

import numpy as np

from analysis.events import EmbeddingSpace
from analysis.search_contract import References
from analysis.search_store import load_current


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("index_root", type=Path)
    args = parser.parse_args()
    source = json.loads((args.snapshot / "snapshot.json").read_bytes())
    space = EmbeddingSpace(**source["space"])
    refs = References(**source["references"])
    index = load_current(args.index_root, references=refs, space=space)
    query = np.zeros(space.dimension, dtype=np.float32)
    query[0] = 1
    docs = index.documents.search(query, 10)
    scores = [hit.score for hit in docs]
    assert [(hit.evidence.doc_id, hit.evidence.revision_id) for hit in docs] == [("a", "v1"), ("b", "v2")]
    assert np.allclose(scores, [1, 0.8], atol=1e-6)
    filtered, = index.documents.search(query, 1, sources=frozenset({"mock-b"}))
    event, = index.events.search(query, 10)
    assert event.evidence.key == docs[0].evidence.event_id and event.evidence.source_record_id == "fixture-a"
    assert filtered.evidence.doc_id == "b"
    print(json.dumps({
        "generation": index.generation, "scores": scores, "documents": [hit.evidence.doc_id for hit in docs],
        "filtered_best": filtered.evidence.doc_id, "event_id": event.evidence.key, "gold_generation": refs.gold_generation,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
