"""Reconcile Topic catalog members and discover bounded, corroborated new topics."""

import math
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass

from analysis.events import cosine
from analysis.topic_catalog import ORIGIN_FIELDS, valid_discovery_evidence
from analysis.topic_discovery import (
    Evidence, bounded_groups, direction, independent_groups, overlaps, representative, vector_sum,
)
from analysis.topic_inputs import TopicInput
from analysis.topics import TopicDocument, TopicPolicy, assign, supports, topic_id


@dataclass(frozen=True)
class BatchInputs:
    view: TopicInput
    policy: TopicPolicy
    historical: dict[str, TopicDocument]
    presentation: dict[str, Evidence]
    stream_decisions: dict[str, list[dict]]
    discovery_keys: set[str] | None = None
    event_generation: str | None = None
    events: tuple[dict, ...] = ()
    origin_access: Callable[[dict, tuple[str, ...]], bool] | None = None


def discovery_evidence(documents: list[TopicDocument], presentation: dict[str, Evidence]) -> list[dict]:
    result = []
    for document in sorted(documents, key=lambda doc: doc.order()):
        corroboration = presentation.get(document.doc_id, Evidence())
        fields = [field for field in ORIGIN_FIELDS if getattr(corroboration, field)]
        if fields:
            result.append({"document": document.ref(), "fields": fields})
    return result


def update_sum(
    previous_sum: list[float], previous: list[dict], current: list[TopicDocument],
    historical: dict[str, TopicDocument],
) -> tuple[tuple[float, ...], bool]:
    """Use prior contributions only when their original vectors are still authorized."""
    current_refs = {doc.doc_id: doc.ref() for doc in current}
    previous_refs = {ref["doc_id"]: ref for ref in previous}
    removed = [ref for doc_id, ref in previous_refs.items() if current_refs.get(doc_id) != ref]
    added = [doc for doc in current if previous_refs.get(doc.doc_id) != doc.ref()]
    if (not previous_sum or len(previous_sum) != len(current[0].vector)
            or not all(supports(ref, historical) for ref in removed)):
        return vector_sum(current), False
    old_vectors = [historical[ref["doc_id"]].vector for ref in removed]
    totals = tuple(
        math.fsum([value, *(-vector[index] for vector in old_vectors), *(doc.vector[index] for doc in added)])
        for index, value in enumerate(previous_sum)
    )
    return totals, True


def render_topic(
    base: dict, links: list[dict], previous: list[dict], inputs: BatchInputs,
) -> tuple[dict, bool]:
    documents = inputs.view.documents
    current = sorted((documents[row["document"]["doc_id"]] for row in links), key=lambda doc: doc.order())
    if not current:
        return {**base, "status": "inactive", "anchor": None, "anchor_vector": None, "centroid": None,
                "vector_sum": [], "eligible_count": 0, "representative": None, "representative_title": None}, False
    # The current input can supply unchanged old contributions; allowed superseded vectors are optional.
    historical = {**documents, **inputs.historical}
    total, incremental = update_sum(base.get("vector_sum", []), previous, current, historical)
    centroid = direction(total)
    if centroid is None:
        # An exactly cancelling group has no direction for assignment.
        return {**base, "status": "inactive", "anchor": None, "anchor_vector": None, "centroid": None,
                "vector_sum": list(total), "eligible_count": len(current), "representative": None,
                "representative_title": None}, incremental
    rep = representative(current, centroid)
    named = [doc for doc in current if inputs.presentation.get(doc.doc_id, Evidence()).title is not None]
    if named:
        rep = representative(named, centroid)
    anchor = base.get("anchor")
    current_by_id = {doc.doc_id: doc for doc in current}
    scoring = current_by_id[anchor["doc_id"]] if supports(anchor, current_by_id) else representative(current, centroid)
    return {**base, "status": "active", "anchor": scoring.ref(), "anchor_vector": list(scoring.vector),
            "centroid": list(centroid), "vector_sum": list(total), "eligible_count": len(current),
            "representative": rep.ref(), "representative_title": inputs.presentation.get(rep.doc_id, Evidence()).title,
            "last_observed_at": max(doc.observed_at for doc in current)}, incremental


def new_topic(anchor: TopicDocument, cutoff: str) -> dict:
    return {"topic_id": topic_id(anchor), "birth": {"source": anchor.source, "doc_id": anchor.doc_id,
            "revision_id": anchor.revision_id}, "anchor": anchor.ref(), "created_at": cutoff,
            "last_observed_at": anchor.observed_at}


def link(document: TopicDocument, match: dict, method: str) -> dict:
    return {"document": document.ref(), **match, "method": method}


def event_links(members: list[dict], generation: str | None, events: tuple[dict, ...]) -> list[dict]:
    if generation is None:
        return []
    by_document = defaultdict(list)
    for event in events:
        for member in event["members"]:
            document = member["document"]
            by_document[(document["doc_id"], document["revision_id"])].append(event["event_id"])
    links = defaultdict(list)
    for member in members:
        ref = member["document"]
        for event_id in by_document[(ref["doc_id"], ref["revision_id"])]:
            links[(member["topic_id"], event_id)].append(ref)
    return [{"topic_id": topic_key, "event_id": event_id, "event_generation": generation,
             "evidence": sorted(rows, key=lambda row: (row["doc_id"], row["revision_id"]))}
            for (topic_key, event_id), rows in sorted(links.items())]


def catalog_changes(old: dict, topics: list[dict], members: list[dict], view: TopicInput) -> list[dict]:
    previous = {(row["topic_id"], row["document"]["doc_id"]): row["document"] for row in old.get("members", [])}
    current = {(row["topic_id"], row["document"]["doc_id"]): row["document"] for row in members}
    input_changes = {row["doc_id"]: row for row in view.changes}
    changes = []
    for key in sorted(previous.keys() | current.keys()):
        before, after = previous.get(key), current.get(key)
        if before == after:
            continue
        source = input_changes.get(key[1], {})
        changes.append({
            "topic_id": key[0], "doc_id": key[1], "previous_revision_id": (before or {}).get("revision_id"),
            "revision_id": (after or {}).get("revision_id"), "input_change_id": source.get("change_id"),
            "reason": source.get("reason") or source.get("kind") or "membership_changed",
        })
    former = {topic["topic_id"]: topic for topic in old.get("topics", [])}
    for topic in topics:
        before = former.get(topic["topic_id"], {})
        if before.get("anchor") != topic["anchor"] or before.get("status") != topic["status"]:
            changes.append({"topic_id": topic["topic_id"], "reason": "topic_state", "status": topic["status"],
                            "previous_anchor": before.get("anchor"), "anchor": topic["anchor"]})
    return changes


def rebuild(old: dict, inputs: BatchInputs, unit_id: str) -> dict:
    view, policy = inputs.view, inputs.policy
    space = next(iter(view.documents.values())).space if view.documents else None
    cutoff = view.manifest["identity"]["silver_as_of"]
    previous_links = defaultdict(list)
    links = defaultdict(list)
    bases = {topic["topic_id"]: topic for topic in old.get("topics", [])}
    for row in old.get("members", []):
        key = row["topic_id"]
        ref = row["document"]
        previous_links[key].append(ref)
        if supports(ref, view.documents):
            links[key].append(row)
    if inputs.origin_access is not None:
        for key, base in bases.items():
            if valid_discovery_evidence(base, links[key], inputs.origin_access, policy.min_independent):
                continue
            # Keep the existing Topic identity if its surviving discovery cohort still qualifies.
            current = [view.documents[row["document"]["doc_id"]] for row in links[key]
                       if row["method"] == "complete_link"]
            independent = independent_groups(current, inputs.presentation)
            if len(set(independent.values())) < policy.min_independent:
                bases[key] = {**base, "discovery_evidence": []}
                links[key].clear()
                continue
            bases[key] = {**base, "discovery_evidence": discovery_evidence(current, inputs.presentation)}
            links[key] = [{**row, "independent_group": independent.get(row["document"]["doc_id"])}
                          if row["method"] == "complete_link" else row for row in links[key]]
    assigned = {row["document"]["doc_id"] for rows in links.values() for row in rows}

    # Reconcile invalidated contributions before using a Topic to score new documents.
    basis = [render_topic(base, links[key], previous_links[key], inputs)[0] for key, base in sorted(bases.items())]
    stream_verified = 0
    for document in sorted(view.documents.values(), key=lambda doc: doc.order()):
        if document.doc_id in assigned:
            continue
        matches = assign(document, basis, space, policy)
        if not matches:
            continue
        method = "batch_revalidated"
        if matches == inputs.stream_decisions.get(document.doc_id):
            stream_verified += 1
            method = "stream_verified"
        for match in matches:
            links[match["topic_id"]].append(link(document, match, method))
        assigned.add(document.doc_id)

    unassigned = [doc for doc in view.documents.values() if doc.doc_id not in assigned]
    groups, reasons, cursor, comparisons = bounded_groups(
        unassigned, policy, cutoff, old.get("discovery_cursor"), inputs.discovery_keys,
    )
    new_count = 0
    for group in groups:
        independent = independent_groups(group, inputs.presentation)
        if len(set(independent.values())) < policy.min_independent:
            reasons.update((doc.doc_id, "insufficient_independent_support") for doc in group)
            continue
        centroid = direction(vector_sum(group))
        if centroid is None:
            reasons.update((doc.doc_id, "undefined_centroid") for doc in group)
            continue
        anchor = representative([doc for doc in group if doc.doc_id in independent], centroid)
        key = topic_id(anchor)
        duplicate = overlaps(centroid, anchor, basis, policy)
        if duplicate is not None or key in bases and links[key]:
            reasons.update((doc.doc_id, "existing_topic_overlap") for doc in group)
            continue
        if key not in bases:
            bases[key] = new_topic(anchor, cutoff)
            new_count += 1
        if inputs.origin_access is not None:
            bases[key] = {**bases[key], "discovery_evidence": discovery_evidence(group, inputs.presentation)}
        for doc in group:
            links[key].append(link(doc, {"topic_id": key, "role": "primary",
                                        "anchor_cosine": cosine(doc.vector, anchor.vector),
                                        "centroid_cosine": cosine(doc.vector, centroid),
                                        "independent_group": independent.get(doc.doc_id)}, "complete_link"))
            assigned.add(doc.doc_id)
        basis.append(render_topic(bases[key], links[key], previous_links[key], inputs)[0])

    final = [render_topic(base, links[key], previous_links[key], inputs) for key, base in sorted(bases.items())]
    topics = [record for record, _ in final]
    members = sorted((row for rows in links.values() for row in rows),
                     key=lambda row: (row["topic_id"], row["document"]["source"], row["document"]["doc_id"]))
    pending = [{"document": doc.ref(), "reason": reasons.get(doc.doc_id, "no_match")}
               for doc in sorted(unassigned, key=lambda value: value.order()) if doc.doc_id not in assigned]
    completed = old.get("completed_units", [])
    return {
        "input_generation": view.generation, "rights_generation": view.rights_generation, "silver_as_of": cutoff,
        "topics": topics, "members": members, "pending": pending, "changes": catalog_changes(old, topics, members, view),
        "topic_events": event_links(members, inputs.event_generation, inputs.events),
        "event_generation": inputs.event_generation, "discovery_cursor": cursor,
        "completed_units": completed if unit_id in completed else [*completed, unit_id],
        "metrics": {"new_topics": new_count, "pair_comparisons": comparisons, "stream_verified": stream_verified,
                    "incremental_topics": sum(used for _, used in final), "pending": len(pending)},
    }
