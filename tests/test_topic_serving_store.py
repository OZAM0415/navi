from contextlib import nullcontext

import pytest

from analysis.topic_serving_store import (
    CORE_KEYS, binding, publish, read_manifest, read_table, stage_table,
)


def identity(parent="a"):
    return {
        "dataset": "mock", "namespace": "active", "g01_settings_id": "1" * 64,
        "topic_gold_generation": parent * 64, "analysis_mode": "pit",
        "analysis_as_of": "2026-01-01T00:00:00+00:00", "input_as_of": "2026-01-01T00:00:00+00:00",
    }


def payload(topic="t"):
    return {"topics": [{"topic_id": topic, "score": None, "count": 0}]}


def write(stage, rows):
    return {name: stage_table(stage, name, iter(rows.get(name, ()))) for name in CORE_KEYS}


def put(root, topic="t", parent="a", guard=None):
    return publish(root, identity(parent), {
        "industry": binding("not_ready"), "search": binding("not_ready"),
    }, lambda stage: write(stage, payload(topic)), guard or (lambda _: nullcontext()))


def test_immutable_publish_and_reuse(tmp_path):
    first = put(tmp_path)
    second = put(tmp_path)
    assert first["generation"] == second["generation"] and second["reused"]
    path, manifest = read_manifest(tmp_path, first["generation"])
    assert read_table(path, manifest, "topics") == payload()["topics"]


def test_changed_or_omitted_staged_logical_rows_cannot_advance_pointer(tmp_path):
    first = put(tmp_path)
    before = (tmp_path / "current.json").read_bytes()

    def drop(stage):
        expected = write(stage, payload("other"))
        (stage / "topics.jsonl").write_text("")
        return expected

    with pytest.raises(ValueError, match="logical"):
        publish(tmp_path, identity(), {
            "industry": binding("not_ready"), "search": binding("not_ready"),
        }, drop, lambda _: nullcontext())
    assert (tmp_path / "current.json").read_bytes() == before
    assert read_manifest(tmp_path, first["generation"])


@pytest.mark.parametrize("version", [True, 1.0, "1"])
def test_manifest_version_requires_an_integer(tmp_path, version):
    import json
    first = put(tmp_path)
    path = tmp_path / "generations" / first["generation"] / "manifest.json"
    value = json.loads(path.read_bytes())
    path.write_text(json.dumps({**value, "schema_version": version}))
    with pytest.raises(ValueError, match="manifest"):
        read_manifest(tmp_path, first["generation"])



def test_unknown_publisher_is_a_distinct_logical_bucket(tmp_path):
    rows = [{"window_start": "2026-01-01T00:00:00Z", "publisher_id": None, "count": 0},
            {"window_start": "2026-01-01T00:00:00Z", "publisher_id": "known", "count": None}]
    assert stage_table(tmp_path, "corpus_window_publishers", iter(rows))["count"] == 2
