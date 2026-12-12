"""Exercise the lane's capture selection without launching a Spark application."""

import json
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from analysis.events import digest
from analysis.source_scope import SourceScope
from jobs import operations_pipeline as pipeline
from jobs.batch import topic_industry_publication as industry_store
from tests.test_real_preview_gold import SPACE

NOW = datetime(2026, 12, 10, 8, tzinfo=UTC)


@pytest.mark.parametrize("industry", ["ready", "disabled", "unavailable"])
def test_manual_jobs_use_automatically_published_gold_scope(tmp_path, monkeypatch, industry):
    state = capture_fixture(tmp_path, monkeypatch, industry)
    config, runner, executed, published = state
    assert pipeline.process(config, runner, None) == 0
    automatic = {name: args for name, args in executed if name in {"serving", "search_export"}}
    assert set(automatic) == {"serving", "search_export"}
    for name, arguments in automatic.items():
        executed.clear()
        assert pipeline.process(config, runner, name) == 0
        given, = [args for job, args in executed if job == name]
        assert given[given.index("--topic-gold-generation") + 1] == arguments[arguments.index("--topic-gold-generation") + 1]
        assert given[given.index("--topic-gold-profile") + 1] == arguments[arguments.index("--topic-gold-profile") + 1]
        assert not any(job in {"gold", "gold_capture", "industry"} for job, _ in executed)
        if name == "serving":
            assert ("--industry-generation" in given) == (industry == "ready")


def test_manual_serving_rejects_published_gold_from_a_different_topic_input(tmp_path, monkeypatch):
    config, runner, executed, published = capture_fixture(tmp_path, monkeypatch, "ready")
    assert pipeline.process(config, runner, None) == 0
    published["snapshot"]["topic_input_generation"] = "e" * 64
    executed.clear()
    assert pipeline.process(config, runner, "serving") == 75
    assert executed == []


def test_manual_serving_keeps_active_gold_when_industry_proof_disappears(tmp_path, monkeypatch):
    config, runner, executed, published = capture_fixture(tmp_path, monkeypatch, "ready")
    assert pipeline.process(config, runner, None) == 0
    expected = published["generation"]
    monkeypatch.setattr(pipeline, "prepare_industry", lambda *_args, **_kwargs: None)
    executed.clear()
    assert pipeline.process(config, runner, "serving") == 0
    args, = [args for job, args in executed if job == "serving"]
    assert args[args.index("--topic-gold-generation") + 1] == expected
    assert "--industry-generation" not in args


def test_unpublished_scoped_analysis_preserves_legacy_serving_profile(tmp_path, monkeypatch):
    config, runner, _, _ = capture_fixture(tmp_path, monkeypatch, "ready")
    profile = config.data_root / "topic-profile.json"
    legacy_root = config.workspace / "serving"
    legacy_root.mkdir(parents=True)
    pointer = legacy_root / "current.json"
    pointer.write_text('{"current":"legacy"}')
    profile.write_text(json.dumps({"serving_root": str(legacy_root), "rights": str(tmp_path / "old.json")}))
    before = profile.read_bytes(), pointer.read_bytes()
    start = pipeline.run_job

    def fail_serving(runner, name, *args, **kwargs):
        if name == "serving":
            return {"exit_code": 1, "status": "failed", "receipt": None}
        return start(runner, name, *args, **kwargs)

    monkeypatch.setattr(pipeline, "run_job", fail_serving)
    assert pipeline.process(config, runner, None) == 1
    assert (profile.read_bytes(), pointer.read_bytes()) == before


def test_candidates_use_the_same_independent_batch_for_cron_and_manual_execution(tmp_path, monkeypatch):
    config, runner, executed, _ = capture_fixture(tmp_path, monkeypatch, "ready")
    exported = []
    real_publish = pipeline.publish

    def publish(path, value):
        if path.name == "topic-candidate-profile.json":
            exported.append(value)
        real_publish(path, value)

    monkeypatch.setattr(pipeline, "publish", publish)
    assert pipeline.process(config, runner, None) == 0
    candidates, = [args for name, args in executed if name == "topic_candidates"]
    assert candidates[candidates.index("--input-generation") + 1] == "a" * 64
    assert candidates[candidates.index("--similarity-threshold") + 1] == 0.60
    assert exported[0]["input"] == pipeline.analysis_root(config) / "input"
    assert exported[0]["silver_verification"] == config.workspace / "silver-verification"
    assert "rights" not in exported[0]
    executed.clear()
    assert pipeline.process(config, runner, "topic_candidates") == 0
    assert executed == [("topic_candidates", candidates)]


def capture_fixture(tmp_path, monkeypatch, industry):
    files = {name: tmp_path / name for name in ("space", "policy", "scoring")}
    for file in files.values():
        file.write_text("{}")
    files["space"].write_text(json.dumps(asdict(SPACE)))
    files["scoring"].write_bytes(Path("infra/ops/topic-scoring.example.json").read_bytes())
    batch = tmp_path / "silver/v1/real/batches/0"
    batch.mkdir(parents=True)
    (batch / "metrics.json").write_text(json.dumps({"processed_at": NOW.isoformat()}))
    (batch.parent.parent / "_stream.json").write_text(json.dumps({"dataset": "real"}))
    config = SimpleNamespace(
        data_root=tmp_path, workspace=tmp_path / "work", bronze=tmp_path / "bronze/v1",
        silver=tmp_path / "silver", silver_real=batch.parent.parent, checkpoint=tmp_path / "cp",
        collections=tmp_path / "collection", dataset="real", search=True, corroboration=None,
        enable_document_embedding=False, candidate_similarity_threshold=0.60, **files,
    )
    scope = SourceScope("real", "policy-news")
    source = SimpleNamespace(read_current=lambda: {"generation": "a" * 64}, scope=scope, space=SPACE)
    catalog = SimpleNamespace(pointers=lambda: {"current": "c" * 64})
    runner = SimpleNamespace(clock=lambda: NOW, blocked=lambda *args, **kwargs: {"exit_code": 75},
                             completed_receipt=lambda *_: None)
    monkeypatch.setattr(pipeline, "verified_silver", lambda *_: {"silver_ref": "d" * 64})
    monkeypatch.setattr(pipeline, "model_inputs", lambda *_: (source, catalog))
    proof = tmp_path / "industry.json"
    proof.write_text("{}")
    available = (("--workbook", tmp_path / "book.xlsx"), tmp_path, proof) if industry == "ready" else None
    monkeypatch.setattr(pipeline, "prepare_industry", lambda *_args, **_kwargs: available)
    ids = {"dataset": "real", "namespace": "active", "topic_gold_settings_id": "i",
           "embedding_space": asdict(SPACE), "industry_inputs": {}}
    monkeypatch.setattr(industry_store, "generation_identity_for", lambda *_: ids)
    monkeypatch.setattr(industry_store, "read_manifest", lambda _directory, generation: {"generation": generation, "identity": ids})
    monkeypatch.setattr(industry_store, "read_generation", lambda _directory, generation: {"generation": generation, "identity": ids})

    published = {}
    executed = []

    def job(_runner, name, _evidence, _module, *args, **kwargs):
        executed.append((name, args))
        receipt = {"generation": "a" * 64}
        if name == "gold_capture":
            raw = pipeline.read(files["scoring"])
            snapshot = {
                "schema_version": 1, "dataset": "real", "active": True,
                "analysis_as_of": NOW.isoformat(), "input_as_of": NOW.isoformat(),
                "profile": {"scoring": asdict(pipeline.scoring_settings(raw, "real")),
                            "collections": raw["collections"], "publishers": {}},
                "topic_input_generation": "a" * 64, "topic_catalog_generation": "c" * 64,
                "rights_generation": scope.generation, "source_scope": scope.record(),
                "coverage": [], "scope_collections": [],
                "embedding_space": asdict(SPACE),
            }
            capture = Path(args[args.index("--capture-root") + 1]) / "fixture.json"
            capture.parent.mkdir(parents=True, exist_ok=True)
            capture.write_text(json.dumps(snapshot))
            receipt = kwargs["verify"](None)
        elif name == "gold":
            snapshot = pipeline.read(Path(args[args.index("--capture") + 1]))
            identity = pipeline.generation_identity(snapshot, "pit", True)
            published.update(snapshot=snapshot, identity=identity, generation=digest(identity))
        elif name == "industry":
            receipt = {"generation": digest(ids)}
        elif name == "search_export":
            receipt = None  # The unit verifies the parent used in the Spark invocation.
        return {"exit_code": 0, "status": "succeeded", "receipt": receipt}

    monkeypatch.setattr(pipeline, "run_job", job)
    monkeypatch.setattr(pipeline, "read_capture", pipeline.read)
    monkeypatch.setattr(pipeline.gold, "pointer", lambda _: (published.get("generation"), None))
    monkeypatch.setattr(pipeline.gold, "read_generation", lambda _, key: {
        "generation": key, "identity": {**published["identity"], "input_capture": published["snapshot"]},
    })
    return config, runner, executed, published
