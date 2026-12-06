"""Prove a failed second FAISS publication preserves the first index."""
import argparse
import json
import time
from pathlib import Path
from unittest.mock import patch

from analysis import search_store
from analysis.events import EmbeddingSpace
from analysis.search_contract import References
from analysis.vector_search import build_index
from jobs.batch.build_faiss import read_rows


def verify(snapshot: Path, root: Path) -> None:
    manifest = json.loads((snapshot / "snapshot.json").read_bytes())
    space = EmbeddingSpace(**manifest["space"])
    references = References(**manifest["references"])
    tables = [build_index(space, kind, read_rows(snapshot, kind, space, manifest["parts"][kind]))
              for kind in search_store.KINDS]
    pointer = root / "current.json"
    published = pointer.read_bytes()
    old = search_store.read_publication(root, json.loads(published)["current"])
    write_table = search_store.write_table

    def fail(path, kind, table):
        write_table(path, kind, table)
        raise OSError("controlled partial FAISS write")

    start = time.monotonic()
    with patch.object(search_store, "write_table", fail):
        try:
            search_store.publish(root, space, references, *tables)
        except OSError as error:
            assert str(error) == "controlled partial FAISS write"
        else:
            raise AssertionError("Expected partial FAISS write to fail")
    assert pointer.read_bytes() == published
    assert search_store.load_current(root, references=old.references, space=space).generation == old.generation
    print(json.dumps({"fault": "faiss_partial", "preserved": old.generation, "seconds": time.monotonic() - start}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    verify(args.snapshot, args.root)
