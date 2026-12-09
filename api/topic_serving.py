"""Request-pinned Topic Serving views with a Spark-free read boundary."""
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock
from typing import Protocol
from weakref import WeakValueDictionary

from analysis.events import EmbeddingSpace, digest
from analysis.source_rights import RightsSnapshot
from analysis.topic_serving_inputs import (
    Authority, PhysicalVectorMismatch, SearchSource, display_allowed, document_key, feature_state,
    validate_search_rights, verify_physical_vectors,
)
from analysis.topic_serving_store import (
    CORE_KEYS, INDUSTRY_KEYS, INVALID, PublicationRef, as_of, binding, candidates, check_files, hash_id,
    pointer, read_manifest, read_table,
)

READ_INVALID = (*INVALID, RuntimeError)  # FAISS reports unreadable or invalid indexes with RuntimeError.
DISPLAY_FIELDS = ("title", "canonical_url")
EVIDENCE_FIELDS = ("source", "doc_id", "revision_id")
PRIVATE_EVIDENCE = ("embedding_key", "vector_sha256", "analysis_decision_id")
SearchCacheKey = tuple[Path, str, str, str]
REASONS = {"ready": None, "not_ready": "not_published", "corrupt": "artifact_verification_failed",
           "stale_parent": "parent_generation_mismatch", "unavailable": "eligibility_unverified"}


class InvalidTopicSearchVector(ValueError):
    """The query vector fails F01 validation before index access."""


@dataclass
class LoadedGeneration:
    folder: Path
    manifest: dict
    lock: RLock = field(default_factory=RLock)
    tables: dict = field(default_factory=dict)
    search_index: object | None = None
    _search_source: SearchCacheKey | None = None
    _rejected_search: tuple[SearchCacheKey, str] | None = None
    document_index: dict | None = None

    def rows(self, table):
        with self.lock:
            if table not in self.tables:
                self.tables[table] = read_table(self.folder, self.manifest, table)
            return self.tables[table]

    def documents(self):
        with self.lock:
            if self.document_index is None:
                self.document_index = {(row["dataset"], row["source"], row["doc_id"]): row
                                       for row in self.rows("documents")}
            return self.document_index

    def indexes(self, source: SearchSource):
        from analysis.topic_search_store import read_payloads

        key = (source.folder, source.reference["manifest_sha256"], source.reference["snapshot_sha256"],
               source.reference["proof_sha256"])
        with self.lock:
            if self._rejected_search is not None and self._rejected_search[0] == key:
                raise PhysicalVectorMismatch(self._rejected_search[1])
            if self._search_source != key:
                _, indexes = read_payloads(source.folder, source.manifest)
                try:
                    verify_physical_vectors(source, indexes)
                except PhysicalVectorMismatch as error:
                    self._rejected_search = key, str(error)
                    raise
                self.search_index = indexes
                self._search_source = key
            return self.search_index


def present_document(rights: RightsSnapshot, row: dict, now: datetime) -> dict:
    return {**row, **{key: row[key] if row.get(key) is not None and display_allowed(rights, row, key, now)
                     else None for key in DISPLAY_FIELDS}}


def _evidence_allowed(rights: RightsSnapshot, row: dict, now: datetime) -> bool:
    return rights.decide(*document_key(row), "display_evidence", EVIDENCE_FIELDS, at=now).status == "allowed"


def _restrict_response_display(part: dict, rights: RightsSnapshot, now: datetime) -> None:
    """Apply display rights to a detached result."""
    table = part.get("table")
    if table == "documents":
        part["rows"] = [present_document(rights, row, now) for row in part["rows"]]
    elif part.get("target") == "documents":
        for hit in part["matches"]:
            hit["reference"] = present_document(rights, hit["reference"], now)
    elif table == "topic_industry_evidence":
        part["rows"] = [row for row in part["rows"] if _evidence_allowed(rights, row, now)]
    elif table == "topic_events":
        for event in part["rows"]:
            event["evidence"] = [row for row in event["evidence"] if _evidence_allowed(rights, row, now)]


@dataclass(frozen=True, eq=False)
class TopicServingPart:
    """An internal result captured by a particular view for final response validation."""

    _view: "TopicServingView" = field(repr=False)
    _feature: str | None
    _value: dict = field(repr=False)


class ActiveTopicRepository(Protocol):
    def open_active(self, *, allow_fallback: bool = False) -> "TopicServingView | None": ...


class TopicServingRepository:
    """Keeps the most recent parsed publication and any publications pinned by requests."""

    def __init__(self, root: Path, authority: Authority):
        self.authority = authority
        self.root = authority.directory(root)
        self._lock = RLock()
        self._loaded: WeakValueDictionary[PublicationRef, LoadedGeneration] = WeakValueDictionary()
        self._recent = None

    def _open(self, candidate: PublicationRef, selection: str, *, parent_id=None, active=False,
              fallback=False, expected_order=None):
        folder, manifest = read_manifest(self.root, candidate.generation, publication=candidate.publication)
        reference = manifest["identity"]["parent"]
        if parent_id is not None and reference["topic_gold_generation"] != parent_id:
            raise ValueError("Serving candidate has a different G01")
        if expected_order is not None and expected_order != as_of(reference):
            raise ValueError("Serving pointer disagrees with the selected generation")
        requested = reference["topic_gold_generation"]
        parent, expected = self.authority.parent(requested)
        if digest(expected) != digest(reference):
            raise ValueError("Serving candidate differs from its G01 binding")
        self.authority.pinned(parent)
        with self.authority.guard(requested, parent, active=active):
            pass
        check_files(folder, manifest, CORE_KEYS)
        with self._lock:
            loaded = self._loaded.get(candidate)
            if loaded is None or folder != loaded.folder or manifest != loaded.manifest:
                loaded = LoadedGeneration(folder, manifest)
                loaded.rows("topics")
                loaded.rows("topic_latest_windows")
                self._loaded[candidate] = loaded
            self._recent = loaded
        return TopicServingView(self.authority, loaded, selection, fallback, active)

    def open_active(self, *, allow_fallback: bool = False):
        try:
            parent = self.authority.active_generation()
            selection = pointer(self.root)
            if selection is None or selection["parent"] != parent:
                return None
        except INVALID:
            return None
        for fallback, publication in enumerate((selection["current"], selection["previous"])):
            if publication is None or (fallback and not allow_fallback):
                continue
            try:
                return self._open(publication, "active", parent_id=parent, active=True,
                                  fallback=bool(fallback), expected_order=as_of(selection))
            except INVALID:
                continue
        return None

    def open_exact(self, generation: str, *, publication: str | None = None):
        try:
            return self._open(PublicationRef(generation, publication), "exact")
        except INVALID:
            return None

    def open_archive(self, parent_id: str):
        if not hash_id(parent_id):
            return None
        try:
            publications = candidates(self.root, parent_id)
        except INVALID:
            return None
        for offset, publication in enumerate(publications):
            try:
                return self._open(publication, "archive", parent_id=parent_id, fallback=offset > 0)
            except INVALID:
                continue
        return None


@dataclass(frozen=True)
class TopicServingView:
    authority: Authority
    _loaded: LoadedGeneration
    selection: str
    fallback: bool
    active: bool

    @property
    def generation(self) -> str:
        return self._loaded.manifest["generation"]

    @property
    def publication(self) -> str | None:
        return self._loaded.manifest.get("publication")

    @property
    def embedding_space(self) -> EmbeddingSpace:
        return EmbeddingSpace(**self._identity["parent"]["embedding_space"])

    @property
    def _identity(self):
        return self._loaded.manifest["identity"]

    @property
    def _parent_id(self):
        return self._identity["parent"]["topic_gold_generation"]

    def _parent(self):
        parent, binding_ = self.authority.parent(self._parent_id)
        if digest(binding_) != digest(self._identity["parent"]):
            raise ValueError("Pinned Serving view no longer has its exact G01 binding")
        folder, manifest = read_manifest(self._loaded.folder.parent.parent, self.generation,
                                         publication=self.publication)
        if folder != self._loaded.folder or manifest != self._loaded.manifest:
            raise ValueError("Pinned Serving Manifest changed")
        return parent, self.authority.pinned(parent)[1]

    def _response(self, status: str, **fields: object) -> dict:
        response: dict[str, object] = {"status": status, "serving_generation": self.generation}
        publication = self.publication
        if publication is not None:
            response["serving_publication"] = publication
        response.update(fields)
        return response

    def _feature(self, name, parent):
        feature = self._identity["features"][name]
        if feature["state"] != "ready":
            return feature, None
        reference = feature["reference"]

        def validate():
            if name == "industry":
                found = self.authority.industry(self._parent_id, parent, reference["generation"])
                check_files(self._loaded.folder, self._loaded.manifest, INDUSTRY_KEYS)
            else:
                found = self.authority.search(self._parent_id, parent, reference["publication"])
            if found is None or digest(found[0]) != digest(reference):
                raise ValueError("Pinned Serving feature no longer matches its exact reference")
            return found

        return feature_state(validate)

    def _search_rights(self, parent, rights, found, members):
        status, _ = feature_state(lambda: (
            validate_search_rights(found[1], parent, rights, members) or found
        ))
        return status

    def _request(self, features, compute):
        try:
            parent, members = self._parent()
            with self.authority.guard(self._parent_id, parent, active=self.active):
                pass
            initial = {feature: self._feature(feature, parent) for feature in features}
            search_source = initial.get("search", (None, None))[1]
            if search_source is not None:
                with self.authority.guard(self._parent_id, parent, active=self.active) as rights:
                    status = self._search_rights(parent, rights, search_source, members)
                if status["state"] == "ready":
                    try:
                        self._loaded.indexes(search_source)
                    except PermissionError:
                        status = binding("unavailable")
                    except READ_INVALID:
                        status = binding("corrupt")
                if status["state"] != "ready":
                    initial["search"] = status, None
            try:
                finish = compute(initial)
            except READ_INVALID:
                if len(features) != 1:
                    raise
                initial[features[0]] = binding("corrupt"), None
                finish = compute(initial)
            # Computation and lazy decoding run without writer locks. Verify the same view again.
            restored, members = self._parent()
            final = {name: self._feature(name, restored) if original[1] is not None else original
                     for name, original in initial.items()}
            check_files(self._loaded.folder, self._loaded.manifest, CORE_KEYS)
            with self.authority.guard(self._parent_id, restored, active=self.active) as rights:
                if final.get("search", (None, None))[1] is not None:
                    state = self._search_rights(restored, rights, final["search"][1], members)
                    if state["state"] != "ready":
                        final["search"] = state, None
                return finish({key: state for key, (state, _) in final.items()}, rights)
        except READ_INVALID:
            return self._response("unavailable")

    def overview(self):
        return self._overview(("industry", "search"))

    def _overview(self, features: tuple[str, ...]) -> dict:
        def materialize(_):
            latest = {row["topic_id"]: row for row in self._loaded.rows("topic_latest_windows")}
            topics = [{**topic, "latest_window": latest.get(topic["topic_id"])}
                      for topic in self._loaded.rows("topics")]
            parent = self._identity["parent"]

            def result(states, _):
                return deepcopy(self._response(
                    "ready", selection=self.selection, fallback=self.fallback, parent=parent,
                    freshness={
                        "input_as_of": parent["input_as_of"], "analysis_as_of": parent["analysis_as_of"],
                        "published_at": self._loaded.manifest["published_at"],
                    },
                    features={name: {**status, "reason": REASONS[status["state"]]} for name, status in states.items()},
                    topics=topics,
                ))

            return result

        return self._request(features, materialize)

    def validate_current(self, *, feature: str | None = None):
        """Check the current eligibility of a pinned view or one optional feature."""
        if feature not in (None, "industry", "search"):
            raise ValueError("Unknown Topic Serving feature")

        def materialize(_):
            return lambda states, _: self._response(states[feature]["state"] if feature is not None else "ready")

        return self._request((feature,) if feature is not None else (), materialize)

    def overview_part(self) -> TopicServingPart:
        result = self._overview(())
        result.pop("features", None)
        return TopicServingPart(self, None, result)

    def read_part(self, table: str, *, topic_id: str | None = None) -> TopicServingPart:
        result = self.read(table, topic_id=topic_id)
        # A missing table marker denotes a common validation failure in _request.
        feature = "industry" if table in INDUSTRY_KEYS and "table" in result else None
        return TopicServingPart(self, feature, result)

    def search_part(self, space: EmbeddingSpace, target: str, vector, k: int, *,
                    sources=None, topic_id: str | None = None) -> TopicServingPart:
        result = self.search(space, target, vector, k, sources=sources, topic_id=topic_id)
        feature = "search" if "target" in result else None
        return TopicServingPart(self, feature, result)

    def finalize_response(self, parts: Mapping[str, TopicServingPart]) -> dict:
        """Return the eligible parts to use for the response, with all display rights reapplied."""
        parts = dict(parts)
        if any(not isinstance(part, TopicServingPart) or part._view is not self for part in parts.values()):
            raise ValueError("Response parts must come from the same Topic Serving view")

        unavailable = {}
        features = dict.fromkeys(part._feature for part in parts.values() if part._feature is not None)
        for part in parts.values():
            state = part._value["status"]
            if state == "ready":
                continue
            if part._feature is None:
                return self._response("unavailable")
            unavailable.setdefault(part._feature, state)

        def materialize(_):
            detached = {name: deepcopy(part._value) for name, part in parts.items()
                        if part._feature not in unavailable}

            def result(states, rights):
                statuses = {name: unavailable[name] if name in unavailable else states[name]["state"]
                            for name in features}
                now = datetime.now(UTC)
                eligible = {}
                for name, value in detached.items():
                    feature = parts[name]._feature
                    if feature is None or statuses[feature] == "ready":
                        _restrict_response_display(value, rights, now)
                        eligible[name] = value
                references = {}
                for name, state in statuses.items():
                    if state != "ready":
                        continue
                    reference = states[name]["reference"]
                    details = {key: reference[key] for key in ("generation", "publication") if key in reference}
                    if name == "industry" and "assets" in reference:
                        details["table"] = deepcopy(reference["assets"]["table"])
                    references[name] = details
                return self._response("ready", features=statuses, feature_references=references, parts=eligible)

            return result

        return self._request(tuple(name for name in features if name not in unavailable), materialize)

    def read(self, table: str, *, topic_id: str | None = None):
        if table not in CORE_KEYS and table not in INDUSTRY_KEYS:
            raise ValueError("Unknown Topic Serving table")

        def materialize(features):
            available = not features or features["industry"][1] is not None
            rows = [row for row in self._loaded.rows(table) if topic_id is None or row.get("topic_id") == topic_id] if available else []

            def result(states, rights):
                state = states["industry"]["state"] if states else "ready"
                output = self._response(state, table=table)
                if state != "ready":
                    return output
                now = datetime.now(UTC)
                if table == "documents":
                    output["rows"] = [present_document(rights, row, now) for row in rows]
                elif table == "topic_industry_evidence":
                    output["rows"] = [
                        {key: value for key, value in row.items() if key not in PRIVATE_EVIDENCE}
                        for row in rows if _evidence_allowed(rights, row, now)
                    ]
                else:
                    output["rows"] = deepcopy(rows)
                if table == "topic_events":
                    _restrict_response_display(output, rights, now)
                    output["event_links_status"] = "linked" if rows else "not_linked"
                return output

            return result

        return self._request(("industry",) if table in INDUSTRY_KEYS else (), materialize)

    def search(self, space, target, vector, k, *, sources=None, topic_id=None):
        from analysis.vector_search import unit_float32

        if (target not in ("topics", "documents") or type(k) is not int or k < 1
                or (target == "topics" and (sources is not None or topic_id is not None))
                or space != self.embedding_space):
            raise ValueError("Invalid Topic Serving search request")
        try:
            unit_float32(vector)
        except ValueError as error:
            raise InvalidTopicSearchVector(str(error)) from error

        def materialize(features):
            source = features["search"][1]
            hits, documents = [], []
            if source is not None:
                hits = self._loaded.indexes(source).search(space, target, vector, k, sources=sources, topic_id=topic_id)
                if target == "documents":
                    index = self._loaded.documents()
                    for hit in hits:
                        found = index[hit.evidence.key]
                        if found["revision_id"] != hit.evidence.revision_id:
                            raise ValueError("Search hit does not resolve the exact Serving document revision")
                        documents.append(found)

            def result(states, rights):
                feature = states["search"]
                response = self._response(feature["state"], target=target)
                if feature["state"] != "ready":
                    return response
                now = datetime.now(UTC)
                response.update(deepcopy(feature["reference"]))
                response["matches"] = [
                    {"rank": rank, "key": hit.evidence.key, "score": hit.score,
                     "reference": present_document(rights, documents[rank - 1], now)
                     if target == "documents" else asdict(hit.evidence)}
                    for rank, hit in enumerate(hits, 1)
                ]
                return response

            return result

        return self._request(("search",), materialize)
