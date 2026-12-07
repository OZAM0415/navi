import json
import math
from dataclasses import replace

import pytest

from analysis import topic_catalog
from analysis.events import Catalog, Document, Policy, digest, rebuild as rebuild_events
from analysis.event_catalog import catalog_json
from analysis.topic_catalog import TopicCatalog
from analysis.topic_discovery import vector_sum
from analysis.topic_inputs import locked_input
from jobs.batch import topic_catalog as batch
from jobs.streaming.topic_assignment import AssignmentWriter, enqueue
from test_rights_input import SPACE, policy, row, rule
from test_topic_assignment import POLICY, make_source, publish_documents, vector


def sample(name, angle, revision="r1"):
    rad = math.radians(angle)
    return row(name, revision, vector=vector(math.cos(rad), math.sin(rad)),
               bronze_sha256=digest([name, revision]), observed_at="2026-11-30T12:00:00Z")


def proof(doc, *, title=None, origin=None, url=None):
    return {"source": "mock", "doc_id": doc["doc_id"], "revision_id": doc["revision_id"], "title": title,
            "origin_ref": origin if origin is not None else f"fixture/{doc['doc_id']}", "canonical_url": url}


def approved_rules(*extras):
    return policy(rule(permissions={"analyze": ["vector", "origin_ref", "canonical_url"], "persist_vector": ["vector"],
                                    "display_evidence": ["title"]}), *extras)


def read(catalog, result):
    return catalog.read(result["generation"])


def seed(tmp_path, *, config=POLICY):
    source, _ = make_source(tmp_path)
    source.rights.replace(approved_rules())
    catalog = TopicCatalog(tmp_path / "catalog", SPACE, config)
    return source, catalog


def test_discover_three_replay_and_input_order(tmp_path):
    docs = [sample("a", 0), sample("b", 2), sample("c", 4)]
    identities = []
    generations = []
    for name, dataset in (("ordered", docs), ("shuffled", docs[::-1])):
        source, catalog = seed(tmp_path / name)
        publish_documents(source, "first", *dataset)
        kwargs = {"unit": "first", "corroboration": [proof(doc) for doc in dataset]}
        result = batch.run_batch(source, catalog, **kwargs)
        assert result["topics"] == result["new_topics"] == 1
        state = read(catalog, result)
        assert state["topics"][0]["eligible_count"] == 3
        assert state["topics"][0]["birth"]["doc_id"] == "b"
        assert result["pair_comparisons"] == 3
        replay = batch.run_batch(source, catalog, **kwargs)
        assert replay["reused"] and replay["generation"] == result["generation"]
        identities.append(state["topics"][0]["topic_id"])
        generations.append(result["generation"])
    assert len(set(identities)) == 1
    assert len(set(generations)) == 1


@pytest.mark.parametrize(("angles", "origins", "urls"), [
    ([0, 2, 4], ["same", "same", "other"], [None, None, None]),
    ([0, 0, 4], ["one", "two", "three"], [None, None, None]),
    ([0, 2, 4], ["one", "two", "three"], ["https://example.test/a?x=1", "http://example.test/a?x=2", None]),
    ([0, 25, 50], ["one", "two", "three"], [None, None, None]),
])
def test_prevent_duplicate_or_chained_promotion(tmp_path, angles, origins, urls):
    source, catalog = seed(tmp_path)
    docs = [sample(name, angle) for name, angle in zip("abc", angles, strict=True)]
    publish_documents(source, "first", *docs)
    result = batch.run_batch(source, catalog, unit="first", corroboration=[
        proof(doc, origin=origin, url=url) for doc, origin, url in zip(docs, origins, urls, strict=True)
    ])
    assert (result["topics"], result["pending"]) == (0, 3)


def test_missing_evidence_and_processing_bound(tmp_path):
    config = replace(POLICY, max_candidates=3, max_pair_comparisons=3)
    source, catalog = seed(tmp_path, config=config)
    docs = [sample(name, i) for i, name in enumerate("abcdef")]
    publish_documents(source, "first", *docs)
    one = batch.run_batch(source, catalog, unit="one")
    assert one["topics"] == 0 and one["pending"] == 6
    assert one["pair_comparisons"] <= 3
    deferred = [item["document"]["doc_id"] for item in read(catalog, one)["pending"]
                if item["reason"] == "discovery_budget"]
    assert deferred == ["d", "e", "f"]
    two = batch.run_batch(source, catalog, unit="two", corroboration=[proof(doc) for doc in docs])
    assert two["topics"] == 1 and two["pending"] == 3
    assert {row["document"]["doc_id"] for row in read(catalog, two)["members"]} == set(deferred)


def test_existing_topic_blocks_duplicate_promotion(tmp_path):
    config = replace(POLICY, centroid_min=0.995)
    source, catalog = seed(tmp_path, config=config)
    first = [sample(name, angle) for name, angle in zip("abc", (0, 1, 2), strict=True)]
    publish_documents(source, "first", *first)
    batch.run_batch(source, catalog, unit="first", corroboration=[proof(doc) for doc in first])
    next_docs = [sample(name, angle) for name, angle in zip("def", (12, 13, 14), strict=True)]
    publish_documents(source, "second", *first, *next_docs)
    result = batch.run_batch(source, catalog, unit="second", corroboration=[proof(doc) for doc in next_docs])
    assert (result["topics"], result["new_topics"], result["pending"]) == (1, 0, 3)
    assert {r["reason"] for r in read(catalog, result)["pending"]} == {"existing_topic_overlap"}


def test_centroid_revision_title_and_anchor_rights(tmp_path):
    source, catalog = seed(tmp_path)
    docs = [sample(name, angle) for name, angle in zip("abc", (0, 2, 4), strict=True)]
    publish_documents(source, "first", *docs)
    original = batch.run_batch(source, catalog, unit="first", corroboration=[proof(doc, title="First") for doc in docs])
    before = read(catalog, original)["topics"][0]
    updated = [docs[0], docs[1], sample("c", 6, "r2"), sample("d", 1)]
    publish_documents(source, "updated", *updated)
    key = enqueue(source, catalog, tmp_path / "queue")
    writer = AssignmentWriter(source, catalog, tmp_path / "stream")
    writer.publish(json.loads((tmp_path / "queue" / f"{key}.json").read_bytes()))
    result = batch.run_batch(source, catalog, unit="revision",
                             corroboration=[proof(doc, title="New title") for doc in updated])
    state = read(catalog, result)
    current = state["topics"][0]
    assert before["topic_id"] == current["topic_id"] and before["centroid"] != current["centroid"]
    assert current["representative_title"] == "New title"
    assert {m["document"]["revision_id"] for m in state["members"] if m["document"]["doc_id"] == "c"} == {"r2"}
    with locked_input(source) as view:
        assert current["vector_sum"] == pytest.approx(vector_sum(list(view.documents.values())), abs=1e-12)
    assert result["incremental_topics"] == 1

    anchor = current["anchor"]["doc_id"]
    revision = current["anchor"]["revision_id"]
    source.rights.replace(approved_rules(rule("revocation", doc_id=anchor, revision_id=revision, revoked=True)))
    publish_documents(source, "rights-change", *updated)
    with locked_input(source) as view:
        assert catalog.read_current(view, source.rights.load()) == (None, None)
    final = batch.run_batch(source, catalog, unit="revoked", corroboration=[proof(doc) for doc in updated])
    after = read(catalog, final)["topics"][0]
    assert after["topic_id"] == before["topic_id"]
    assert after["anchor"]["doc_id"] != anchor
    assert final["incremental_topics"] == 0
    assert all(member["document"]["doc_id"] != anchor for member in read(catalog, final)["members"])


def test_last_eligible_loss_disables_topic(tmp_path):
    source, catalog = seed(tmp_path)
    docs = [sample(name, angle) for name, angle in zip("abc", (0, 2, 4), strict=True)]
    publish_documents(source, "first", *docs)
    before = batch.run_batch(source, catalog, unit="first", corroboration=[proof(doc) for doc in docs])
    source.rights.replace(policy(rule(revoked=True)))
    publish_documents(source, "empty", *docs)
    after = batch.run_batch(source, catalog, unit="revocation")
    original, inactive = read(catalog, before)["topics"][0], read(catalog, after)["topics"][0]
    assert inactive["topic_id"] == original["topic_id"] and inactive["status"] == "inactive"
    assert inactive["anchor_vector"] is None and inactive["centroid"] is None and inactive["eligible_count"] == 0


def test_multi_topic_members_retired_from_each_topic(tmp_path):
    source, catalog = seed(tmp_path)
    left = [sample(name, angle) for name, angle in zip("abc", (0, 1, 2), strict=True)]
    right = [sample(name, angle) for name, angle in zip("def", (58, 59, 60), strict=True)]
    shared = sample("shared", 30)
    publish_documents(source, "two-topics", *left, *right)
    first = batch.run_batch(source, catalog, unit="first", corroboration=[proof(doc) for doc in left + right])
    assert first["topics"] == 2
    publish_documents(source, "shared", *left, *right, shared)
    key = enqueue(source, catalog, tmp_path / "queue")
    AssignmentWriter(source, catalog, tmp_path / "stream").publish(
        json.loads((tmp_path / "queue" / f"{key}.json").read_bytes())
    )
    result = batch.run_batch(source, catalog, unit="second", evidence=tmp_path / "stream")
    assert result["stream_verified"] == 1
    assert sum(m["document"]["doc_id"] == "shared" for m in read(catalog, result)["members"]) == 2
    publish_documents(source, "without-shared", *left, *right)
    third = batch.run_batch(source, catalog, unit="third")
    state = read(catalog, third)
    assert sorted(t["eligible_count"] for t in state["topics"]) == [3, 3]
    assert sum(c.get("doc_id") == "shared" and c.get("revision_id") is None for c in state["changes"]) == 2


def test_catalog_failure_competing_writer_and_restart(tmp_path, monkeypatch):
    source, catalog = seed(tmp_path)
    docs = [sample("a", 0), sample("b", 2), sample("c", 4)]
    publish_documents(source, "first", *docs)
    options = {"unit": "first", "corroboration": [proof(doc) for doc in docs]}
    first = batch.run_batch(source, catalog, **options)
    publish_documents(source, "second", *docs, sample("d", 3))
    before = catalog.pointer.read_bytes()
    with catalog.batch_writer(), pytest.raises(BlockingIOError):
        batch.run_batch(source, catalog, unit="competing")

    writer = topic_catalog.atomic_json

    def interrupt(path, data):
        if path.name == "current.json":
            raise OSError("injected before catalog pointer")
        writer(path, data)

    with monkeypatch.context() as fault:
        fault.setattr(topic_catalog, "atomic_json", interrupt)
        with pytest.raises(OSError, match="injected"):
            batch.run_batch(source, catalog, unit="second")
    assert catalog.pointer.read_bytes() == before
    restarted = TopicCatalog(tmp_path / "catalog", SPACE, POLICY)
    second = batch.run_batch(source, restarted, unit="second")
    assert len(list((catalog.root / "generations").glob("*.json"))) == 2
    assert read(catalog, first)["topics"][0]["topic_id"] == read(catalog, second)["topics"][0]["topic_id"]


def test_rights_change_before_catalog_commit(tmp_path, monkeypatch):
    source, catalog = seed(tmp_path)
    docs = [sample("a", 0), sample("b", 2), sample("c", 4)]
    publish_documents(source, "one", *docs)
    merge = batch.rebuild

    def changed(old, inputs, unit):
        result = merge(old, inputs, unit)
        source.rights.replace(policy(rule(revoked=True)))
        return result

    monkeypatch.setattr(batch, "rebuild", changed)
    with pytest.raises(ValueError, match="rights generation changed"):
        batch.run_batch(source, catalog, unit="one", corroboration=[proof(doc) for doc in docs])
    assert not catalog.pointer.exists()


def test_stale_catalog_evidence_is_revalidated(tmp_path):
    source, catalog = seed(tmp_path)
    docs = [sample("a", 0), sample("b", 2), sample("c", 4)]
    publish_documents(source, "seed", *docs)
    batch.run_batch(source, catalog, unit="seed", corroboration=[proof(doc) for doc in docs])
    publish_documents(source, "next", *docs, sample("d", 3))
    key = enqueue(source, catalog, tmp_path / "queue")
    directory = tmp_path / "stream"
    writer = AssignmentWriter(source, catalog, directory)
    old = writer.publish(json.loads((tmp_path / "queue" / f"{key}.json").read_bytes()))
    batch.run_batch(source, catalog, unit="intervening")
    assert old["catalog_generation"] != catalog.pointers()["current"]
    with locked_input(source) as view:
        assert batch.streaming_decisions(directory, view, catalog, catalog.pointers()["current"]) == {}


def test_catalog_never_falls_back_to_retired_members(tmp_path):
    source, catalog = seed(tmp_path)
    docs = [sample("a", 0), sample("b", 2), sample("c", 4)]
    publish_documents(source, "seed", *docs)
    first = batch.run_batch(source, catalog, unit="seed", corroboration=[proof(doc) for doc in docs])
    publish_documents(source, "after-retirement", *docs[:2])
    second = batch.run_batch(source, catalog, unit="second")
    catalog.path(second["generation"]).write_text("invalid")
    assert catalog.path(first["generation"]).is_file()
    with locked_input(source) as view:
        assert catalog.read_current(view, source.rights.load()) == (None, None)


def test_links_include_only_current_shared_event_revision(tmp_path):
    source, catalog = seed(tmp_path)
    docs = [sample("a", 0), sample("b", 2), sample("c", 4)]
    publish_documents(source, "input", *docs)
    event_policy = Policy(.8, .8, 24)
    observations = [Document(SPACE, row["doc_id"], row["revision_id"] if index == 0 else "old",
                             row["observed_at"], tuple(row["vector"]), place_id="site", actor_id="actor")
                    for index, row in enumerate(docs[:2])]
    event_data = catalog_json(rebuild_events(Catalog(SPACE, event_policy), observations))
    event_file = tmp_path / f"{digest(event_data)}.json"
    event_file.write_text(json.dumps(event_data))
    result = batch.run_batch(source, catalog, unit="events", events=event_file,
                             corroboration=[proof(doc) for doc in docs])
    links = read(catalog, result)["topic_events"]
    assert len(links) == 1 and links[0]["event_id"] == event_data["events"][0]["event_id"]
    assert [ref["doc_id"] for ref in links[0]["evidence"]] == ["a"]


def test_batch_spark_window_projection(tmp_path):
    pytest.importorskip("pyspark")
    from pyspark.sql import SparkSession

    source, catalog = seed(tmp_path)
    docs = [sample("a", 0), sample("b", 2), sample("c", 4)]
    old = {**sample("old", 3), "observed_at": "2026-11-01T00:00:00Z"}
    publish_documents(source, "input", *docs, old)
    spark = SparkSession.builder.appName("topic-batch-test").getOrCreate()
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    try:
        result = batch.run_batch(source, catalog, unit="spark", spark=spark,
                                 corroboration=[proof(doc) for doc in [*docs, old]])
    finally:
        spark.stop()
    assert (result["topics"], result["pending"]) == (1, 1)
    assert read(catalog, result)["pending"][0]["reason"] == "outside_discovery_window"
