"""Automatic recovery requires the proof used by the CPU index builder."""

import json
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import pytest

from analysis import topic_search_store
from analysis.events import digest
from analysis.tests.test_topic_search import SPACE, overlap
from analysis.tests.test_topic_search_completeness import scenario
from analysis.topic_search import build_indexes
from jobs import operations_pipeline
from jobs.batch.topic_search import build, candidate_guard
from jobs.batch.topic_search_inputs import parquet_proof_location, read_snapshot
from jobs.operations_runner import EXIT_TEMPORARY, Job, Runner


@pytest.mark.parametrize("damage", ("missing", "mismatched_population"))
def test_snapshot_without_matching_spark_readback_is_not_reused(scenario, damage):
    scope, snapshot, _, _, _ = scenario
    selected = operations_pipeline.current_exchange(snapshot.parent, scope, None)
    assert selected == {"snapshot": str(snapshot)}
    proof, _ = parquet_proof_location(snapshot, read_snapshot(snapshot))
    if damage == "missing":
        proof.unlink()
    else:
        payload = json.loads(proof.read_bytes())
        payload["logical_population_sha256"] = "0" * 64
        proof.write_text(json.dumps(payload))
    assert operations_pipeline.current_exchange(snapshot.parent, scope, selected) is None
    assert Path(selected["snapshot"]).is_dir()


@pytest.fixture
def index_lane(scenario, monkeypatch):
    scope, original, _, bindings, _ = scenario
    root = original.parent
    config = SimpleNamespace(workspace=root / "workspace", search=True, silver_real=root / "silver",
                             collections=root / "collections", space=root / "space", policy=root / "policy")
    workspace = operations_pipeline.analysis_root(config)
    generation = bindings["topic_gold_generation"]
    snapshots = workspace / "search-snapshots" / generation
    snapshots.mkdir(parents=True)
    snapshot = original.rename(snapshots / original.name)
    (root / ".topic-search-snapshots").rename(snapshots / ".topic-search-snapshots")
    gold_profile = workspace / "gold"
    operations_pipeline.publish(workspace / "search-handoff.json", {
        "generation": generation, "gold_profile": gold_profile, "snapshot": snapshot,
    })
    monkeypatch.setattr(operations_pipeline.gold, "pointer", lambda _: (generation, None))
    monkeypatch.setattr(operations_pipeline, "model_inputs", lambda _: (None, None))
    monkeypatch.setattr("jobs.batch.topic_search_inputs.Scope", lambda *_: scope)
    return config, root, workspace, generation, scope, snapshot


@pytest.mark.parametrize("damage", ("missing_proof", "different_population", "changed_parquet"))
def test_index_lane_blocks_reusing_completion_when_exchange_is_unverified(index_lane, monkeypatch, damage):
    config, root, workspace, generation, scope, snapshot = index_lane
    monkeypatch.setattr(Runner, "_invoke", lambda *_: (0, "child_exit", build(scope, snapshot, workspace / "search")))

    with Runner(root / "runs", "index", "real") as runner:
        assert operations_pipeline.plan(config, "index", runner, "search_index") == 0

        def unexpected_build(*_):
            pytest.fail("The CPU job cannot build from unverified input or rebuild a valid result")

        monkeypatch.setattr(Runner, "_invoke", unexpected_build)
        assert operations_pipeline.plan(config, "index", runner, "search_index") == 0
        receipt = workspace / "search-receipts" / (generation + ".json")
        before = receipt.read_bytes()
        proof, _ = parquet_proof_location(snapshot, read_snapshot(snapshot))
        if damage == "missing_proof":
            proof.unlink()
        elif damage == "different_population":
            payload = json.loads(proof.read_bytes())
            payload["logical_population_sha256"] = "0" * 64
            proof.write_text(json.dumps(payload))
        else:
            (snapshot / "parquet/documents/part-0.parquet").write_text("damaged fixture")

        assert operations_pipeline.plan(config, "index", runner, "search_index") == EXIT_TEMPORARY
        status, = runner.status()
        assert status["status"] == "blocked" and status["reason"] == "search_export_unverified"
        assert receipt.read_bytes() == before and snapshot.is_dir()


def test_index_lane_rebuilds_prior_completion_with_wrong_document_coordinates(index_lane, monkeypatch):
    config, root, workspace, generation, scope, snapshot = index_lane
    index_root = workspace / "search"
    source = read_snapshot(snapshot)
    topics, documents, links = overlap()
    wrong = [(ref, [-value for value in vector]) for ref, vector in documents]
    bad_index = build_indexes(SPACE, topics, wrong, links)
    guard = partial(candidate_guard(scope, scope.parent(), require_head=True), require_complete=True)
    prior = topic_search_store.publish(index_root, source["bindings"], source["capture"], bad_index, digest(source), guard)
    old_folder, old_manifest = topic_search_store.manifest_for(index_root, prior["publication"])

    with Runner(root / "runs", "index", "real") as runner:
        monkeypatch.setattr(Runner, "_invoke", lambda *_: (0, "child_exit", prior))
        # Seed the record another engine run accepted without matching the physical vectors to the exchange.
        input_ref = digest([generation, str(snapshot)])
        runner.execute(Job("search_index", input_ref, ("fixture",), verify=lambda value: value))
        monkeypatch.setattr(Runner, "_invoke", lambda *_: (0, "child_exit", build(scope, snapshot, index_root)))
        assert operations_pipeline.plan(config, "index", runner, "search_index") == 0

    record = operations_pipeline.read(workspace / "search-receipts" / (generation + ".json"))
    assert record["publication"] != prior["publication"]
    assert topic_search_store.read_manifest(old_folder, prior["publication"]) == old_manifest


def test_index_lane_checks_completion_again_when_saved_receipt_is_malformed(index_lane, monkeypatch):
    config, root, workspace, generation, scope, snapshot = index_lane
    monkeypatch.setattr(Runner, "_invoke", lambda *_: (0, "child_exit", build(scope, snapshot, workspace / "search")))
    with Runner(root / "runs", "index", "real") as runner:
        assert operations_pipeline.plan(config, "index", runner, "search_index") == 0
        input_ref = digest([generation, str(snapshot)])
        receipt_path = runner.root / "search_index" / "inputs" / (input_ref + ".json")
        record = operations_pipeline.read(receipt_path)
        record["receipt"] = [record["receipt"]]
        receipt_path.write_text(json.dumps(record))

        assert operations_pipeline.plan(config, "index", runner, "search_index") == 0
        latest, = runner.status()
        assert latest["status"] == "succeeded" and latest["attempt"] == 2


@pytest.mark.parametrize("state", ("malformed_handoff", "invalid_gold", "missing_gold"))
def test_index_lane_blocks_if_exact_gold_is_not_available(index_lane, monkeypatch, state):
    config, root, workspace, _, _, _ = index_lane

    def invalid_gold(_):
        raise ValueError("Malformed Gold pointer")

    if state == "malformed_handoff":
        (workspace / "search-handoff.json").write_text('{"generation": []}')
    elif state == "invalid_gold":
        monkeypatch.setattr(operations_pipeline.gold, "pointer", invalid_gold)
    else:
        monkeypatch.setattr(operations_pipeline.gold, "pointer", lambda _: (None, None))

    with Runner(root / "runs", "index", "real") as runner:
        assert operations_pipeline.plan(config, "index", runner, "search_index") == EXIT_TEMPORARY
        latest, = runner.status()
        assert latest["status"] == "blocked" and latest["reason"] == "search_export_stale"
