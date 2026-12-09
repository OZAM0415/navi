"""Build and query pinned Topic FAISS publications using only the CPU search runtime."""
import argparse
import json
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from time import perf_counter
from pathlib import Path

import numpy as np

from analysis.events import EmbeddingSpace, digest
from analysis.source_rights import RightsSnapshot
from analysis.topic_search_store import Guard, INVALID, Selection, publish, select
from analysis.vector_search import unit_float32
from jobs.batch.build_topic_faiss import load_indexes
from jobs.batch.topic_gold_inputs import collection_paths
from jobs.batch.topic_search_inputs import (
    DOCUMENT_FIELDS, LINK_FIELDS, REVISION_KEY, Scope, add_scope_arguments, catalog_members, eligible_projection, instant,
    population_signatures, projected_rows, read_snapshot, require_parquet_verification, scope_from_arguments,
    search_allowed,
)


@dataclass(frozen=True)
class SearchReader:
    selection: Selection
    guard: Guard

    def info(self) -> dict:
        return self.selection.info()

    def search(self, space: EmbeddingSpace, target: str, vector, k: int, **filters) -> dict:
        return self.selection.query(self.guard, space, target, vector, k, **filters)


def candidate_guard(
    scope: Scope, parent: dict, *, require_head: bool, inputs: tuple[list[dict], dict] | None = None,
) -> Guard:
    members, catalog = inputs if inputs is not None else scope.pinned(parent)[1:]
    prior = RightsSnapshot.parse(parent["input_capture"]["rights"])
    at = instant(parent["input_as_of"])
    pinned = {tuple(row[key] for key in REVISION_KEY): row for row in members}
    contributors = catalog_members(members, catalog)
    active_topics = {row["topic_id"]: row["centroid"] for row in catalog["topics"] if row["status"] == "active"}

    @contextmanager
    def guard(identity, capture, indexes, *, require_complete=False):
        if digest(scope.bindings(parent, capture)) != digest(identity["bindings"]):
            raise ValueError("Search capture or exact G01 references do not match")
        doc_refs = [ref for group in indexes.documents for ref in group]
        for ref in doc_refs:
            if vars(ref) != {key: pinned[ref.revision_key][key] for key in DOCUMENT_FIELDS}:
                raise ValueError("Search document reference differs from the pinned revision")
        expected_links = {
            (ref.topic_id, *(row[key] for key in REVISION_KEY))
            for group in indexes.topics for ref in group
            for row in contributors[ref.topic_id].values()
        }
        if set(indexes.links) != expected_links:
            raise ValueError("Topic search does not preserve all indexed Centroid contributors")
        for position, group in enumerate(indexes.topics):
            saved = indexes.topic_index.reconstruct(position)
            for ref in group:
                if not np.array_equal(saved, unit_float32(active_topics[ref.topic_id])):
                    raise ValueError("Topic search Centroid differs from the pinned Catalog")

        # The complete bridge also proves that every indexed Topic contributor is in doc_refs.
        rows = [pinned[ref.revision_key] for ref in doc_refs]
        if any(not search_allowed(prior, row, at) for row in rows):
            raise PermissionError("Pinned input lacks search rights")
        with scope.guard(parent, require_head=require_head) as current:
            now = datetime.now(UTC)
            if any(not search_allowed(current, row, now) for row in rows):
                raise PermissionError("Current Topic search rights were denied or expired")
            if require_complete:
                selected, topics, links = projected_rows_to_sets(
                    eligible_projection(members, catalog, prior, current, at, now))
                if (selected != {ref.revision_key for ref in doc_refs}
                        or topics != {ref.topic_id for group in indexes.topics for ref in group}
                        or links != set(indexes.links)):
                    raise ValueError("Topic search publication differs from the complete pinned population")
            yield

    return guard


def projected_rows_to_sets(projection) -> tuple[set, set, set]:
    members, topics, links = projection
    return ({tuple(row[key] for key in REVISION_KEY) for row in members},
            {row["topic_id"] for row in topics},
            {tuple(row[key] for key in LINK_FIELDS) for row in links})


def isolated_root(root: Path, scope: Scope, snapshot: Path, dataset: str | None) -> Path:
    for protected in (scope.parent_dir, scope.inputs.silver, scope.inputs.source.root,
                      scope.inputs.catalog.root, *collection_paths(scope.inputs.collections, dataset),
                      scope.inputs.source.rights.path, snapshot):
        if root.resolve().is_relative_to(protected.resolve()) or protected.resolve().is_relative_to(root.resolve()):
            raise ValueError("Use an independent Topic search output root")
    return root


def build(scope: Scope, snapshot: Path, root: Path) -> dict:
    parent = scope.parent()
    started = perf_counter()
    source = read_snapshot(snapshot)
    snapshot_seconds = perf_counter() - started
    if digest(source["bindings"]) != digest(scope.bindings(parent, source["capture"])):
        raise ValueError("Spark search snapshot binds different G01 inputs")
    output = scope.output_profile(isolated_root(root, scope, snapshot, source["bindings"].get("dataset")), parent)
    started = perf_counter()
    _, members, catalog = scope.pinned(parent)
    prior = RightsSnapshot.parse(parent["input_capture"]["rights"])
    with scope.guard(parent, require_head=scope.active) as current:
        expected = population_signatures(projected_rows(*eligible_projection(
            members, catalog, prior, current, instant(parent["input_as_of"]), datetime.now(UTC))))
    require_parquet_verification(snapshot, source, expected)
    expected_seconds = perf_counter() - started
    started = perf_counter()
    indexes = load_indexes(snapshot, source, expected)
    index_seconds = perf_counter() - started
    started = perf_counter()
    guard = partial(candidate_guard(scope, parent, require_head=scope.active, inputs=(members, catalog)),
                    require_complete=True)
    result = publish(output, source["bindings"], source["capture"], indexes, digest(source), guard)
    return {**result, "snapshot_checksum_seconds": round(snapshot_seconds, 6),
            "population_verification_seconds": round(expected_seconds, 6),
            "exchange_and_index_seconds": round(index_seconds, 6),
            "publication_seconds": round(perf_counter() - started, 6)}


def open_search(
    scope: Scope, root: Path, *, archived: bool = False, generation: str | None = None,
    publication: str | None = None,
) -> SearchReader | None:
    require_head = scope.active and not archived and generation is None and publication is None
    try:
        parent = scope.parent()
        guard = candidate_guard(scope, parent, require_head=require_head)
        result = select(scope.output_profile(root, parent), scope.parent_generation, guard, active=require_head,
                        generation=generation, publication=publication)
        return None if result is None else SearchReader(result, guard)
    except INVALID:
        return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    builder = commands.add_parser("build")
    reader = commands.add_parser("query")
    for command in (builder, reader):
        add_scope_arguments(command)
        command.add_argument("--search-root", required=True, type=Path)
    builder.add_argument("--snapshot", required=True, type=Path)
    lookup = reader.add_mutually_exclusive_group()
    lookup.add_argument("--generation")
    lookup.add_argument("--publication")
    lookup.add_argument("--archived", action="store_true")
    reader.add_argument("--target", required=True, choices=("topics", "documents"))
    reader.add_argument("--query-vector", required=True, type=Path, help="Local JSON envelope with space and vector")
    reader.add_argument("--top-k", type=int, default=10)
    reader.add_argument("--source", action="append")
    reader.add_argument("--topic-id")
    args = parser.parse_args()
    scope = scope_from_arguments(args)
    if args.command == "build":
        print(json.dumps(build(scope, args.snapshot, args.search_root), sort_keys=True))
        return
    found = open_search(scope, args.search_root, archived=args.archived,
                        generation=args.generation, publication=args.publication)
    if found is None:
        parser.exit(1, json.dumps({"status": "unavailable", "target": args.target}) + "\n")
    query = json.loads(args.query_vector.read_bytes())
    result = found.search(EmbeddingSpace(**query["space"]), args.target, query["vector"], args.top_k,
                          sources=frozenset(args.source) if args.source is not None else None, topic_id=args.topic_id)
    print(json.dumps(result, sort_keys=True))
    if result["status"] != "ready":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
