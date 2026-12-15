"""Exercise the Topic read boundary through the public HTTP routes."""

from dataclasses import asdict
import json
from urllib.parse import urlencode

import pytest

from api.app import Settings, create_app
from api.tests.http_runtime import request, running
from api.tests.topic_fixture import DOC_A, PERMISSIONS, core_rows, display_rights, topic_fixture
from api.topic_serving import TopicServingView

TOPICS = "/api/v1/topics"


def expected(fixture, **extra):
    return "?" + urlencode({"serving_generation": fixture.generation, **(
        {"serving_publication": fixture.publication} if fixture.publication else {}
    ), **extra})


@pytest.fixture
def active(tmp_path):
    fixture = topic_fixture(tmp_path / "topic")
    with running(create_app(Settings(tmp_path / "event"), topic_repository=fixture.repository)) as base:
        yield base, fixture


def get(base, path, status=200, error=None):
    actual, body, headers = request(base, TOPICS + path)
    assert actual == status, (path, body)
    assert headers["Cache-Control"] == "no-store"
    if error is not None:
        assert body == {"error": {"code": error}}
    return body


def test_read_routes_join_and_allowlist(active):
    base, fixture = active
    overview = get(base, "?limit=1")
    assert overview["serving_generation"] == fixture.generation
    assert overview["serving_publication"] == fixture.publication
    assert overview["dataset"] == "mock" and overview["stale"] is False and overview["features"] == {}
    assert overview["data"]["items"][0]["topic_id"] == "topic-a"

    suffix = expected(fixture)
    detail = get(base, "/topic-a" + suffix)
    assert detail["data"]["topic_id"] == "topic-a" and "title" not in detail["data"]
    assert detail["data"]["event_links_status"] == "linked"
    assert detail["features"]["industry"]["state"] == "ready"
    assert len(detail["features"]["industry"]["generation"]) == 64
    assert "search" not in detail["features"]

    documents = get(base, "/topic-a/documents" + suffix)["data"]
    assert documents["total"] == 2
    assert {row["doc_id"] for row in documents["items"]} == {"doc-a", "doc-b"}
    assert all(set(row) == {"source", "doc_id", "revision_id", "title", "canonical_url"} for row in documents["items"])
    linked = get(base, "/topic-a/events" + suffix)["data"]
    assert linked["event_links_status"] == "linked" and linked["total"] == 1
    event, = linked["items"]
    assert event["event_id"] == "event-a" and len(event["event_generation"]) == 64
    assert all(set(row) == {"source", "doc_id", "revision_id"} for row in event["evidence"])


def test_filters_keep_null_zero_and_empty_status(active):
    base, _ = active
    timeline = get(base, "/topic-a/timeline")["data"]
    assert timeline["total"] >= 1
    first = timeline["items"][0]
    unknown, = (row for row in first["publishers"] if row["publisher_id"] is None)
    assert unknown["publisher_document_count"] is None and unknown["publisher_relative_rate"] is None
    assert first["observed_document_count"] == 0 and first["document_count"] is None
    assert [row["source_document_count"] for row in first["sources"]] == [0, None]
    absent_source = get(base, "/topic-a/timeline?source=missing")["data"]["items"][0]
    assert absent_source == {**first, "sources": []}
    assert get(base, "/topic-a/timeline?start=2000-01-01T00:00:00Z&end=2001-01-01T00:00:00Z")["data"]["total"] == 0
    get(base, "/topic-a/timeline?start=2020-02-01T00:00:00Z&end=2020-01-01T00:00:00Z", 422, "invalid_time_range")
    get(base, "/topic-a/timeline?start=2020-01-01", 422, "invalid_request")
    get(base, "/topic-a/timeline?start=1", 422, "invalid_request")
    assert get(base, "?source=missing")["data"]["total"] == 0
    assert get(base, "?industry_code=missing")["data"]["total"] == 0
    assert get(base, "?industry_code=A")["data"]["items"][0]["topic_id"] == "topic-a"
    assert get(base, "/topic-c")["data"]["latest_window"] is None
    get(base, "/missing", 404, "topic_not_found")


@pytest.mark.parametrize("version", [1, 2])
def test_publication_paging(version, tmp_path):
    fixture = topic_fixture(tmp_path / "topic", version=version)
    with running(create_app(Settings(tmp_path / "event"), topic_repository=fixture.repository)) as base:
        first = get(base, "?limit=1")
        assert first["serving_publication"] == fixture.publication
        page2 = get(base, expected(fixture, offset=1, limit=1))
        assert page2["data"]["offset"] == 1 and page2["data"]["total"] == first["data"]["total"]
        assert page2["data"]["items"] != first["data"]["items"]
        for query in ("?offset=1", "?limit=101", "?offset=-1", "?serving_generation=wrong",
                      "?serving_publication=" + ("a" * 64 + "-" + "b" * 32),
                      "?serving_generation=" + "a" * 64 + "&serving_publication=" + "c" * 64 + "-" + "b" * 32):
            get(base, query, 422, "invalid_request")
        get(base, "?serving_generation=" + "a" * 64, 409, "topic_snapshot_changed")
        if version == 2:
            get(base, "?serving_generation=" + fixture.generation, 409, "topic_snapshot_changed")
            get(base, "?serving_generation=" + fixture.generation + "&serving_publication=" +
                fixture.generation + "-" + "a" * 32, 409, "topic_snapshot_changed")


def test_optional_industry_and_common_failure_precedence(active):
    base, fixture = active
    fixture.authority.industry_available = False
    detail = get(base, "/topic-a")
    assert detail["data"]["industry"] is None
    assert detail["features"]["industry"]["state"] != "ready"
    assert "generation" not in detail["features"]["industry"]
    get(base, "/topic-a/industries", 503, "industry_not_ready")
    get(base, "?industry_code=A", 503, "industry_not_ready")
    get(base, "", 200)
    get(base, "/missing/industries", 404, "topic_not_found")
    fixture.authority.common_available = False
    get(base, "?serving_generation=" + "f" * 64, 503, "topic_serving_not_ready")


def test_rights_change_between_capture_and_finalization(active, monkeypatch):
    from api.tests.topic_fixture import display_rights

    base, fixture = active
    original = TopicServingView.finalize_response
    opened = []
    open_active = fixture.repository.open_active

    def track(*args, **kwargs):
        view = open_active(*args, **kwargs)
        opened.append(view)
        return view

    def deny_display(view, parts):
        assert view is opened[-1]
        fixture.authority.rights = display_rights(display=False)
        return original(view, parts)

    monkeypatch.setattr(fixture.repository, "open_active", track)
    monkeypatch.setattr(TopicServingView, "finalize_response", deny_display)
    docs = get(base, "/topic-a/documents")["data"]["items"]
    assert len(opened) == 1 and all(row["title"] is None and row["canonical_url"] is None for row in docs)
    fixture.authority.rights = display_rights()
    events = get(base, "/topic-a/events")["data"]["items"]
    assert len(opened) == 2 and events[0]["evidence"] == []
    fixture.authority.rights = display_rights()
    graph = get(base, "/topic-a/industries")["data"]
    assert len(opened) == 3 and graph["mappings"][0]["evidence"] == []

    def restore_display(view, parts):
        fixture.authority.rights = display_rights()
        return original(view, parts)

    fixture.authority.rights = display_rights(display=False)
    monkeypatch.setattr(TopicServingView, "finalize_response", restore_display)
    captured = get(base, "/topic-a/events")["data"]["items"]
    assert captured[0]["evidence"] == []
    fresh = get(base, "/topic-a/events")["data"]["items"]
    assert len(fresh[0]["evidence"]) == 2


def test_v2_page_restart_after_same_generation_recovery(active):
    base, fixture = active
    original = get(base, "?limit=1")
    old_ref = expected(fixture, limit=1, offset=1)
    table = fixture.folder / "topic_industry_nodes.jsonl"
    assert table.is_file()
    table.write_bytes(b"corrupt")
    replacement = fixture.republish()
    assert replacement.generation == original["serving_generation"]
    assert replacement.publication != original["serving_publication"]
    get(base, old_ref, 409, "topic_snapshot_changed")
    fresh = get(base, "?limit=1")
    assert fresh["serving_generation"] == original["serving_generation"]
    assert fresh["serving_publication"] == replacement.publication
    assert fresh["data"] == original["data"]


def test_graph_limits_and_reference_closure(active):
    base, _ = active
    graph = get(base, "/topic-a/industries?max_hops=2&node_limit=2&edge_limit=1&path_limit=1")["data"]
    assert graph["truncated"] and graph["total_nodes"] > len(graph["nodes"])
    nodes = {row["industry_code"] for row in graph["nodes"]}
    edges = {row["id"]: row for row in graph["edges"]}
    assert all(row["supplier_code"] in nodes and row["using_code"] in nodes for row in edges.values())
    for path in graph["paths"]:
        assert [(edges[edge]["supplier_code"], edges[edge]["using_code"]) for edge in path["edge_ids"]] == list(
            zip(path["path_codes"], path["path_codes"][1:])
        )
    get(base, "/topic-a/industries?max_hops=3", 422, "invalid_request")


def test_unconfigured_keeps_event_and_availability_separate(tmp_path):
    with running(create_app(Settings(tmp_path))) as base:
        get(base, "", 503, "topic_serving_not_ready")
        assert request(base, "/health")[0] == 200
        assert request(base, "/ready")[1]["data_state"] == "unavailable"


@pytest.mark.parametrize("version", [1, 2])
def test_article_list_paginates_all_published_documents(version, tmp_path):
    fixture = topic_fixture(tmp_path / "topic", version=version)
    with running(create_app(Settings(tmp_path / "event"), topic_repository=fixture.repository)) as base:
        first = get(base, "/documents?limit=1")
        assert first["dataset"] == "mock" and first["features"] == {} and not first["stale"]
        assert first["serving_publication"] == fixture.publication
        page = first["data"]
        seen = list(page["items"])
        for offset in range(1, page["total"]):
            response = get(base, "/documents" + expected(fixture, limit=1, offset=offset))
            assert response["data"]["total"] == page["total"] == 3
            assert response["data"]["offset"] == offset
            assert (response["serving_generation"], response["serving_publication"]) == (
                first["serving_generation"], first["serving_publication"],
            )
            seen.extend(response["data"]["items"])
        fields = ("source", "doc_id", "revision_id", "title", "canonical_url")
        assert seen == [
            {field: row[field] for field in fields}
            for row in sorted(fixture.rows["documents"], key=lambda row: (row["source"], row["doc_id"]))
        ]
        assert {"doc-a", "doc-b", "doc-c"} == {row["doc_id"] for row in seen}
        get(base, "/documents?offset=1", 422, "invalid_request")


def test_article_list_distinguishes_empty_no_topics_and_unavailable(tmp_path):
    fixture = topic_fixture(tmp_path / "topic", empty=True, industry=False)
    with running(create_app(Settings(tmp_path / "event"), topic_repository=fixture.repository)) as base:
        empty = get(base, "/documents")["data"]
        assert empty == {"items": [], "limit": 20, "offset": 0, "total": 0}
        fixture.rows["documents"] = core_rows(event_links=False)["documents"]
        fixture.republish()
        assert get(base, "")["data"]["total"] == 0
        assert get(base, "/documents")["data"]["total"] == 3
        fixture.authority.common_available = False
        get(base, "/documents", 503, "topic_serving_not_ready")


def test_article_list_respects_current_field_and_revision_rights(active, monkeypatch):
    base, fixture = active
    blocked_link = "https://synthetic-user:example-password@example.invalid/doc-b"
    fixture.rows["documents"][1]["canonical_url"] = blocked_link
    fixture.republish()
    original = TopicServingView.finalize_response

    def restrict_title(view, parts):
        fixture.authority.rights = display_rights({
            **DOC_A, "policy_id": "r01a-doc-a", "permissions": {**PERMISSIONS, "display_evidence": ["canonical_url"]},
        })
        return original(view, parts)

    monkeypatch.setattr(TopicServingView, "finalize_response", restrict_title)
    articles = {row["doc_id"]: row for row in get(base, "/documents")["data"]["items"]}
    assert articles["doc-a"]["revision_id"] == DOC_A["revision_id"]
    assert articles["doc-a"]["title"] is None
    assert articles["doc-a"]["canonical_url"] == "https://example.invalid/doc-a"
    assert articles["doc-b"]["title"] == "Synthetic doc-b"
    assert articles["doc-b"]["canonical_url"] is None


def test_article_list_rejects_page_for_previous_physical_publication(active):
    base, fixture = active
    first = get(base, "/documents?limit=1")
    previous_page = expected(fixture, limit=1, offset=1)
    (fixture.folder / "documents.jsonl").write_bytes(b"damaged synthetic publication")
    fixture.republish()
    assert fixture.generation == first["serving_generation"]
    assert fixture.publication != first["serving_publication"]
    get(base, "/documents" + previous_page, 409, "topic_snapshot_changed")
    fresh = get(base, "/documents?limit=1")
    assert fresh["serving_publication"] == fixture.publication and fresh["data"]["offset"] == 0


def test_inflight_publication_stays_pinned_and_fallback_keeps_same_g01(active, monkeypatch):
    base, fixture = active
    old_generation, old_publication = fixture.generation, fixture.publication
    original = TopicServingView.finalize_response

    def advance(view, parts):
        monkeypatch.setattr(TopicServingView, "finalize_response", original)
        fixture.rows["topics"][0]["catalog_document_count"] += 1
        fixture.republish()
        return original(view, parts)

    monkeypatch.setattr(TopicServingView, "finalize_response", advance)
    old = get(base, "?sort=documents")
    assert (old["serving_generation"], old["serving_publication"]) == (old_generation, old_publication)
    assert old["data"]["items"][0]["catalog_document_count"] == 2
    new = get(base, "?sort=documents")
    assert new["serving_generation"] == fixture.generation != old_generation
    assert new["data"]["items"][0]["catalog_document_count"] == 3

    (fixture.folder / "topics.jsonl").write_bytes(b"corrupt")
    fallback = get(base, "?sort=documents")
    assert fallback == {**old, "stale": True}


def test_common_failure_after_capture_blocks_payload(active, monkeypatch):
    base, fixture = active
    original = TopicServingView.finalize_response

    def invalidate(view, parts):
        fixture.authority.common_available = False
        return original(view, parts)

    monkeypatch.setattr(TopicServingView, "finalize_response", invalidate)
    get(base, "/topic-a/documents", 503, "topic_serving_not_ready")


def test_unusable_profile_and_ready_empty_are_distinct(tmp_path):
    config = tmp_path / "profile.json"
    config.write_text('{"serving_root": "relative"}')
    with running(create_app(Settings(tmp_path / "event", topic_profile=config))) as base:
        get(base, "", 503, "topic_serving_not_ready")
        assert request(base, "/health")[0] == 200

    fixture = topic_fixture(tmp_path / "topic", empty=True)
    with running(create_app(Settings(tmp_path / "event"), topic_repository=fixture.repository)) as base:
        result = get(base, "?industry_code=A")
        assert result["features"]["industry"]["state"] == "ready"
        assert result["data"]["items"] == [] and result["data"]["total"] == 0


def test_invalid_topic_policy_does_not_disable_backend(tmp_path):
    from api.tests.topic_fixture import SPACE

    space, policy, config = (tmp_path / name for name in ("space.json", "policy.json", "profile.json"))
    space.write_text(json.dumps(asdict(SPACE)))
    policy.write_text(json.dumps({
        "version": "fixture", "anchor_min": 10**400, "centroid_min": 0.9, "discovery_min": 0.9,
        "duplicate_min": 0.99, "min_independent": 2, "max_memberships": 2, "pending_days": 1,
        "max_candidates": 2, "max_pair_comparisons": 2,
    }))
    config.write_text(json.dumps({
        **{key: str(tmp_path / key) for key in ("serving_root", "silver", "collections", "input", "catalog", "rights")},
        "topic_gold_profile": str(tmp_path / "v1/mock/active" / ("a" * 64)),
        "space": str(space), "policy": str(policy),
    }))
    app = create_app(Settings(tmp_path / "event", topic_profile=config))
    with running(app) as base:
        get(base, "", 503, "topic_serving_not_ready")
        assert request(base, "/health")[0] == 200
        assert request(base, "/ready")[1]["data_state"] == "unavailable"


def test_unexpected_topic_error_is_not_cacheable(active, monkeypatch):
    base, fixture = active

    def unexpected(**_):
        raise RuntimeError("Synthetic unexpected Topic backend error")

    monkeypatch.setattr(fixture.repository, "open_active", unexpected)
    get(base, "", 500, "internal_error")
    assert request(base, "/health")[0] == 200
