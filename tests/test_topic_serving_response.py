from contextlib import contextmanager, nullcontext
from copy import deepcopy

import pytest

import api.topic_serving as serving
from analysis.source_rights import RightsSnapshot
from analysis.topic_serving_store import binding, publish, stage_table, tables_for
from tests.test_topic_serving_store import identity, put
from tests.topic_serving_verify import FixtureAuthority


DOC_KEY = {"dataset": "mock", "source": "mock", "doc_id": "doc", "revision_id": "rev-1"}
OTHER_KEY = {**DOC_KEY, "doc_id": "other"}
DISPLAY = ["title", "canonical_url", "source", "doc_id", "revision_id"]
PERMISSIONS = {"display_evidence": DISPLAY, "persist_metadata": DISPLAY, "index_search": ["vector"]}


def rights(*exceptions):
    base = {"dataset": "mock", "source": "mock", "policy_id": "fixture", "evidence_ref": "fixture",
            "effective_from": "2025-01-01T00:00:00Z", "expires_at": None, "permissions": PERMISSIONS}
    return RightsSnapshot.parse({"schema_version": 1, "policies": [base, *({**base, **row} for row in exceptions)]})


class ResponseAuthority(FixtureAuthority):
    industry_available = True
    common_available = True

    @contextmanager
    def guard(self, generation, parent, *, active):
        with super().guard(generation, parent, active=active) as snapshot:
            if not self.common_available:
                raise PermissionError("Common inputs are ineligible")
            yield snapshot

    def industry(self, generation, parent, exact):
        if self.industry_available:
            return {"generation": exact}, self.path
        raise ValueError("Industry artifact is unavailable")

    def search(self, generation, parent, publication):
        return {"publication": publication}, self.path


@pytest.fixture
def repository(tmp_path, monkeypatch):
    features = {"industry": binding("ready", {"generation": "b" * 64}),
                "search": binding("ready", {"publication": "c" * 64})}
    documents = [{**key, "title": key["doc_id"], "canonical_url": f"https://example.invalid/{key['doc_id']}"}
                 for key in (DOC_KEY, OTHER_KEY)]
    rows = {
        "topics": [{"topic_id": "t"}],
        "documents": documents,
        "topic_events": [{"topic_id": "t", "event_generation": "g", "event_id": "event",
                          "evidence": [DOC_KEY, OTHER_KEY]}],
        "topic_industry_evidence": [{**key, "topic_id": "t", "industry_code": "i", "embedding_key": "private"}
                                    for key in (DOC_KEY, OTHER_KEY)],
    }

    def write(stage):
        return {table: stage_table(stage, table, iter(rows.get(table, ()))) for table in tables_for(features)}

    authority = ResponseAuthority(tmp_path, identity())
    authority.rights = rights()
    publish(tmp_path, identity(), features, write, lambda _: nullcontext())

    def search(view, space, target, vector, k, *, sources=None, topic_id=None):
        return {"status": "ready", "target": target, "serving_generation": view.generation,
                "serving_publication": view.publication,
                "matches": [{"rank": 1, "score": 0.75, "key": ("mock", "mock", "doc"),
                             "reference": deepcopy(documents[0])}]}

    def validate_search(folder, parent, snapshot, members):
        if snapshot.decide(*OTHER_KEY.values(), "index_search", ("vector",),
                           at=serving.datetime.now(serving.UTC)).status != "allowed":
            raise PermissionError("Search contributor is ineligible")

    monkeypatch.setattr(serving.TopicServingView, "search", search)
    monkeypatch.setattr(serving.LoadedGeneration, "indexes", lambda *_: None)
    monkeypatch.setattr(serving, "validate_search_rights", validate_search)
    return serving.TopicServingRepository(tmp_path, authority)


@pytest.mark.parametrize(("purpose", "field"), [
    ("display_evidence", "title"), ("display_evidence", "canonical_url"), ("persist_metadata", "title"),
])
def test_final_response_rechecks_exact_document_fields_and_evidence(repository, purpose, field):
    view = repository.open_active()
    parts = {"docs": view.read_part("documents"), "events": view.read_part("topic_events"),
             "evidence": view.read_part("topic_industry_evidence"), "hits": view.search_part(None, "documents", None, 1)}
    baseline = view.finalize_response(parts)
    assert len(baseline["parts"]["evidence"]["rows"]) == 2
    permissions = {**PERMISSIONS, purpose: [key for key in DISPLAY if key != field]}
    permissions["display_evidence"] = [key for key in permissions["display_evidence"] if key != "revision_id"]
    repository.authority.rights = rights(
        {**DOC_KEY, "policy_id": "restriction", "permissions": permissions},
        {**OTHER_KEY, "revision_id": "rev-0", "policy_id": "other-revision", "permissions": {}},
    )

    final = view.finalize_response(parts)
    assert final["status"] == "ready"
    assert final["features"] == {"industry": "ready", "search": "ready"}
    visible = final["parts"]
    assert visible["docs"]["rows"] == [{**baseline["parts"]["docs"]["rows"][0], field: None},
                                      baseline["parts"]["docs"]["rows"][1]]
    hit, = visible["hits"]["matches"]
    assert hit == {**baseline["parts"]["hits"]["matches"][0], "reference": visible["docs"]["rows"][0]}
    evidence, = visible["evidence"]["rows"]
    assert evidence["doc_id"] == "other" and "embedding_key" not in evidence
    assert visible["events"]["rows"][0]["evidence"] == [OTHER_KEY]

    captured_with_restriction = view.read_part("documents")
    repository.authority.rights = rights()
    assert view.finalize_response({"docs": captured_with_restriction})["parts"]["docs"]["rows"][0][field] is None
    assert view.finalize_response(parts) == baseline


@pytest.mark.parametrize("deny_both", [False, True])
def test_topic_event_read_filters_exact_evidence_and_preserves_link(repository, deny_both):
    view = repository.open_active()
    permissions = {**PERMISSIONS, "display_evidence": ["source", "doc_id"]}
    other_revision = OTHER_KEY["revision_id"] if deny_both else "rev-0"
    repository.authority.rights = rights(
        {**DOC_KEY, "policy_id": "deny-doc-revision", "permissions": permissions},
        {**OTHER_KEY, "revision_id": other_revision, "policy_id": "deny-other-revision",
         "permissions": permissions},
    )

    result = view.read("topic_events", topic_id="t")

    assert result["status"] == "ready"
    assert result["event_links_status"] == "linked"
    assert result["rows"] == [{"topic_id": "t", "event_generation": "g", "event_id": "event",
                               "evidence": [] if deny_both else [OTHER_KEY]}]


def test_topic_event_capture_keeps_initial_evidence_when_rights_change(repository):
    view = repository.open_active()
    repository.authority.rights = rights(
        {**DOC_KEY, "policy_id": "deny-doc-display", "permissions": {**PERMISSIONS, "display_evidence": None}},
    )
    parts = {"events": view.read_part("topic_events")}
    repository.authority.rights = rights()

    checked = view.finalize_response(parts)

    assert checked["status"] == "ready"
    assert (checked["serving_generation"], checked["serving_publication"]) == (view.generation, view.publication)
    assert checked["parts"]["events"]["rows"][0]["evidence"] == [OTHER_KEY]
    new_view = repository.open_active()
    assert (new_view.generation, new_view.publication) == (view.generation, view.publication)
    fresh = new_view.finalize_response({"events": new_view.read_part("topic_events")})
    assert fresh["parts"]["events"]["rows"][0]["evidence"] == [DOC_KEY, OTHER_KEY]


@pytest.mark.parametrize("lost", ["industry", "search"])
def test_final_response_omits_only_lost_feature(repository, lost):
    view = repository.open_active()
    parts = {"core": view.overview_part(), "industry": view.read_part("topic_industry_evidence"),
             "search": view.search_part(None, "documents", None, 1)}
    if lost == "industry":
        repository.authority.industry_available = False
    else:
        repository.authority.rights = rights({**OTHER_KEY, "policy_id": "search-only",
                                              "permissions": {**PERMISSIONS, "index_search": None}})

    final = view.finalize_response(parts)
    kept = "search" if lost == "industry" else "industry"
    assert final["status"] == "ready"
    assert set(final["parts"]) == {"core", kept}
    assert "features" not in final["parts"]["core"]
    assert final["features"] == {lost: "corrupt" if lost == "industry" else "unavailable", kept: "ready"}


def test_final_response_validates_only_used_features_and_keeps_ready_empty(repository):
    view = repository.open_active()
    empty = view.read_part("topic_industry_evidence", topic_id="unknown")
    core = view.overview_part()
    view.search_part(None, "documents", None, 1)
    repository.authority.search = lambda *args: pytest.fail("Unused search validated")
    final = view.finalize_response({"core": core, "empty": empty})
    assert final["features"] == {"industry": "ready"}
    assert final["parts"]["empty"]["rows"] == []


def test_final_response_uses_last_guard_snapshot(repository, monkeypatch):
    view = repository.open_active()
    parts = {"docs": view.read_part("documents")}
    authority = repository.authority
    snapshots = iter([authority.rights, rights({**DOC_KEY, "policy_id": "new-display",
                                                "permissions": {**PERMISSIONS, "display_evidence": None}})])
    previous = authority.guard

    @contextmanager
    def changing_rights(generation, parent, *, active):
        with previous(generation, parent, active=active):
            yield next(snapshots)

    monkeypatch.setattr(authority, "guard", changing_rights)
    rows = view.finalize_response(parts)["parts"]["docs"]["rows"]
    assert [row["title"] for row in rows] == [None, "other"]


def test_final_response_does_not_add_feature_payload_after_recovery(repository):
    view = repository.open_active()
    repository.authority.industry_available = False
    parts = {"core": view.overview_part(), "failed": view.read_part("topic_industry_evidence")}
    repository.authority.industry_available = True
    result = view.finalize_response(parts)
    assert result["features"] == {"industry": "corrupt"}
    assert set(result["parts"]) == {"core"}


@pytest.mark.parametrize("changed", ["g01", "rights", "initial-common"])
def test_final_response_blocks_every_part_on_common_failure(repository, changed):
    view = repository.open_active()
    parts = {"core": view.overview_part()}
    if changed == "g01":
        repository.authority.head = "d" * 64
    elif changed == "rights":
        repository.authority.common_available = False
    else:
        repository.authority.common_available = False
        parts["industry"] = view.read_part("topic_industry_evidence")
        repository.authority.common_available = True

    assert view.finalize_response(parts) == {"status": "unavailable", "serving_generation": view.generation,
                                              "serving_publication": view.publication}


def test_final_response_requires_same_view_and_keeps_same_parent_pin(repository):
    view = repository.open_active()
    separately_opened = repository.open_exact(view.generation, publication=view.publication)
    with pytest.raises(ValueError, match="same Topic Serving view"):
        view.finalize_response({"wrong-view": separately_opened.overview_part()})

    parts = {"original": view.overview_part()}
    newer = put(repository.root, "new")
    assert repository.open_active().generation == newer["generation"]
    final = view.finalize_response(parts)
    assert final["serving_generation"] == view.generation
    assert final["parts"]["original"]["topics"][0]["topic_id"] == "t"
