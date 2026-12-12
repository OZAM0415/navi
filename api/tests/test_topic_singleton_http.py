from pathlib import Path
from urllib.parse import urlencode

from analysis.topic_singletons import SingletonSnapshotChanged, TopicSingletonStore
from api.app import Settings, create_app
from api.tests.http_runtime import request, running
from api.tests.topic_fixture import topic_fixture

PATH = "/api/v2/topics"


def test_singleton_read_contract_and_v1_are_independent(tmp_path, monkeypatch):
    fixture = topic_fixture(tmp_path / "v1", empty=True, industry=False)
    moment = "2026-01-01T10:00:00Z"
    generation = "b" * 64
    publication = f"{generation}-{'a' * 32}"
    topic_id = "topic-v2-" + "f" * 64
    document = {"source": "mock-a", "doc_id": "article", "revision_id": "current"}
    state = {"ready": False}

    def read(self, expected):
        if not state["ready"]:
            raise ValueError("synthetic unavailable")
        if expected and (expected.generation, expected.publication) != (generation, publication):
            raise SingletonSnapshotChanged
        return {
            "dataset": "mock", "features": {}, "stale": False, "published_at": moment,
            "analysis_as_of": moment, "input_as_of": moment, "serving_generation": generation,
            "serving_publication": publication, "topic_gold_generation": "c" * 64,
            "topic_catalog_generation": "d" * 64, "topic_input_generation": "e" * 64,
            "silver_snapshot": "a" * 64,
            "topics": [{"topic_id": topic_id, "first_discovered_at": moment, "updated_at": moment,
                        "document_count": 1, "sources": ["mock-a"], "representative": document,
                        "representative_title": "Synthetic evidence",
                        "documents": [{**document, "title": "Synthetic evidence",
                                       "canonical_url": "https://example.invalid/article", "embedding_key": "excluded"}]}],
        }

    def selected(cls, path, dataset, *, real_root):
        assert path == Path(tmp_path / "profile.json") and dataset == "mock" and real_root is None
        return cls.__new__(cls)

    monkeypatch.setattr(TopicSingletonStore, "from_profile", classmethod(selected))
    monkeypatch.setattr(TopicSingletonStore, "read_active", read)
    app = create_app(Settings(tmp_path / "event", topic_profile=tmp_path / "profile.json"), topic_repository=fixture.repository)
    with running(app) as base:
        assert request(base, PATH)[:2] == (503, {"error": {"code": "topic_serving_not_ready"}})
        assert request(base, "/api/v1/topics")[1]["data"]["total"] == 0
        assert request(base, "/api/v1/topics/documents")[1]["data"]["total"] == 0
        state["ready"] = True
        status, body, headers = request(base, PATH + "?limit=1")
        assert status == 200 and headers["Cache-Control"] == "no-store"
        assert body["data"]["total"] == 1 and body["features"] == {}
        topic, = body["data"]["items"]
        assert topic["representative"] == document and "documents" not in topic
        assert topic["document_count"] == 1
        ref = {"serving_generation": generation, "serving_publication": publication}
        detail = PATH + "/" + topic_id
        status, body, headers = request(base, detail + "?" + urlencode(ref))
        assert status == 200 and headers["Cache-Control"] == "no-store"
        assert body["data"]["documents"] == [
            {**document, "title": "Synthetic evidence", "canonical_url": "https://example.invalid/article"},
        ]
        assert request(base, PATH + "?" + urlencode({**ref, "limit": 1, "offset": 1}))[1]["data"]["items"] == []
        assert request(base, detail + "?" + urlencode({"serving_generation": generation}))[:2] == (
            409, {"error": {"code": "topic_snapshot_changed"}},
        )
        assert request(base, PATH + "?offset=1")[0] == 422
        assert request(base, PATH + "/unknown")[0] == 404
        assert request(base, "/api/v1/topics/unknown")[0] == 404
