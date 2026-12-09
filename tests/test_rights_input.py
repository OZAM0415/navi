import json
from datetime import UTC, datetime, timedelta

import pytest

from ai.contract import MODEL_ID, MODEL_REVISION, PREPROCESSING, make_item, model_for
from analysis.events import EmbeddingSpace, canonical, digest
from analysis.search_contract import checksum
from analysis.source_rights import RightsSnapshot, RightsStore
from jobs.batch import topic_input

BEFORE = datetime(2025, 1, 1, tzinfo=UTC)
AT = datetime(2026, 1, 1, tzinfo=UTC)
SPACE = EmbeddingSpace("mock", "fixture", "rev-1", "title-v1", "mock", 1024)
CUTOFF = "2026-12-01T00:00:00Z"


def rule(policy_id="base", **fields):
    return {
        "policy_id": policy_id, "source": "mock", "dataset": "mock", "evidence_ref": f"fixture/{policy_id}",
        "effective_from": BEFORE.isoformat(), "expires_at": None,
        "permissions": {"analyze": ["vector"], "persist_vector": ["vector"], "display_evidence": None},
        **fields,
    }


def policy(*rules):
    return {"schema_version": 1, "policies": list(rules)}


def row(doc="doc", revision="rev-1", **overrides):
    return {
        **vars(SPACE), "doc_id": doc, "revision_id": revision, "source": "mock", "is_mock": True, "status": "embedded",
        "source_record_id": doc, "collection_id": "fixture", "bronze_sha256": digest("bronze"),
        "observed_at": "2026-01-01T00:00:00Z", "embedding_key": digest([doc, revision]),
        "vector": [1.0] + [0.0] * 1023, **overrides,
    }


@pytest.mark.parametrize(("rules", "purpose", "fields", "reason"), [
    ([], "analyze", ("vector",), "purpose_unverified"),
    ([rule(expires_at=AT.isoformat())], "analyze", ("vector",), "expired_policy"),
    ([rule(revoked=True)], "analyze", ("vector",), "revoked"),
    ([rule()], "analyze", ("vector", "title"), "fields_denied"),
    ([rule()], "display_evidence", ("title",), "purpose_denied"),
    ([rule()], "embed", ("title",), "purpose_unverified"),
    ([rule(), rule("other")], "analyze", ("vector",), "conflicting_policy"),
    ([rule(), rule("exception", doc_id="doc", revision_id="rev-1", revoked=True)],
     "analyze", ("vector",), "revoked"),
    ([rule(), rule("exception", doc_id="doc", revision_id="rev-1", expires_at=AT.isoformat())],
     "analyze", ("vector",), "expired_policy"),
])
def test_blocked_policies(rules, purpose, fields, reason):
    decision = RightsSnapshot.parse(policy(*rules)).decide("mock", "mock", "doc", "rev-1", purpose, fields, at=AT)
    assert (decision.status != "allowed", decision.reason) == (True, reason)


def test_independent_grants_and_revision_exception():
    snapshot = RightsSnapshot.parse(policy(rule(), rule("old-revision", doc_id="doc", revision_id="rev-0", revoked=True)))
    access = snapshot.decide("mock", "mock", "doc", "rev-1", "analyze", ("vector",), at=AT)
    assert access.status == "allowed"
    assert access.policy_ids == ("base",)
    assert access.evidence_refs == ("fixture/base",)
    assert snapshot.decide("mock", "mock", "doc", "rev-1", "display_evidence", ("title",), at=AT).status == "denied"


@pytest.fixture
def input_store(tmp_path):
    rights = RightsStore(tmp_path / "rights.json")
    rights.replace(policy(rule()))
    return TopicInputsFixture(topic_input.TopicInputs(tmp_path / "outputs", rights, SPACE))


class TopicInputsFixture:
    def __init__(self, store):
        self.store = store

    def publish(self, marker, *rows):
        access = self.store.rights.load()
        members, vectors = topic_input.eligible_members(rows, SPACE, access, AT)
        return self.store.publish(digest(marker), CUTOFF, access, members, vectors)

    def rows(self, manifest, kind):
        file = self.store.root / "generations" / manifest["generation"] / f"{kind}.jsonl"
        return [json.loads(line) for line in file.read_bytes().splitlines()]

    def replace_rows(self, manifest, table, rows):
        folder = self.store.root / "generations" / manifest["generation"]
        path = folder / f"{table}.jsonl"
        path.write_bytes(b"".join(canonical(row) + b"\n" for row in rows))
        files = {**manifest["files"], table: checksum(path)}
        (folder / "manifest.json").write_bytes(canonical({**manifest, "files": files}))


def test_replay_revision_and_revocation(input_store):
    first = input_store.publish("silver-1", row())
    assert first == input_store.publish("silver-1", row())
    second = input_store.publish("silver-2", row(revision="rev-2"))
    assert second == input_store.publish("silver-2", row(revision="rev-2"))
    assert [(r["kind"], r["previous_revision_id"], r["revision_id"])
            for r in input_store.rows(second, "changes")] == [("revision_replaced", "rev-1", "rev-2")]
    input_store.store.rights.replace(policy(rule(revoked=True)))
    assert input_store.store.read_current() is None
    third = input_store.publish("silver-2", row(revision="rev-2"))
    assert third == input_store.publish("silver-2", row(revision="rev-2"))
    assert [(r["kind"], r["reason"]) for r in input_store.rows(third, "changes")] == [("removed", "revoked")]
    assert not input_store.rows(third, "vectors")
    assert input_store.store.read_current() == third


def test_reuses_only_valid_matching_vectors(input_store):
    previous = row("old", model_revision="other")
    other_mode = row("fixture-space", inference_mode="fixture")
    invalid = row("invalid", vector=[float("nan")] * 1024)
    blocked = row("blocked", revision="rev-2")
    input_store.store.rights.replace(policy(rule(), rule("blocked-revision", doc_id="blocked", revision_id="rev-2",
                                                        revoked=True)))
    valid = row("valid")
    result = input_store.publish("silver", previous, other_mode, invalid, blocked, valid)
    assert [m["doc_id"] for m in input_store.rows(result, "members")] == ["valid"]
    assert [m["vector"] for m in input_store.rows(result, "vectors")] == [valid["vector"]]


def test_real_inputs_only_publish_current_policy_news_vectors_for_the_pinned_space(tmp_path):
    space = EmbeddingSpace("real", MODEL_ID, MODEL_REVISION, PREPROCESSING, "cuda", 1024)
    rights = RightsStore(tmp_path / "rights.json")
    base = rule(dataset="real", source="policy-news")
    snapshot = rights.replace(policy(base))
    item = make_item(model_for("cuda"), "real", "d" * 64, "a" * 64, "합성 정책 제목")
    valid = row(item.doc_id, item.revision_id, **vars(space), source="policy-news", is_mock=False,
                embedding_key=item.embedding_key, embedding_source="policy-news")
    wrong_rows = [
        {**valid, "source": "foreign"}, {**valid, "is_mock": True}, {**valid, "dataset": "mock"},
        {**valid, "inference_mode": "cpu"}, {**valid, "embedding_source": "mock"},
        {**valid, "embedding_key": "8" * 64},
    ]
    store = topic_input.TopicInputs(tmp_path / "inputs", rights, space)
    assert topic_input.eligible_members(wrong_rows, space, snapshot, AT) == ([], [])
    members, vectors = topic_input.eligible_members([valid], space, snapshot, AT)
    assert [(m["dataset"], m["source"], m["revision_id"]) for m in members] == [
        ("real", "policy-news", item.revision_id),
    ]
    publication = store.publish(digest("preview"), CUTOFF, snapshot, members, vectors)
    assert store.read_current() == publication
    assert store.root.is_relative_to(tmp_path / "inputs" / "v1" / "real")
    delta = json.loads((store.root / "generations" / publication["generation"] / "changes.jsonl").read_bytes())
    assert delta["dataset"] == "real"
    with pytest.raises(ValueError, match="pinned BGE-M3"):
        topic_input.TopicInputs(tmp_path / "inputs", rights, EmbeddingSpace(**{**vars(space), "inference_mode": "cpu"}))

    snapshot = rights.replace(policy(base, rule("revoke", dataset="real", source="policy-news", doc_id=item.doc_id,
                                                revision_id=item.revision_id, revoked=True)))
    assert store.read_current() is None
    assert topic_input.eligible_members([valid], space, snapshot, AT) == ([], [])


def test_interrupted_stage_preserves_prior_generation(input_store, monkeypatch):
    first = input_store.publish("silver-1", row())
    actual = topic_input.write_rows

    def interrupted(file, rows):
        result = actual(file, rows)
        if file.name == "vectors.jsonl":
            raise OSError("injected staging failure")
        return result

    with monkeypatch.context() as fault:
        fault.setattr(topic_input, "write_rows", interrupted)
        with pytest.raises(OSError, match="injected"):
            input_store.publish("silver-2", row(revision="rev-2"))
    assert input_store.store.read_current() == first
    second = input_store.publish("silver-2", row(revision="rev-2"))
    assert len(input_store.rows(second, "changes")) == 1


def test_rights_change_during_stage_preserves_pointer_but_blocks_read(input_store, monkeypatch):
    first = input_store.publish("silver-1", row())
    actual = topic_input.write_rows

    def changed(file, rows):
        checksum = actual(file, rows)
        if file.name == "changes.jsonl":
            input_store.store.rights.replace(policy(rule(revoked=True)))
        return checksum

    with monkeypatch.context() as fault:
        fault.setattr(topic_input, "write_rows", changed)
        with pytest.raises(ValueError, match="rights generation changed"):
            input_store.publish("silver-2", row(revision="rev-2"))
    assert json.loads(input_store.store.pointer.read_bytes())["current"] == first["generation"]
    assert input_store.store.read_current() is None


def test_fallback_revalidates_previous_rights(input_store):
    first = input_store.publish("silver-1", row())
    second = input_store.publish("silver-2", row(), row("new"))
    path = input_store.store.root / "generations" / second["generation"] / "vectors.jsonl"
    path.write_text("broken")
    assert input_store.store.read_current() == first
    input_store.store.rights.replace(policy(rule(revoked=True)))
    assert input_store.store.read_current() is None


def test_fallback_cannot_resurrect_previous_revision(input_store):
    input_store.publish("silver-1", row())
    second = input_store.publish("silver-2", row(revision="rev-2"))
    (input_store.store.root / "generations" / second["generation"] / "vectors.jsonl").write_text("broken")
    assert input_store.store.read_current() is None


@pytest.mark.parametrize("table", ["members", "vectors", "changes"])
@pytest.mark.parametrize("value", [None, [], "row", 1], ids=["null", "array", "string", "number"])
def test_topic_input_jsonl_requires_object_rows(input_store, table, value):
    manifest = input_store.publish("silver", row())
    rows = input_store.rows(manifest, table)
    input_store.replace_rows(manifest, table, [*rows, value])

    with pytest.raises(ValueError, match=rf"{table}\.jsonl row 2 must be an object"):
        input_store.store._read(manifest["generation"])
    assert input_store.store.read_current() is None


@pytest.mark.parametrize(("table", "field"), [
    ("members", "decisions"), ("vectors", "vector"), ("changes", "change_id"), ("changes", "previous_revision_id"),
    ("changes", "reason"), ("changes", "decision_id"),
])
def test_topic_input_jsonl_requires_fields(input_store, table, field):
    manifest = input_store.publish("silver-1", row())
    if field in {"reason", "decision_id"}:
        manifest = input_store.publish("silver-2")
    original, = input_store.rows(manifest, table)
    input_store.replace_rows(manifest, table, [{key: value for key, value in original.items() if key != field}])

    with pytest.raises(ValueError, match=rf"{table}\.jsonl row 1 is missing required fields: {field}"):
        input_store.store._read(manifest["generation"])


@pytest.mark.parametrize("add_only", [True, False], ids=["safe-previous", "replaced-revision"])
def test_invalid_topic_input_jsonl_keeps_existing_fallback_rules(input_store, add_only):
    first = input_store.publish("silver-1", row())
    rows = [row(), row("new")] if add_only else [row(revision="rev-2")]
    second = input_store.publish("silver-2", *rows)
    store = input_store.store
    pointer = store.pointer.read_bytes()
    assert store._read(second["generation"]) == (second, input_store.rows(second, "members"))

    input_store.replace_rows(second, "changes", [None])

    assert store.read_current() == (first if add_only else None)
    assert store._read(first["generation"])[0] == first
    assert store.pointer.read_bytes() == pointer
    store.rights.replace(policy(rule(revoked=True)))
    assert store.read_current() is None


def test_serving_rejects_malformed_topic_input_for_new_and_pinned_views(input_store, tmp_path):
    from api.topic_serving import TopicServingRepository
    from tests.test_topic_serving_store import identity, put
    from tests.topic_serving_verify import FixtureAuthority

    source = input_store.store
    manifest = input_store.publish("silver", row())

    class TopicInputAuthority(FixtureAuthority):
        def pinned(self, parent):
            _, members = source._read(manifest["generation"])
            return [], members, {}

    serving = put(tmp_path)
    repo = TopicServingRepository(tmp_path, TopicInputAuthority(tmp_path, identity()))
    view = repo.open_active()
    assert view.overview()["status"] == "ready"
    pointer = (tmp_path / "current.json").read_bytes()
    input_store.replace_rows(manifest, "changes", [None])

    assert repo.open_active(allow_fallback=True) is None
    assert repo.open_exact(serving["generation"], publication=serving["publication"]) is None
    assert view.overview() == {
        "status": "unavailable", "serving_generation": serving["generation"],
        "serving_publication": serving["publication"],
    }
    assert (tmp_path / "current.json").read_bytes() == pointer


@pytest.mark.parametrize("add_only", [True, False], ids=["safe-previous", "replaced-revision"])
def test_topic_input_manifest_files_must_be_a_checksum_map(input_store, add_only):
    first = input_store.publish("silver-1", row())
    rows = [row(), row("new")] if add_only else [row(revision="rev-2")]
    second = input_store.publish("silver-2", *rows)
    store = input_store.store
    generation = second["generation"]
    manifest_path = store.root / "generations" / generation / "manifest.json"
    pointer = store.pointer.read_bytes()
    assert store._read(generation) == (second, input_store.rows(second, "members"))
    assert store.read_current() == second

    manifest_path.write_text(json.dumps({**second, "files": list(second["files"])}))

    with pytest.raises(ValueError, match="Invalid Topic input manifest"):
        store._read(generation)
    assert store.read_current() == (first if add_only else None)
    assert store.pointer.read_bytes() == pointer


@pytest.mark.parametrize("invalid", [
    {"schema_version": True}, {"schema_version": 1.0}, {"schema_version": "1"},
    {"identity": []}, {"files": {"members": 1, "vectors": "z" * 64, "changes": None}},
    {"files": {"members": "z" * 64, "vectors": "a" * 64, "changes": "a" * 64}},
    {"files": {"members": "a" * 64, "vectors": "a" * 64}},
], ids=["bool-version", "float-version", "string-version", "array-identity", "non-string-checksum",
        "nonhex-checksum", "missing-table"])
def test_topic_input_manifest_rejects_invalid_field_values(input_store, invalid):
    manifest = input_store.publish("silver", row())
    generation = manifest["generation"]
    store = input_store.store
    path = store.root / "generations" / generation / "manifest.json"
    path.write_text(json.dumps({**manifest, **invalid}))
    with pytest.raises(ValueError, match="Invalid Topic input manifest"):
        store._read(generation)


@pytest.mark.parametrize("invalid", ["[]", "null", "{}"])
def test_topic_input_manifest_requires_an_object_with_required_fields(input_store, invalid):
    manifest = input_store.publish("silver", row())
    generation = manifest["generation"]
    store = input_store.store
    path = store.root / "generations" / generation / "manifest.json"
    path.write_text(invalid)
    with pytest.raises(ValueError, match="Invalid Topic input manifest"):
        store._read(generation)


@pytest.mark.parametrize("field", ["schema_version", "members"])
def test_topic_input_manifest_rejects_duplicate_keys(input_store, field):
    manifest = input_store.publish("silver", row())
    generation = manifest["generation"]
    store = input_store.store
    path = store.root / "generations" / generation / "manifest.json"
    key = f'"{field}":'
    path.write_text(json.dumps(manifest).replace(key, f"{key} null, {key}", 1))
    with pytest.raises(ValueError, match="Invalid Topic input manifest"):
        store._read(generation)


@pytest.mark.parametrize("invalid", [
    {"space": []}, {"space": {**vars(SPACE), "dimension": 1024.0}},
    {"silver_snapshot": "z" * 64}, {"silver_as_of": []}, {"silver_as_of": "2026-12-01"},
    {"rights_generation": 7}, {"parent": []}, {"members_sha256": None},
], ids=["array-space", "float-dimension", "nonhex-silver", "array-cutoff", "naive-cutoff", "int-rights",
        "array-parent", "null-row-hash"])
def test_topic_input_manifest_rejects_invalid_identity_even_with_matching_generation(input_store, invalid):
    manifest = input_store.publish("silver")
    generations = input_store.store.root / "generations"
    identity = {**manifest["identity"], **invalid}
    generation = digest(identity)
    folder = generations / generation
    (generations / manifest["generation"]).rename(folder)
    (folder / "manifest.json").write_text(json.dumps({**manifest, "generation": generation, "identity": identity}))
    with pytest.raises(ValueError, match="Invalid Topic input manifest"):
        input_store.store._read(generation)


def test_expiration_blocks_existing_generation_without_policy_file_change(input_store, monkeypatch):
    class Clock(datetime):
        instant = AT

        @classmethod
        def now(cls, tz=None):
            return cls.instant.astimezone(tz)

    monkeypatch.setattr(topic_input, "datetime", Clock)
    rights = input_store.store.rights
    issued = rights.replace(policy(rule(expires_at=(AT + timedelta(hours=1)).isoformat())))
    first = input_store.publish("silver-1", row())
    assert input_store.store.read_current() == first
    Clock.instant += timedelta(hours=1)
    assert rights.load().generation == issued.generation
    assert input_store.store.read_current() is None


def test_retry_after_completed_files_but_before_pointer_update(input_store, monkeypatch):
    first = input_store.publish("silver-1", row())
    writer = topic_input.atomic_json

    def fail_pointer(path, data):
        if path == input_store.store.pointer:
            raise OSError("injected pointer failure")
        writer(path, data)

    with monkeypatch.context() as fault:
        fault.setattr(topic_input, "atomic_json", fail_pointer)
        with pytest.raises(OSError, match="pointer failure"):
            input_store.publish("silver-2", row(revision="rev-2"))
    assert input_store.store.read_current() == first
    complete = {path.name for path in (input_store.store.root / "generations").iterdir()}
    next_generation = input_store.publish("silver-2", row(revision="rev-2"))
    assert complete == {first["generation"], next_generation["generation"]}
    assert [change["kind"] for change in input_store.rows(next_generation, "changes")] == ["revision_replaced"]
