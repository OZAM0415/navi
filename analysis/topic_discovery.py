"""Bounded corroboration and Complete-link discovery primitives."""

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from analysis.events import complete_link_groups, cosine, digest, unit
from analysis.real_preview import topic_source
from analysis.source_rights import nonempty
from analysis.source_scope import Eligibility, permits
from analysis.topics import TopicDocument, TopicPolicy


@dataclass(frozen=True)
class Evidence:
    origin_ref: str | None = None
    canonical_url: str | None = None
    title: str | None = None


def evidence_for(
    rows: list[dict], documents: dict[str, TopicDocument], rights: Eligibility, at: datetime,
    *, dataset: str = "mock",
) -> dict[str, Evidence]:
    result = {}
    for row in rows:
        if (row.get("source") != topic_source(dataset) or not {"source", "doc_id", "revision_id"} <= row.keys()
                or row.keys() - {"source", "doc_id", "revision_id", "origin_ref", "canonical_url", "title"}):
            raise ValueError("Corroboration source does not match the Topic dataset")
        document = documents.get(row["doc_id"])
        if document is None or row["revision_id"] != document.revision_id:
            continue
        if document.doc_id in result:
            raise ValueError("Conflicting corroboration rows")
        permitted = {}
        for field, purpose in (("origin_ref", "analyze"), ("canonical_url", "analyze"), ("title", "display_evidence")):
            value = row.get(field)
            if nonempty(value) and permits(
                rights,
                dataset, document.source, document.doc_id, document.revision_id, purpose, (field,), at=at,
            ):
                permitted[field] = value
        result[document.doc_id] = Evidence(**permitted)
    return result


def canonical_url(value: str | None) -> str | None:
    if not value:
        return None
    link = urlsplit(value)
    if link.scheme not in ("http", "https") or not link.hostname or link.username is not None:
        raise ValueError("Expected a synthetic HTTP URL for duplicate evidence")
    # Treat different tracking parameters and HTTP/HTTPS variants conservatively as one origin.
    return link.hostname.casefold() + link.path.rstrip("/")


def independent_groups(group: list[TopicDocument], evidence: dict[str, Evidence]) -> dict[str, str]:
    """Consolidate any chain of matching origin attestations or duplicate signals."""
    parents = list(range(len(group)))
    tokens: dict[tuple, int] = {}

    def root(index: int) -> int:
        while index != parents[index]:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    for index, doc in enumerate(group):
        corroboration = evidence.get(doc.doc_id, Evidence())
        keys = [("source-record", doc.source, doc.source_record_id), ("vector", doc.vector),
                ("bronze", doc.bronze_sha256)]
        if corroboration.origin_ref:
            keys.append(("origin", corroboration.origin_ref))
        url = canonical_url(corroboration.canonical_url)
        if url:
            keys.append(("url", url))
        for key in keys:
            known = tokens.setdefault(key, index)
            first, second = sorted((root(known), root(index)))
            parents[second] = first

    origins: dict[int, set[str]] = {}
    for index, doc in enumerate(group):
        origin = evidence.get(doc.doc_id, Evidence()).origin_ref
        if origin:
            origins.setdefault(root(index), set()).add(origin)
    return {doc.doc_id: digest(sorted(origins[root(index)]))
            for index, doc in enumerate(group) if root(index) in origins}


def vector_sum(documents: list[TopicDocument]) -> tuple[float, ...]:
    return tuple(math.fsum(column) for column in zip(*(doc.vector for doc in documents), strict=True))


def representative(documents: list[TopicDocument], center: tuple[float, ...]) -> TopicDocument:
    return min(documents, key=lambda doc: (-cosine(doc.vector, center), doc.order()))


def bounded_groups(
    pending: list[TopicDocument], policy: TopicPolicy, cutoff: str, cursor: list[str] | None,
    eligible_keys: set[str] | None = None,
) -> tuple[list[list[TopicDocument]], dict[str, str], list[str] | None, int]:
    earliest = datetime.fromisoformat(cutoff).astimezone(UTC) - timedelta(days=policy.pending_days)
    states = {}
    eligible = []
    for document in sorted(pending, key=lambda item: item.order()):
        eligible_for_window = (document.doc_id in eligible_keys if eligible_keys is not None
                               else datetime.fromisoformat(document.observed_at) >= earliest)
        if not eligible_for_window:
            states[document.doc_id] = "outside_discovery_window"
        else:
            eligible.append(document)
    limit = min(policy.max_candidates, (1 + math.isqrt(1 + 8 * policy.max_pair_comparisons)) // 2)
    offset = next((index for index, doc in enumerate(eligible) if doc.order() > tuple(cursor or ())), 0)
    rotated = eligible[offset:] + eligible[:offset]
    candidates = rotated[:limit]
    for document in rotated[limit:]:
        states[document.doc_id] = "discovery_budget"
    comparisons = 0

    def compatible(left: TopicDocument, right: TopicDocument) -> bool:
        nonlocal comparisons
        comparisons += 1
        return cosine(left.vector, right.vector) >= policy.discovery_min

    # FIFO selects the slice, but stable document order controls grouping within the slice.
    groups = complete_link_groups(sorted(candidates, key=lambda doc: doc.order()), compatible)
    return groups, states, list(candidates[-1].order()) if candidates else None, comparisons


def overlaps(centroid: tuple[float, ...], anchor: TopicDocument, topics: list[dict], policy: TopicPolicy) -> str | None:
    for topic in sorted(topics, key=lambda value: value["topic_id"]):
        if (topic["status"] == "active" and cosine(centroid, tuple(topic["centroid"])) >= policy.duplicate_min
                and cosine(anchor.vector, tuple(topic["anchor_vector"])) >= policy.anchor_min):
            return topic["topic_id"]
    return None


def direction(total: tuple[float, ...]) -> tuple[float, ...] | None:
    if not total or math.hypot(*total) <= 1e-12:
        return None
    return unit(total)
