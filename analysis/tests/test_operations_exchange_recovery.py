"""Automatic recovery requires the proof used by the CPU index builder."""

import json
from pathlib import Path

import pytest

from analysis.tests.test_topic_search_completeness import scenario
from jobs.batch.topic_search_inputs import parquet_proof_location, read_snapshot
from jobs.operations_pipeline import current_exchange


@pytest.mark.parametrize("damage", ("missing", "mismatched_population"))
def test_snapshot_without_matching_spark_readback_is_not_reused(scenario, damage):
    scope, snapshot, _, _, _ = scenario
    selected = current_exchange(snapshot.parent, scope, None)
    assert selected == {"snapshot": str(snapshot)}
    proof, _ = parquet_proof_location(snapshot, read_snapshot(snapshot))
    if damage == "missing":
        proof.unlink()
    else:
        payload = json.loads(proof.read_bytes())
        payload["logical_population_sha256"] = "0" * 64
        proof.write_text(json.dumps(payload))
    assert current_exchange(snapshot.parent, scope, selected) is None
    assert Path(selected["snapshot"]).is_dir()
