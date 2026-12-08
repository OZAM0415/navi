"""Exercise the CPU build with an authority independent of the snapshot payload."""
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import asdict
from types import SimpleNamespace

import pytest

from analysis.events import canonical, digest
from analysis.search_contract import checksum
from analysis.source_rights import RightsSnapshot
from analysis.tests.test_topic_search import SPACE, overlap
from jobs.batch.topic_search import build, open_search
from jobs.batch.topic_search_inputs import LINK_FIELDS, TABLES, parquet_verification, population_signatures, read_snapshot

AT = "2026-01-02T00:00:00+00:00"
CAPTURE = {"available_at": AT}


@pytest.fixture
def scenario(tmp_path):
    topics, documents, links = overlap()
    tables = {"topics": [{**asdict(ref), "vector": vector} for ref, vector in topics],
              "documents": [{**asdict(ref), "vector": vector} for ref, vector in documents],
              "topic_documents": [dict(zip(LINK_FIELDS, link, strict=True)) for link in links]}
    members = [asdict(ref) for ref, _ in documents]
    refs = {member["doc_id"]: member for member in members}
    catalog = {"topics": [{"topic_id": ref.topic_id, "status": "active", "centroid": vector,
                           "eligible_count": sum(link[0] == ref.topic_id for link in links)}
                          for ref, vector in topics],
               "members": [{"topic_id": link[0], "document": refs[link[3]]} for link in links]}
    raw = {"schema_version": 1, "policies": [
        {"dataset": "mock", "source": key, "policy_id": key, "evidence_ref": "synthetic",
         "effective_from": AT, "expires_at": None, "permissions": {"index_search": ["vector"]}}
        for key in ("mock", "alternate")]}
    rights = RightsSnapshot.parse(raw)
    parent = {"input_as_of": AT, "input_capture": {"rights": raw}}
    generation = digest("fixture-g01")
    bindings = {"topic_gold_generation": generation, "embedding_space": asdict(SPACE),
                "analysis_as_of": AT, "input_as_of": AT,
                "search_available_at": AT, "search_capture_sha256": digest(CAPTURE)}

    @contextmanager
    def guard(_, *, require_head):
        yield rights

    upstream = tmp_path / "upstream"
    scope = SimpleNamespace(parent=lambda: parent, pinned=lambda _: ([], members, catalog), guard=guard,
                            active=True, parent_generation=generation, bindings=lambda *_: bindings,
                            parent_dir=upstream, output_profile=lambda root, _: root,
                            inputs=SimpleNamespace(silver=upstream, collections=upstream,
                                                   catalog=SimpleNamespace(root=upstream),
                                                   source=SimpleNamespace(root=upstream,
                                                                          rights=SimpleNamespace(path=upstream))))
    snapshot, index = tmp_path / "snapshot", tmp_path / "index"
    snapshot.mkdir(mode=0o700)
    for kind in ("parquet", "exchange"):
        for table in TABLES:
            folder = snapshot / kind / table
            folder.mkdir(parents=True)
            (folder / "_SUCCESS").touch()
            if kind == "parquet":
                # Spark's verifier is exercised separately. CPU tests use fixed artifact bytes.
                (folder / "part-0.parquet").write_bytes(canonical(tables[table]))
    write_exchange(snapshot, bindings, tables)
    expected = population_signatures({**tables, "documents": members})
    proof, verification = parquet_verification(snapshot, read_snapshot(snapshot), expected)
    proof.parent.parent.mkdir(mode=0o700)
    proof.parent.mkdir(mode=0o700)
    proof.write_bytes(canonical(verification))
    return scope, snapshot, index, bindings, tables


def write_exchange(snapshot, bindings, tables):
    for table, rows in tables.items():
        (snapshot / "exchange" / table / "part-0.json").write_bytes(
            b"".join(canonical(row) + b"\n" for row in rows))
    (snapshot / "snapshot.json").write_bytes(canonical({
        "bindings": bindings, "capture": CAPTURE,
        "rows": {table: len(rows) for table, rows in tables.items()},
        "files": {str(path.relative_to(snapshot)): checksum(path)
                  for layer in ("parquet", "exchange") for path in (snapshot / layer).rglob("*") if path.is_file()},
    }))


@pytest.mark.parametrize("fault", [
    "unassigned", "assigned", "topic", "bridge", "duplicate", "unexpected", "revision",
    "vector", "centroid", "bad_bridge", "both_missing", "parquet_only",
])
def test_build_rejects_incomplete_or_inconsistent_snapshot(scenario, fault):
    scope, snapshot, index, bindings, tables = scenario
    valid = build(scope, snapshot, index)
    original_pointer = (index / "current.json").read_bytes()
    before = {path.relative_to(index): checksum(path) for path in (index / "publications").rglob("*") if path.is_file()}
    bad = deepcopy(tables)
    if fault in ("unassigned", "both_missing"):
        bad["documents"] = [row for row in bad["documents"] if row["doc_id"] != "C"]
    elif fault == "assigned":
        bad["documents"] = [row for row in bad["documents"] if row["doc_id"] != "B"]
        bad["topic_documents"] = [row for row in bad["topic_documents"] if row["doc_id"] != "B"]
    elif fault == "topic":
        bad["topics"].pop()
        bad["topic_documents"] = [row for row in bad["topic_documents"] if row["topic_id"] != "T2"]
    elif fault == "bridge":
        bad["topic_documents"].pop()
    elif fault == "duplicate":
        bad["documents"][-1] = deepcopy(bad["documents"][0])
    elif fault == "unexpected":
        bad["documents"].append({**bad["documents"][0], "doc_id": "stranger"})
    elif fault == "revision":
        bad["documents"][-1]["revision_id"] = "previous"
    elif fault == "vector":
        bad["documents"][-1]["vector"] = bad["documents"][1]["vector"]
    elif fault == "centroid":
        bad["topics"][0]["vector"] = bad["topics"][-1]["vector"]
    elif fault == "bad_bridge":
        bad["topic_documents"][0]["topic_id"] = "unknown"
    if fault in ("both_missing", "parquet_only"):
        (snapshot / "parquet/documents/part-0.parquet").write_bytes(canonical(tables["documents"][:-1]))
    write_exchange(snapshot, bindings, bad)
    with pytest.raises((ValueError, KeyError)):
        build(scope, snapshot, index)
    assert (index / "current.json").read_bytes() == original_pointer
    assert {path.relative_to(index): checksum(path) for path in (index / "publications").rglob("*") if path.is_file()} == before
    assert open_search(scope, index).info()["publication"] == valid["publication"]
