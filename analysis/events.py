"""Deterministic event assignment and discovery for one embedding space."""
import hashlib
import json
import math
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from typing import Callable, Iterable, TypeVar

try:
    import numpy
except ModuleNotFoundError as error:
    if error.name != "numpy":
        raise
    numpy = None

ALGORITHM = "contextual-cosine-v1"
Candidate = TypeVar("Candidate")


def canonical(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value: object) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def utc(value: str) -> str:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("Timestamp requires a UTC offset")
    return parsed.astimezone(UTC).isoformat(timespec="microseconds")


def unit(vector: Iterable[float]) -> tuple[float, ...]:
    values = tuple(vector)
    try:
        magnitude = math.hypot(*values)
    except OverflowError as error:
        raise ValueError("Vector magnitude must be finite") from error
    if not math.isfinite(magnitude) or magnitude == 0:
        raise ValueError("Vector magnitude must be finite and nonzero")
    return tuple(value / magnitude for value in values)


def cosine(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    if numpy is None:
        value = math.fsum(a * b for a, b in zip(left, right, strict=True))
    else:
        value = float(numpy.dot(left, right))
    return round(max(-1.0, min(1.0, value)), 12)


@dataclass(frozen=True)
class EmbeddingSpace:
    dataset: str
    model_id: str
    model_revision: str
    preprocessing_version: str
    inference_mode: str
    dimension: int

    def __post_init__(self) -> None:
        if self.dataset not in ("mock", "real") or self.inference_mode not in ("fixture", "mock", "cpu", "cuda"):
            raise ValueError("Unknown dataset or inference mode")
        if self.dataset == "real" and self.inference_mode in ("fixture", "mock"):
            raise ValueError("Mock space cannot contain real data")
        if type(self.dimension) is not int or self.dimension <= 0:
            raise ValueError("Embedding dimension must be positive")
        if any(not isinstance(key, str) or not key.strip()
               for key in (self.model_id, self.model_revision, self.preprocessing_version)):
            raise ValueError("Incomplete embedding space")


@dataclass(frozen=True)
class Policy:
    assignment_min: float
    discovery_min: float
    context_hours: float

    def __post_init__(self) -> None:
        if any(type(value) not in (float, int) or not 0 < value <= 1
               for value in (self.assignment_min, self.discovery_min)):
            raise ValueError("Similarity thresholds must be in (0, 1]")
        if type(self.context_hours) not in (float, int) or not math.isfinite(self.context_hours) or self.context_hours <= 0:
            raise ValueError("Context window must be positive and finite")


@dataclass(frozen=True)
class Document:
    space: EmbeddingSpace
    doc_id: str
    revision_id: str
    observed_at: str
    vector: tuple[float, ...]
    title: str = ""
    place_id: str | None = None
    actor_id: str | None = None
    event_time: str | None = None
    event_time_basis: str = "unavailable"
    event_evidence_ref: str | None = None

    def __post_init__(self) -> None:
        if any(not isinstance(value, str) or not value.strip() for value in (self.doc_id, self.revision_id)):
            raise ValueError("Document and revision IDs are required")
        if not isinstance(self.title, str) or any(
            value is not None and (not isinstance(value, str) or not value.strip())
            for value in (self.place_id, self.actor_id, self.event_evidence_ref)
        ):
            raise ValueError("Invalid title or context identifier")
        object.__setattr__(self, "observed_at", utc(self.observed_at))
        values = tuple(self.vector)
        if len(values) != self.space.dimension or any(type(number) not in (float, int) for number in values):
            raise ValueError("Invalid vector dimension or component type")
        normalized = unit(values)
        if not math.isclose(math.hypot(*values), 1.0, rel_tol=1e-15, abs_tol=1e-15):
            values = normalized
        object.__setattr__(self, "vector", tuple(map(float, values)))
        if self.event_time is not None:
            if self.event_time_basis != "source_event_time" or not self.event_evidence_ref:
                raise ValueError("Event time needs an explicit source and reference")
            object.__setattr__(self, "event_time", utc(self.event_time))
        elif self.event_time_basis != "unavailable" or self.event_evidence_ref is not None:
            raise ValueError("Event time evidence has no event time")


@dataclass(frozen=True)
class Member:
    document: Document
    similarity: float


@dataclass(frozen=True)
class Event:
    event_id: str
    anchor: Document
    members: tuple[Member, ...]
    centroid: tuple[float, ...]
    representative: Document
    first_observed_at: str
    last_observed_at: str
    status: str

    @property
    def document_count(self) -> int:
        return len(self.members)


@dataclass(frozen=True)
class Catalog:
    space: EmbeddingSpace
    policy: Policy
    events: tuple[Event, ...] = ()
    pending: tuple[Document, ...] = ()


def document_order(document: Document) -> tuple[str, str, str]:
    return document.observed_at, document.doc_id, document.revision_id


def require_space(space: EmbeddingSpace, document: Document) -> None:
    if document.space != space:
        raise ValueError("Cannot mix embedding spaces")


def context_matches(first: Document, second: Document, policy: Policy) -> bool:
    if not (first.place_id and first.actor_id and first.place_id == second.place_id and first.actor_id == second.actor_id):
        return False
    if first.event_time and second.event_time:
        left, right = first.event_time, second.event_time
    else:
        left, right = first.observed_at, second.observed_at
    difference = abs(datetime.fromisoformat(left) - datetime.fromisoformat(right))
    return difference.total_seconds() <= policy.context_hours * 3600


def assign_existing(catalog: Catalog, document: Document) -> tuple[str | None, float | None]:
    require_space(catalog.space, document)
    matches = []
    for event in catalog.events:
        if context_matches(event.anchor, document, catalog.policy):
            to_centroid = cosine(event.centroid, document.vector)
            to_anchor = cosine(event.anchor.vector, document.vector)
            if min(to_centroid, to_anchor) >= catalog.policy.assignment_min:
                matches.append((event.event_id, to_centroid))
    return min(matches, key=lambda match: (-match[1], match[0])) if matches else (None, None)


def centroid_for(documents: tuple[Document, ...]) -> tuple[float, ...]:
    return unit(math.fsum(column) / len(documents) for column in zip(*(document.vector for document in documents), strict=True))


def build_event(anchor: Document, members: tuple[Member, ...], previous: Event | None = None) -> Event:
    event_id = previous.event_id if previous else "evt-" + digest({
        "space": asdict(anchor.space), "doc_id": anchor.doc_id, "revision_id": anchor.revision_id,
    })
    if not members:
        if previous is None:
            raise ValueError("New events require members")
        return replace(previous, members=(), status="dormant")
    members = tuple(sorted(members, key=lambda member: document_order(member.document)))
    documents = tuple(member.document for member in members)
    centroid = centroid_for(documents)
    representative = min(documents, key=lambda doc: (-cosine(centroid, doc.vector), document_order(doc)))
    first, last = documents[0].observed_at, documents[-1].observed_at
    if previous is None:
        members = tuple(Member(doc, cosine(centroid, doc.vector)) for doc in documents)
        status = "emerging"
    else:
        first, last = min(first, previous.first_observed_at), max(last, previous.last_observed_at)
        if not previous.members:
            status = "reactivated"
        elif members == previous.members:
            return previous
        else:
            status = "active"
    return Event(event_id, anchor, members, centroid, representative, first, last, status)


def latest_documents(space: EmbeddingSpace, documents: Iterable[Document]) -> tuple[Document, ...]:
    latest: dict[str, Document] = {}
    seen: dict[tuple[str, str], Document] = {}
    for document in documents:
        require_space(space, document)
        key = (document.doc_id, document.revision_id)
        if key in seen and seen[key] != document:
            raise ValueError("Conflicting content for the same document revision")
        seen[key] = document
        previous = latest.get(document.doc_id)
        if previous is None or document_order(document) > document_order(previous):
            latest[document.doc_id] = document
    return tuple(sorted(latest.values(), key=document_order))


def complete_link_groups(
    candidates: Iterable[Candidate], compatible: Callable[[Candidate, Candidate], bool],
) -> list[list[Candidate]]:
    """Place ordered candidates in the first group compatible with every member."""
    groups: list[list[Candidate]] = []
    for candidate in candidates:
        for group in groups:
            if all(compatible(other, candidate) for other in group):
                group.append(candidate)
                break
        else:
            groups.append([candidate])
    return groups


def rebuild(catalog: Catalog, observations: Iterable[Document]) -> Catalog:
    owners = {
        member.document.doc_id: (event.event_id, member)
        for event in catalog.events for member in event.members
    }
    old = tuple(member.document for _, member in owners.values()) + catalog.pending
    latest = latest_documents(catalog.space, (*old, *observations))
    if latest == tuple(sorted(old, key=document_order)):
        return catalog

    by_event: dict[str, list[Member]] = {event.event_id: [] for event in catalog.events}
    unassigned: list[Document] = []
    for document in latest:
        previous = owners.get(document.doc_id)
        if previous and previous[1].document == document:
            by_event[previous[0]].append(previous[1])
            continue
        event_id, score = assign_existing(catalog, document)
        if event_id is None:
            unassigned.append(document)
        else:
            assert score is not None
            by_event[event_id].append(Member(document, score))

    groups = complete_link_groups(
        unassigned, lambda other, doc: context_matches(other, doc, catalog.policy)
        and cosine(other.vector, doc.vector) >= catalog.policy.discovery_min,
    )

    events = [build_event(event.anchor, tuple(by_event[event.event_id]), event) for event in catalog.events]
    pending = []
    for group in groups:
        if len(group) >= 2:
            created = build_event(group[0], tuple(Member(doc, 0) for doc in group))
            events.append(created)
        else:
            pending.append(group[0])
    return Catalog(catalog.space, catalog.policy, tuple(sorted(events, key=lambda event: event.event_id)), tuple(pending))
