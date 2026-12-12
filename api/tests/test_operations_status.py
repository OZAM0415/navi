"""Read-only operations telemetry on synthetic volumes."""

import json
from dataclasses import replace

import pytest

from api.app import Settings, create_app
from api.tests.http_runtime import request, running


STATUS = "/api/v1/operations/status"
START = "2026-02-03T10:00:00+00:00"
FINISH = "2026-02-03T10:00:02+00:00"
LATER = "2026-02-03T11:00:00+00:00"
SECRET = "fixture-only-secret"


def config(root, **flags):
    path = root / "operations-test.json"
    path.write_text(json.dumps({
        "schema_version": 1, "dataset": "real", "data_root": str(root), "state_root": str(root / "jobs"),
        "collection_approval": str(root / "allowed.json"), "search": False, **flags,
    }))
    return path


def job(root, lane, name, *, file="latest", **record):
    path = root / f"jobs/v1/real/{lane}/{name}/{file}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"dataset": "real", "lane": lane, "job": name, **record}))
    return path


def entries(result, key):
    return {row["name"]: row for row in result[key]}


def test_document_access_probe_does_not_send_titles_or_run_inference():
    from time import monotonic, sleep

    from ai.consumer import DeliveryError, EmbeddingClient
    from ai.contract import model_for
    from ai.service import EmbeddingService, create_app as ai_app

    model = model_for("cuda")
    calls = []
    service = EmbeddingService(model, "fixture-mock", loader=lambda _: calls.extend,
                               real_document_token="fixture-document", real_query_token="fixture-query")
    with running(ai_app(service)) as base:
        deadline = monotonic() + 5
        while request(base, "/ready")[0] != 200:
            assert monotonic() < deadline
            sleep(0.01)
        EmbeddingClient(base, "fixture-document").verify_document_access(model)
        for token, code in (("invalid-fixture", 401), ("fixture-mock", 403), ("fixture-query", 403)):
            with pytest.raises(DeliveryError, match=f"^http_{code}$"):
                EmbeddingClient(base, token).verify_document_access(model)
    assert not calls


def test_status_separates_last_result_success_counts_and_configuration(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    monkeypatch.setenv("NABI_API_OPERATIONS_CONFIG", str(config(root)))
    monkeypatch.setenv("NABI_CRON_COLLECT_SCHEDULE", "10,40 * * * *")
    job(root, "collect", "collect", status="blocked", reason="collection_budget_reached", finished_at=LATER)
    job(root, "collect", "collect", file="last-success", status="succeeded", reason="child_exit",
        finished_at=FINISH, metrics={"documents": 0}, receipt={"status": "source_empty", "documents": 0})
    job(root, "process", "silver", status="skipped", reason="verified_completion", finished_at=LATER)
    job(root, "process", "silver", file="last-success", status="succeeded", started_at=START, finished_at=FINISH,
        elapsed_seconds=2, metrics={"input_count": 11, "document_revision_count": 8, "quarantine_count": 2})
    job(root, "process", "catalog", file="last-success", status="succeeded", finished_at=FINISH,
        metrics={"topics": 0, "pending": 8})
    job(root, "process", "gold", status="failed", started_at=START, finished_at=FINISH,
        reason=SECRET, elapsed_seconds=2, receipt={"path": f"/private/{SECRET}"})
    gpu = root / "jobs/v1/real/process/gpu-readiness.json"
    gpu.write_text(json.dumps({"dataset": "real", "observed_at": FINISH, "result": "not_ready"}))
    before = {file: file.read_bytes() for file in root.rglob("*") if file.is_file()}

    with running(create_app(replace(Settings.from_env(), serving_root=root / "event", topic_real_root=root))) as base:
        status, body, headers = request(base, STATUS)
        assert status == 200 and headers["Cache-Control"] == "no-store"
        assert body["dataset"] == "real" and SECRET not in json.dumps(body) and str(root) not in json.dumps(body)
        components, jobs = entries(body, "components"), entries(body, "jobs")
        assert components["backend"]["state"] == "healthy"
        assert components["event_serving"]["state"] == "pending"
        assert components["collector"]["schedule"] == "10,40 * * * *"
        assert jobs["collect"]["state"] == "blocked" and jobs["collect"]["reason"] == "collection_budget_reached"
        assert jobs["collect"]["started_at"] is None
        assert jobs["collect"]["finished_at"] == "2026-02-03T11:00:00Z"
        assert jobs["collect"]["last_success_at"] == "2026-02-03T10:00:02Z"
        assert jobs["silver"]["result"] == "skipped" and jobs["silver"]["state"] == "healthy"
        assert components["bronze"]["counts"] == {"documents": 0, "input_count": 11}
        assert components["silver"]["counts"] == {"input_count": 11, "document_revision_count": 8,
                                                  "quarantine_count": 2, "duplicate_count": 1}
        assert components["catalog"]["counts"] == {"topics": 0, "pending": 8}
        assert components["faiss"]["state"] == "disabled" and components["industry_gold"]["state"] == "disabled"
        assert components["gpu"]["evidence"] == "probe" and components["gpu"]["reason"] == "gpu_not_ready"
        assert jobs["gold"]["state"] == "failed" and jobs["gold"]["elapsed_seconds"] == 2
        assert request(base, STATUS + "?path=ignored")[0] == 200
        assert request(base, STATUS, method="POST")[0] == 405

    assert {file: file.read_bytes() for file in root.rglob("*") if file.is_file()} == before


def test_corrupt_or_wrong_dataset_record_does_not_affect_other_jobs(tmp_path):
    root = tmp_path.resolve()
    config_path = config(root)
    broken = job(root, "process", "catalog", status="succeeded", finished_at=FINISH)
    broken.write_text('{"dataset": "real", "dataset": "mock"}')
    job(root, "process", "topic_input", status="succeeded", finished_at=FINISH)
    job(root, "process", "topic_input", file="last-success", status="succeeded", finished_at=FINISH,
        metrics={"documents": 0})
    foreign = job(root, "process", "embedding", status="succeeded", finished_at=FINISH)
    foreign.write_text(foreign.read_text().replace('"real"', '"mock"'))
    with running(create_app(Settings(root / "event", topic_real_root=root, operations_config=config_path))) as base:
        status, payload, _ = request(base, STATUS)
        assert status == 200
        components, jobs = entries(payload, "components"), entries(payload, "jobs")
        assert jobs["catalog"]["state"] == "unknown"
        assert jobs["embedding"]["state"] == "disabled" and jobs["embedding"]["result"] is None
        assert components["gpu"]["state"] == "unknown"
        assert components["topic_input"]["counts"] == {"documents": 0}
        assert components["topic_candidates"]["counts"] == {}


def test_embedding_counts_keep_job_outcomes_and_hide_legacy_rights_metrics(tmp_path):
    root = tmp_path.resolve()
    config_path = config(root, enable_document_embedding=True)
    job(root, "process", "embedding", status="skipped", reason="verified_completion", finished_at=LATER)
    cases = (
        ({"blocked_source_rights": 3, "already_final": 3}, "healthy", "verified_completion"),
        ({"queue_candidates": 3, "legacy_queue_count": 3, "already_embedded": 3,
          "delivery_blocked_source_rights": 0}, "healthy", "verified_completion"),
        ({"queue_candidates": 3, "deferred": 2, "retryable_error": 1}, "pending", "embedding_retry_pending"),
        ({"queue_candidates": 3, "already_failed": 2, "permanent_error": 1}, "failed", "embedding_items_failed"),
        ({"queue_candidates": 0, "embedded": 0}, "healthy", "verified_completion"),
    )
    with running(create_app(Settings(root / "event", topic_real_root=root, operations_config=config_path))) as base:
        for metrics, state, reason in cases:
            job(root, "process", "embedding", file="last-success", status="succeeded", finished_at=FINISH,
                metrics=metrics, receipt={"embedding_state_ref": SECRET})
            status, body, _ = request(base, STATUS)
            assert status == 200 and SECRET not in json.dumps(body)
            row = entries(body, "components")["embedding"]
            public = {key: value for key, value in metrics.items()
                      if key not in {"blocked_source_rights", "delivery_blocked_source_rights"}}
            assert (row["state"], row["reason"], row["counts"]) == (state, reason, public)
            assert entries(body, "jobs")["embedding"]["result"] == "skipped"


def test_operations_route_is_inactive_in_mock_and_preview(tmp_path):
    from api.real_preview import create_real_preview_app

    root = tmp_path.resolve()
    for app in (create_app(Settings(root)), create_real_preview_app(root)):
        with running(app) as base:
            assert request(base, STATUS)[0] == 404


def test_active_topic_publication_is_independent_of_event_and_tracks_the_active_pointer(tmp_path):
    from analysis.event_catalog import atomic_json
    from analysis.events import digest
    from api.tests.test_real_preview_http import preview_profile
    from api.tests.test_real_topic_operations import REAL_SPACE, real_topic_fixture

    root = tmp_path.resolve()
    fixture = real_topic_fixture(root)
    profile = preview_profile(root, REAL_SPACE)
    profile["serving_root"] = str(root / "serving")
    gold = root / "gold/v1/real/active" / fixture.authority.common["g01_settings_id"]
    gold.mkdir(parents=True)
    profile["topic_gold_profile"] = str(gold)
    atomic_json(gold / "current.json", {"current": fixture.authority.common["topic_gold_generation"], "previous": None})
    atomic_json(root / "topic-profile.json", profile)
    with running(create_app(Settings(root / "event", topic_real_root=root), topic_repository=fixture.repository)) as base:
        assert request(base, "/ready")[0] == 503
        assert request(base, "/api/v1/topics")[0] == 200
        _, body, _ = request(base, STATUS)
        components = entries(body, "components")
        topic = components["topic_serving"]
        assert topic["state"] == "healthy" and topic["counts"] == {"topics": 0, "documents": 0}
        assert topic["publication"] == fixture.publication and topic["evidence"] == "publication"
        assert topic["analysis_as_of"] and topic["published_at"]
        assert components["event_serving"]["state"] == "pending"

        changed = digest("another gold generation")
        atomic_json(gold / "current.json", {"current": changed, "previous": None})
        _, updated, _ = request(base, STATUS)
        current = entries(updated, "components")["topic_serving"]
        assert current["state"] == "pending" and current["publication"] is None and current["counts"] == {}
