"""Capture a verified in-memory generation for each read request."""

import logging
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Callable, Iterable

from analysis.events import digest
from analysis.search_store import Snapshot as SearchSnapshot, read_publication
from api import schemas as s
from api.serving import Identity, candidates, open_generation, rows

LOG = logging.getLogger(__name__)


def unique[T, K](records: Iterable[T], key: Callable[[T], K]) -> dict[K, T]:
    indexed: dict[K, T] = {}
    for value in records:
        identifier = key(value)
        if identifier in indexed:
            raise ValueError("Duplicate Serving record")
        indexed[identifier] = value
    return indexed


def grouped[T](records: Iterable[T], key: Callable[[T], str | None]) -> dict[str, tuple[T, ...]]:
    buckets: dict[str, list[T]] = defaultdict(list)
    for record in records:
        group = key(record)
        if group is not None:
            buckets[group].append(record)
    return {name: tuple(group) for name, group in buckets.items()}


@dataclass(frozen=True)
class View:
    generation: s.Generation
    identity: Identity
    events: dict[str, s.EventOverview]
    windows: dict[str, tuple[s.Window, ...]]
    window_sources: dict[str, tuple[s.WindowSource, ...]]
    documents: dict[str, s.Document]
    event_documents: dict[str, tuple[s.Document, ...]]
    sources: tuple[s.Source, ...]
    mappings: dict[str, tuple[s.IndustryMapping, ...]]
    nodes: dict[str, tuple[s.IndustryNode, ...]]
    edges: dict[str, tuple[s.IndustryEdge, ...]]
    paths: dict[str, tuple[s.IndustryPath, ...]]
    search: SearchSnapshot | None


def load_view(root: Path, search_root: Path | None, generation: str) -> View:
    path, identity = open_generation(root, generation)
    model = lambda table, schema: (schema.model_validate(row) for row in rows(path, table))
    event_records = unique(model("events", s.Event), lambda row: row.event_id)
    if any(row.last_observed_at < row.first_observed_at for row in event_records.values()):
        raise ValueError("Invalid event observation range")
    gold = identity.refs.gold_generation
    catalog = identity.refs.catalog_generation

    def checked(table: str, schema, generation_field: str, expected: str):
        for row in rows(path, table):
            if (row.get(generation_field) != expected or row.get("catalog_generation") != catalog
                    or generation_field == "analysis_generation" and row.get("gold_generation") != gold
                    or row.get("event_id") not in event_records):
                raise ValueError("Wrong generation or event in Serving rows")
            yield schema.model_validate(row)

    windows_by_id = unique(checked("event_windows", s.Window, "generation_id", gold), lambda row: row.event_window_id)
    windows = grouped(sorted(windows_by_id.values(), key=lambda row: row.window_start), lambda row: row.event_id)
    window_sources = unique(checked("event_window_sources", s.WindowSource, "generation_id", gold),
                            lambda row: (row.event_window_id, row.source))
    if any(key[0] not in windows_by_id or windows_by_id[key[0]].event_id != row.event_id
           for key, row in window_sources.items()):
        raise ValueError("A source refers to the wrong window")
    documents = unique(model("documents", s.Document), lambda row: row.doc_id)
    if any(row.event_id is not None and row.event_id not in event_records for row in documents.values()):
        raise ValueError("A document refers to the wrong event")
    sources = tuple(rows(path, "sources"))
    if digest(list(sources)) != identity.sources_sha256:
        raise ValueError("Source evidence differs from the Serving manifest")
    source_records = unique(map(s.Source.model_validate, sources), lambda row: (row.dataset, row.source))

    events = {}
    for event_id, row in event_records.items():
        latest = windows[event_id][-1] if event_id in windows else None
        events[event_id] = s.EventOverview(**row.model_dump(), latest_window=latest, weights=identity.weights,
                                          analysis_status=latest.analysis_status if latest else "no_window")

    mappings, nodes, edges, paths = {}, {}, {}, {}
    if identity.industry_generation:
        expected = identity.industry_generation
        mappings = grouped(checked("event_industries", s.IndustryMapping, "analysis_generation", expected), lambda row: row.event_id)
        nodes = grouped(unique(checked("industry_nodes", s.IndustryNode, "analysis_generation", expected),
                               lambda row: (row.event_id, row.industry_code)).values(), lambda row: row.event_id)
        edges = grouped(unique(checked("industry_edges", s.IndustryEdge, "analysis_generation", expected),
                               lambda row: (row.event_id, row.cell)).values(), lambda row: row.event_id)
        paths = grouped(unique(checked("industry_paths", s.IndustryPath, "analysis_generation", expected),
                               lambda row: (row.event_id, row.route_id)).values(), lambda row: row.event_id)
        for event_id in event_records:
            known_nodes = {row.industry_code for row in nodes.get(event_id, ())}
            known_edges = {row.cell: row for row in edges.get(event_id, ())}
            if any({edge.supplier_code, edge.using_code} - known_nodes for edge in known_edges.values()):
                raise ValueError("An industry edge is missing its node")
            for route in paths.get(event_id, ()):
                if (len(route.path_codes) != route.hop_count + 1 or len(route.links) != route.hop_count
                        or any((link.supplier_code, link.using_code) != ends or link.cell not in known_edges
                               or link.amount_million_krw != known_edges[link.cell].amount_million_krw
                               or ends != (known_edges[link.cell].supplier_code, known_edges[link.cell].using_code)
                               for link, ends in zip(route.links, zip(route.path_codes, route.path_codes[1:]), strict=True))):
                    raise ValueError("Industry paths do not agree with the committed edges")

    search = None
    if identity.search:
        if search_root is None:
            raise ValueError("Serving generation requires a configured search root")
        search = read_publication(search_root, identity.search.publication)
        if (search.generation != identity.search.generation or search.references != identity.refs
                or search.space != identity.space):
            raise ValueError("Search and Serving references differ")
        for index in (search.documents, search.events):
            for group in index.evidence:
                for evidence in group:
                    doc = documents.get(evidence.doc_id)
                    if (not doc or doc.revision_id != evidence.revision_id or doc.embedding_rights != "eligible"
                            or evidence.event_id is not None and doc.event_id != evidence.event_id
                            or (doc.source, doc.source_record_id, doc.collection_id, doc.bronze_sha256)
                            != (evidence.source, evidence.source_record_id, evidence.collection_id, evidence.bronze_sha256)):
                        raise ValueError("Search evidence is not eligible in the Serving document snapshot")
    header = s.Generation(**identity.refs.__dict__, dataset=identity.space.dataset, serving_generation=generation,
                          industry_generation=identity.industry_generation,
                          search_generation=identity.search.generation if identity.search else None,
                          analysis_as_of=identity.analysis_as_of, scoring_version=identity.scoring_version, time_basis=identity.time_basis)
    return View(header, identity, events, windows, grouped(window_sources.values(), lambda row: row.event_window_id),
                documents, grouped(documents.values(), lambda row: row.event_id), tuple(source_records.values()),
                mappings, nodes, edges, paths, search)


@dataclass(frozen=True)
class ReadState:
    view: View | None = None
    previous: bool = False
    loading_failed: bool = False


class Repository:
    def __init__(self, root: Path, search_root: Path | None) -> None:
        self.root, self.search_root = root, search_root
        self.state = ReadState()
        self._refresh_lock = Lock()
        self._applied: tuple[str, ...] | None = None

    def refresh(self) -> None:
        with self._refresh_lock:
            view = self.state.view
            active = view.generation.serving_generation if view else None
            try:
                pointer = candidates(self.root)
            except (OSError, ValueError, KeyError, TypeError):
                pointer = None
            if pointer is not None and pointer == self._applied:
                return
            if pointer:
                for position, name in enumerate(pointer):
                    try:
                        loaded = view if active == name else load_view(self.root, self.search_root, name)
                    except (OSError, ValueError, TypeError, RuntimeError, KeyError):
                        continue
                    self.state = ReadState(loaded, bool(position), bool(position))
                    self._applied = pointer if position == 0 else None
                    if not position and active != name:
                        LOG.info("serving_generation_activated id=%s", name)
                    return
            self.state = ReadState(view, previous=view is not None, loading_failed=pointer is None or bool(pointer) or bool(view))
            self._applied = None
