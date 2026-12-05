"""Build or rebuild local FAISS files from the Spark search snapshot."""

import argparse
import json
from collections.abc import Iterator
from pathlib import Path

from analysis.events import EmbeddingSpace
from analysis.search_contract import References, checksum
from analysis.search_store import publish
from analysis.vector_search import KINDS, Evidence, Record, build_index


def read_rows(root: Path, kind: str, space: EmbeddingSpace, parts: dict[str, str]) -> Iterator[Record]:
    folder = root / "exchange" / kind
    paths = sorted(folder.glob("part-*.json"))
    if (not (folder / "_SUCCESS").is_file() or not (root / "parquet" / kind / "_SUCCESS").is_file()
            or {path.name: checksum(path) for path in paths} != parts):
        raise ValueError("Incomplete or changed Spark search snapshot")
    for path in paths:
        with path.open("rb") as file:
            for line in file:
                row = json.loads(line)
                vector = row.pop("vector", None)
                yield Record(space, Evidence(**row), vector, "eligible")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("snapshot", "index-root"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()
    snapshot, output = args.snapshot.resolve(), args.index_root.resolve()
    if snapshot.is_relative_to(output) or output.is_relative_to(snapshot):
        parser.error("Search output and input must be separate")
    manifest = json.loads((snapshot / "snapshot.json").read_bytes())
    if manifest["schema_version"] != 1:
        parser.error("Expected search snapshot v1")
    space = EmbeddingSpace(**manifest["space"])
    references = References(**manifest["references"])
    tables = [build_index(space, kind, read_rows(snapshot, kind, space, manifest["parts"][kind])) for kind in KINDS]
    result = publish(output, space, references, *tables)
    print(json.dumps({"event": "faiss_complete", **result,
                      "vectors": {kind: table.index.ntotal for kind, table in zip(KINDS, tables, strict=True)}},
                     sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
