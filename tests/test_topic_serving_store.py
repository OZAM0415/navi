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


def test_staging_mutation_at_guard_cannot_publish(tmp_path):
    from contextlib import contextmanager

    previous = put(tmp_path)

    @contextmanager
    def mutate(_):
        stage = next((tmp_path / ".staging").iterdir())
        (stage / "topics.jsonl").write_bytes(b'{"topic_id":"forged","count":0,"score":null}\n')
        yield

    with pytest.raises(ValueError, match="checksum"):
        put(tmp_path, "new", guard=mutate)
    import json
    assert json.loads((tmp_path / "current.json").read_bytes())["current"] == previous["generation"]


def test_conflicting_writer_does_not_start_projection(tmp_path):
    import fcntl

    with (tmp_path / ".writer.lock").open("a") as writer:
        fcntl.flock(writer.fileno(), fcntl.LOCK_EX)
        with pytest.raises(BlockingIOError):
            put(tmp_path)
    assert not (tmp_path / "current.json").exists()


def test_duplicate_logical_key_is_rejected_even_if_content_matches(tmp_path):
    with pytest.raises(ValueError, match="Duplicate"):
        stage_table(tmp_path, "topics", iter(payload()["topics"] * 2))


def test_different_same_parent_population_cannot_certify_physical_postings(tmp_path):
    from analysis.events import canonical, digest
    from analysis.topic_serving_inputs import verify_physical_mapping

    document = {"dataset": "mock", "source": "mock", "doc_id": "doc", "revision_id": "rev-1"}
    file = tmp_path / "documents.jsonl"
    file.write_bytes(canonical([document]) + b"\n")
    key = ("mock", "mock", "doc")
    verify_physical_mapping(tmp_path, {"documents": {key: digest(document)}})
    with pytest.raises(ValueError, match="certified Spark exchange"):
        verify_physical_mapping(tmp_path, {"documents": {key: digest({**document, "revision_id": "rev-2"})}})
