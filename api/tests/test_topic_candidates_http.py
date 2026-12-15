"""Exercise Candidate HTTP projection independently of Confirmed Serving."""

import json
from pathlib import Path

from api.app import Settings, create_app
from api.tests.http_runtime import request, running
from api.topic_profile import TopicCandidateProfile

CANDIDATES = "/api/v1/topics/candidates"


def test_candidates_have_independent_profile_and_a_no_store_paging_contract(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    path = root / "topic-candidate-profile.json"
    view = {
        "dataset": "real", "generation": "a" * 64, "topic_input_generation": "b" * 64,
        "similarity_threshold": 0.60,
        "candidates": [{
            "candidate_id": "c" * 64, "document_count": 3, "min_similarity": 0.60, "max_similarity": 0.82,
            "documents": [
                {"doc_id": "first", "revision_id": "latest", "title": "Synthetic evidence",
                 "canonical_url": "https://example.invalid/news", "private": "excluded"},
                {"doc_id": "second", "revision_id": "current", "title": None, "canonical_url": "javascript:0"},
            ],
        }],
    }

    def open_candidates(self, *, real_root):
        assert (self.input, real_root) == (root / "workspace/input", root)
        return view

    monkeypatch.setattr(TopicCandidateProfile, "open_candidates", open_candidates)
    with running(create_app(Settings(root, topic_real_root=root))) as base:
        status, body, headers = request(base, CANDIDATES)
        assert status == 503 and body == {"error": {"code": "topic_candidates_unavailable"}}
        assert headers["cache-control"] == "no-store"
        path.write_text(json.dumps({name: str(root / target) for name, target in {
            "input": "workspace/input", "silver": "silver/v1/real", "rights": "rights.json", "space": "space.json",
        }.items()}))
        status, body, headers = request(base, CANDIDATES + "?limit=1")
        assert status == 200 and headers["cache-control"] == "no-store"
        assert body == {
            "dataset": "real", "candidate_generation": "a" * 64, "topic_input_generation": "b" * 64,
            "similarity_threshold": 0.60,
            "data": {"limit": 1, "offset": 0, "total": 1, "items": [{
                "candidate_id": "c" * 64, "document_count": 3, "min_similarity": 0.60, "max_similarity": 0.82,
                "documents": [
                    {"document_id": "first", "document_revision": "latest", "title": "Synthetic evidence",
                     "url": "https://example.invalid/news"},
                    {"document_id": "second", "document_revision": "current", "title": None, "url": None},
                ],
            }]},
        }
        assert request(base, CANDIDATES + "?offset=1")[0] == 422
        assert request(base, CANDIDATES + "?dataset=mock")[0] == 422
        assert request(base, CANDIDATES + "?limit=101")[0] == 422
        assert request(base, CANDIDATES, method="POST")[0] == 405
        status, body, _ = request(base, CANDIDATES + f"?offset=1&candidate_generation={'a' * 64}")
        assert status == 200 and body["data"]["items"] == []
        view["generation"] = "d" * 64
        status, body, headers = request(base, CANDIDATES + f"?candidate_generation={'a' * 64}")
        assert status == 409 and body["error"]["code"] == "topic_candidate_snapshot_changed"
        assert headers["cache-control"] == "no-store"
        view["dataset"] = "mock"
        assert request(base, CANDIDATES)[0] == 503
        assert request(base, "/api/v1/topics")[1]["error"]["code"] == "topic_serving_not_ready"


def test_real_candidate_profile_rejects_symlinks_and_does_not_fall_back(tmp_path):
    root = tmp_path.resolve()
    foreign = root / "other.json"
    foreign.write_text("{}")
    (root / "topic-candidate-profile.json").symlink_to(foreign)
    with running(create_app(Settings(root, topic_profile=Path(foreign), topic_real_root=root))) as base:
        assert request(base, CANDIDATES)[0] == 503
