from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError, URLError

import pytest

from jobs import operations_collection as collection
from jobs import operations_pipeline as pipeline
from jobs.operations_runner import Runner


def test_spark_readiness_blocks_while_a_driver_is_registered(monkeypatch):
    config = SimpleNamespace(spark_status_url="http://spark-master:8080/json/")
    monkeypatch.setattr(pipeline, "local_status", lambda _: {
        "status": "ALIVE", "workers": [{"state": "ALIVE"}], "activeapps": [{"name": "previous"}],
    })
    assert pipeline.spark_probe(config) == "spark_active_application"


@pytest.mark.parametrize(("problem", "expected"), [
    (None, "ready"), (URLError("private pipe"), "unreachable"),
    (HTTPError("http://private-peer/ready", 503, "private details", None, None), "not_ready"),
])
def test_existing_gpu_probe_records_a_bounded_readiness_observation(tmp_path, monkeypatch, problem, expected):
    config = SimpleNamespace(ai_origin="http://private-peer", state_root=tmp_path, dataset="real")
    monkeypatch.setenv("NABI_AI_REAL_PREVIEW_TOKEN", "internal-token")
    calls = []

    def ready(url):
        calls.append(url)
        if problem:
            raise problem
        return {**pipeline.model_for("cuda").identity(), "status": "ready", "dimension": pipeline.DIMENSION,
                "inference_mode": "cuda", "private": "internal-token"}

    monkeypatch.setattr(pipeline, "local_status", ready)
    monkeypatch.setattr("ai.consumer.EmbeddingClient.verify_document_access", lambda *_: None, raising=False)
    assert pipeline.gpu_ready(config, "NABI_AI_REAL_DOCUMENT_TOKEN") is (problem is None)
    assert calls == ["http://private-peer/ready"]
    saved = pipeline.read(tmp_path / "v1/real/process/gpu-readiness.json")
    assert set(saved) == {"dataset", "observed_at", "result"}
    assert saved["result"] == expected
    assert datetime.fromisoformat(saved["observed_at"]).utcoffset().total_seconds() == 0


def test_ready_gpu_with_rejected_document_credentials_does_not_launch_embedding(tmp_path, monkeypatch):
    from ai.consumer import DeliveryError

    config = SimpleNamespace(ai_origin="http://private-peer", state_root=tmp_path, dataset="real")
    model = pipeline.model_for("cuda")
    monkeypatch.setenv("NABI_AI_REAL_DOCUMENT_TOKEN", "rejected-fixture-token")
    monkeypatch.setattr(pipeline, "local_status", lambda _: {
        **model.identity(), "status": "ready", "inference_mode": "cuda", "dimension": pipeline.DIMENSION,
    })

    def reject(*_):
        raise DeliveryError("http_401", False)

    monkeypatch.setattr("ai.consumer.EmbeddingClient.verify_document_access", reject, raising=False)
    assert pipeline.gpu_ready(config, "NABI_AI_REAL_DOCUMENT_TOKEN") is False
    observation = pipeline.read(tmp_path / "v1/real/process/gpu-readiness.json")
    assert observation["result"] == "incompatible"
    assert "rejected-fixture-token" not in str(observation)


def test_unapproved_collection_never_launches_a_provider_command(tmp_path, monkeypatch):
    config = SimpleNamespace(collection_approval=None)

    def forbidden(*_):
        pytest.fail("No provider command may run without affirmative collection approval")

    monkeypatch.setattr(Runner, "execute", forbidden)
    with Runner(tmp_path, "collect", "real", emit=lambda _: None) as runner:
        assert pipeline.plan(config, "collect", runner, None) == 78
        assert runner.status()[0]["reason"] == "collection_disabled"


def test_operation_template_requires_inputs_and_outputs_under_data_volume(tmp_path):
    import json

    source = Path("infra/ops/operations.example.json")
    raw = json.loads(source.read_bytes())
    volume = tmp_path.resolve()
    for key, value in raw.items():
        if isinstance(value, str) and value.startswith("/nabi/data"):
            raw[key] = str(volume) + value.removeprefix("/nabi/data")
    path = volume / "configuration.json"
    path.write_text(json.dumps(raw))
    config = pipeline.load(path)
    assert config.collections == volume
    assert config.silver_real == volume / "silver/v1/real"
    assert not config.enable_document_embedding and config.collection_approval is None
    raw["rights"] = "/ignored/legacy/file.json"
    path.write_text(json.dumps(raw))
    assert pipeline.load(path) == config

    raw["workspace"] = str(volume / "bronze/real-topic")
    path.write_text(json.dumps(raw))
    with pytest.raises(ValueError, match="Overlapping"):
        pipeline.load(path)


def test_real_analysis_sources_must_match_the_registered_dataset(tmp_path):
    import json

    space, scoring = tmp_path / "space.json", tmp_path / "scoring.json"
    space.write_bytes(Path("infra/ops/space.example.json").read_bytes())
    profile = json.loads(Path("infra/ops/topic-scoring.example.json").read_bytes())
    config = SimpleNamespace(space=space, scoring=scoring, dataset="real", workspace=tmp_path / "work",
                             policy=Path("analysis/topic_policy.synthetic.json"))
    scoring.write_text(json.dumps(profile))
    source, _ = pipeline.model_inputs(config)
    assert source.eligibility().record() == {"scope_version": 1, "dataset": "real", "source": "policy-news"}
    profile["scoring"]["sources"] = ["mock"]
    scoring.write_text(json.dumps(profile))
    with pytest.raises(ValueError, match="sources must match"):
        pipeline.model_inputs(config)


def test_collection_budget_is_distinct_from_other_account_usage(tmp_path):
    import json

    now = datetime(2026, 12, 10, tzinfo=UTC)
    config = {
        "schema_version": 1, "source": "policy-news", "forward_only": True,
        "evidence_ref": "synthetic:approval", "provider_conditions_ref": "synthetic:provider",
        "effective_from": "2026-12-09T00:00:00+00:00", "expires_at": "2026-12-11T00:00:00+00:00",
        "daily_calls": 4, "other_account_calls_reserved": 996, "quota_timezone": "Asia/Seoul",
    }
    path = tmp_path / "approval.json"
    path.write_text(json.dumps(config))
    assert collection.approved(path, now)[0]["daily_calls"] == 4
    path.write_text(json.dumps({**config, "daily_calls": 5}))
    with pytest.raises(ValueError, match="invalid"):
        collection.approved(path, now)


def test_forward_collection_rejects_incomplete_response_and_never_duplicates_slot(tmp_path, monkeypatch):
    import json
    from datetime import timedelta

    from collectors.nabi_collector.policy_news import IncompleteResponse

    now = datetime.now(UTC)
    approval = tmp_path / "approval.json"
    approval.write_text(json.dumps({
        "schema_version": 1, "source": "policy-news", "forward_only": True,
        "evidence_ref": "synthetic:approval", "provider_conditions_ref": "synthetic:provider",
        "effective_from": (now - timedelta(days=1)).isoformat(),
        "expires_at": (now + timedelta(days=1)).isoformat(), "daily_calls": 2,
        "other_account_calls_reserved": 0, "quota_timezone": "UTC",
    }))
    monkeypatch.setenv("NABI_POLICY_NEWS_END_POINT", "https://example.invalid")
    monkeypatch.setenv("NABI_POLICY_NEWS_SERVICE_KEY", "synthetic-token")
    calls = []

    def receive(_, day, audit):
        calls.append(day)
        return b"<response><header><resultCode>00</resultCode></header><body><totalCount>1</totalCount></body></response>"

    target = tmp_path / "collection"
    evidence = tmp_path / "state/request.json"
    arguments = approval, target, "fixture", now.date(), evidence
    with pytest.raises(IncompleteResponse):
        collection.one_slot(*arguments, receive=receive)
    with pytest.raises(FileExistsError):
        collection.one_slot(*arguments, receive=receive)
    assert calls == [now.date()]
    assert not target.exists()
    record = pipeline.read(evidence)
    assert record["status"] == "failed" and record["reason"] == "incomplete_response"
    assert [record["audit"][field] for field in ("declared_count", "returned_count")] == [1, 0]

def test_embedding_receipt_requires_present_artifacts_and_accounted_candidates(tmp_path):
    from ai.consumer import embedding_state_ref
    from jobs.operations_pipeline import verify_embedding

    vector = tmp_path / "aa" / ("a" * 64 + ".json")
    vector.parent.mkdir()
    vector.write_text('{"status":"embedded"}')
    counts_only = {"queue_candidates": 1, "legacy_queue_count": 1, "embedded": 1}
    assert verify_embedding(tmp_path, counts_only) is None
    receipt = {**counts_only, "embedding_state_ref": embedding_state_ref(tmp_path)}
    assert verify_embedding(tmp_path, receipt) == receipt
    assert verify_embedding(tmp_path, {**receipt, "queue_candidates": 2}) is None
    vector.rename(tmp_path / "synthetic-missing-vector.json")
    assert verify_embedding(tmp_path, receipt) is None
