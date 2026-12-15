import json
import math
from datetime import UTC, datetime
from pathlib import Path

import pytest

from analysis.events import digest
from analysis.search_contract import HASH
from analysis.source_rights import RightsStore
from analysis.topic_catalog import TopicCatalog
from analysis.topic_inputs import locked_input
from analysis.topics import TopicDocument, assign, load_policy, topic_id
from jobs.batch.topic_input import TopicInputs, eligible_members
from jobs.streaming.topic_assignment import AssignmentWriter, enqueue, run
from test_rights_input import SPACE, policy, row, rule

POLICY = load_policy(Path("analysis/topic_policy.synthetic.json"))
AS_OF = "2026-12-01T00:00:00Z"


def vector(x, y):
    return [x, y] + [0.0] * 1022


def document(name, values):
    from analysis.source_rights import RightsSnapshot

    snapshot = RightsSnapshot.parse(policy(rule()))
    members, vectors = eligible_members([row(name, vector=values)], SPACE, snapshot, datetime.now(UTC))
    return TopicDocument.from_input(SPACE, members[0], vectors[0]["vector"])


def topic(anchor, centroid=None, identifier=None):
    return {
        "topic_id": identifier or topic_id(anchor), "birth": anchor.ref(), "anchor": anchor.ref(),
        "anchor_vector": list(anchor.vector), "centroid": list(centroid or anchor.vector),
        "vector_sum": list(anchor.vector), "eligible_count": 1, "status": "active",
        "representative": anchor.ref(), "representative_title": None,
        "created_at": AS_OF, "last_observed_at": anchor.observed_at,
    }


def test_two_independent_thresholds_boundary_and_multiple_topics():
    target = document("target", vector(1, 0))
    anchor = document("anchor", vector(0.78, math.sqrt(1 - 0.78**2)))
    good_center = vector(0.82, math.sqrt(1 - 0.82**2))
    assert [r["topic_id"] for r in assign(target, [topic(anchor, good_center, "a")], SPACE, POLICY)] == ["a"]
    orthogonal = document("other", vector(0, 1))
    assert not assign(target, [topic(anchor, orthogonal.vector)], SPACE, POLICY)
    assert not assign(target, [topic(orthogonal, good_center)], SPACE, POLICY)
    assert not assign(target, [topic(orthogonal)], SPACE, POLICY)
    matches = assign(target, [topic(anchor, good_center, "z"), topic(anchor, good_center, "a")], SPACE, POLICY)
    assert [(m["topic_id"], m["role"]) for m in matches] == [("a", "primary"), ("z", "secondary")]


@pytest.mark.parametrize("values", [[1, 0], [0.0] * 1024, [math.nan] * 1024, [math.inf] * 1024])
def test_invalid_vectors_are_rejected(values):
    from analysis.topics import checked_vector

    with pytest.raises(ValueError):
        checked_vector(values)


def test_assignment_rejects_another_space():
    from dataclasses import replace

    target = document("target", vector(1, 0))
    with pytest.raises(ValueError, match="embedding spaces"):
        assign(target, [], replace(SPACE, model_revision="another"), POLICY)


def make_source(tmp_path):
    rights = RightsStore(tmp_path / "rights.json")
    rights.replace(policy(rule()))
    source = TopicInputs(tmp_path / "input", rights, SPACE)
    official = TopicCatalog(tmp_path / "catalog", SPACE, POLICY)
    return source, official


def publish_documents(source, marker, *rows):
    rights = source.rights.load()
    members, vectors = eligible_members(rows, SPACE, rights, datetime.now(UTC))
    return source.publish(digest(marker), AS_OF, rights, members, vectors)


def test_catalog_and_evidence_use_fixed_generation(tmp_path):
    source, catalog = make_source(tmp_path)
    publish_documents(source, "first", row("anchor"), row("target"))
    with locked_input(source) as view, catalog.batch_writer():
        anchor = view.documents["anchor"]
        committed = catalog.publish_locked({
            "topics": [topic(anchor)], "members": [{"document": anchor.ref(), "topic_id": topic_id(anchor)}],
            "pending": [], "topic_events": [], "changes": [], "input_generation": view.generation,
            "rights_generation": view.rights_generation,
        }, None, False)

    key = enqueue(source, catalog, tmp_path / "queue")
    notice = json.loads((tmp_path / "queue" / f"{key}.json").read_bytes())
    writer = AssignmentWriter(source, catalog, tmp_path / "evidence")
    evidence = writer.publish(notice)
    assert evidence["catalog_generation"] == committed
    assert evidence == writer.publish(notice)
    assert all(r["matches"][0]["topic_id"] == topic_id(anchor) for r in evidence["decisions"])
    assert catalog.pointers()["current"] == committed
    publish_documents(source, "second", row("anchor"), row("target", revision="rev-2"))
    assert writer.publish(notice) is None


def test_actual_spark_micro_batches_and_retry(tmp_path, monkeypatch):
    pytest.importorskip("pyspark")
    source, catalog = make_source(tmp_path)
    queue, evidence, checkpoint = (tmp_path / name for name in ("queue", "evidence", "checkpoint"))
    publish_documents(source, "one", row("a"))
    first = enqueue(source, catalog, queue)
    original = AssignmentWriter.foreach_batch

    def fail_after_evidence(self, frame, batch_id):
        original(self, frame, batch_id)
        raise RuntimeError("injected after Topic assignment evidence")

    with monkeypatch.context() as fault:
        fault.setattr(AssignmentWriter, "foreach_batch", fail_after_evidence)
        with pytest.raises(Exception, match="injected after Topic assignment evidence"):
            run(source, catalog, queue, evidence, checkpoint, available_now=True)
    artifact = evidence / f"{first}.json"
    before = artifact.read_bytes()
    assert not (checkpoint / "commits" / "0").exists()
    run(source, catalog, queue, evidence, checkpoint, available_now=True)
    assert artifact.read_bytes() == before
    assert (checkpoint / "commits" / "0").exists()

    publish_documents(source, "two", row("a"), row("b"))
    second = enqueue(source, catalog, queue)
    run(source, catalog, queue, evidence, checkpoint, available_now=True)
    assert (checkpoint / "commits" / "1").exists()
    assert {p.stem for p in evidence.glob("*.json") if HASH.fullmatch(p.stem)} == {first, second}
    assert not catalog.pointer.exists()
