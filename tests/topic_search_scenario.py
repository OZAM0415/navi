"""Exercise Collector → Silver → G01 → Spark search snapshot and separate CPU FAISS."""
import argparse
import json
from statistics import median
from time import perf_counter
from pathlib import Path


def prepare(root, explain):
    from analysis.events import canonical
    from jobs.batch.topic_gold import output_profile
    from jobs.batch.topic_search_inputs import Scope, profile_capture
    from jobs.batch import topic_search_snapshot
    from jobs.batch.topic_search_snapshot import export
    from jobs.batch.topic_gold import run as run_gold
    from tests.topic_gold_scenario import run_scenario

    receipt = profile_capture(root / "search-settings")

    def downstream(spark, inputs, gold_root, active, backfill):
        _, capture, identity = active
        historical = run_gold(spark, inputs, capture, gold_root, mode="pit")
        pit = historical["generation"], capture, identity
        settings = []
        for name, mode, live, item in (("active", "pit", True, active), ("pit", "pit", False, pit),
                                       ("backfill", "backfill", False, backfill)):
            generation, _, identity = item
            directory = output_profile(gold_root, identity, live)
            snapshot = root / f"{name}-snapshot"
            scope = Scope(inputs, directory, generation, mode, live)
            result = export(spark, scope, receipt, snapshot, explain=explain)
            assert result["rows"] == {"documents": 5, "topics": 1, "topic_documents": 3}
            if live:
                store = inputs.source.rights
                rules = list(store.load().policies)
                write_artifacts = topic_search_snapshot.snapshot_artifacts

                changed_after_writes = False

                def revoke_after_writes(*args, **kwargs):
                    nonlocal changed_after_writes
                    files = write_artifacts(*args, **kwargs)
                    changed_after_writes = True
                    store.replace({"schema_version": 1, "policies": [{**rules[0], "revoked": True}]})
                    return files

                faulted = root / "revoked-snapshot"
                topic_search_snapshot.snapshot_artifacts = revoke_after_writes
                try:
                    try:
                        export(spark, scope, receipt, faulted)
                    except (PermissionError, ValueError):
                        assert changed_after_writes and not faulted.exists()
                        print('{"event":"topic_search_snapshot_rights_change_blocked"}', flush=True)
                    else:
                        raise AssertionError("Search export was published after rights changed")
                finally:
                    topic_search_snapshot.snapshot_artifacts = write_artifacts
                    store.replace({"schema_version": 1, "policies": rules})

                def replace_after_readback(stage, **kwargs):
                    part = next((stage / "parquet" / "documents").glob("part-*.parquet"))
                    with part.open("ab") as handle:
                        handle.write(b"changed after validation")
                    return write_artifacts(stage, **kwargs)

                changed = root / "changed-parquet-snapshot"
                topic_search_snapshot.snapshot_artifacts = replace_after_readback
                try:
                    try:
                        export(spark, scope, receipt, changed)
                    except ValueError as error:
                        assert "Parquet bytes changed during read-back" in str(error) and not changed.exists()
                        print('{"event":"topic_search_changed_parquet_blocked"}', flush=True)
                    else:
                        raise AssertionError("Changed Parquet bytes were certified")
                finally:
                    topic_search_snapshot.snapshot_artifacts = write_artifacts
            settings.append({"generation": generation, "mode": mode, "active": live,
                             "gold_dir": str(directory), "snapshot": str(snapshot)})
        (root / "search-scenario.json").write_bytes(canonical(settings))

    run_scenario(root, explain=explain, verify_downstream=downstream, search_rights=True)


def verify(root):
    from analysis.events import EmbeddingSpace
    from analysis.source_rights import RightsStore
    from analysis.topic_catalog import TopicCatalog
    from analysis.topics import load_policy
    from jobs.batch.topic_gold_inputs import Inputs
    from jobs.batch.topic_input import TopicInputs
    from jobs.batch.topic_search import build, open_search
    from jobs.batch.topic_search_inputs import Scope

    space = EmbeddingSpace("mock", "nabi/mock-embedding", "mock-v1", "title-v1", "mock", 1024)
    rights = RightsStore(root / "rights.json")
    policy = load_policy(Path(__file__).resolve().parents[1] / "analysis/topic_policy.synthetic.json")
    inputs = Inputs(root / "silver/v1/mock", root / "collection", TopicInputs(root / "topic-input", rights, space),
                    TopicCatalog(root / "catalog", space, policy))
    out = root / "search-out"
    query = [1.0, *([0.0] * 1023)]
    proofs = {}
    readers, scopes = [], []
    for row in json.loads((root / "search-scenario.json").read_bytes()):
        scope = Scope(inputs, Path(row["gold_dir"]), row["generation"], row["mode"], row["active"])
        receipt = build(scope, Path(row["snapshot"]), out)
        assert build(scope, Path(row["snapshot"]), out)["reused"]
        reader = open_search(scope, out)
        assert reader is not None and reader.info()["generation"] == receipt["generation"]
        assert open_search(scope, out, generation=receipt["generation"]).info()["publication"] == receipt["publication"]
        assert open_search(scope, out, publication=receipt["publication"]).info()["generation"] == receipt["generation"]
        topics = reader.search(space, "topics", query, 10)["matches"]
        docs = reader.search(space, "documents", query, 10)["matches"]
        assert len(topics) == 1 and len(docs) == 5
        assert "title" not in docs[0]["reference"] and "canonical_url" not in docs[0]["reference"]
        filtered = reader.search(space, "documents", query, 10, topic_id=topics[0]["reference"]["topic_id"],
                                 sources=frozenset({"mock"}))
        assert len(filtered["matches"]) == 3
        if scope.active:
            active_row = row
            active_profile = scope.output_profile(out, scope.parent())
            active_pointer = (active_profile / "current.json").read_bytes()
        else:
            assert (active_profile / "current.json").read_bytes() == active_pointer
        samples = []
        for _ in range(20):
            start = perf_counter()
            assert reader.search(space, "documents", query, 10)["status"] == "ready"
            samples.append((perf_counter() - start) * 1000)
        proofs[scope.namespace] = {**receipt, "verified_cached_query_p50_ms": round(median(samples), 3)}
        readers.append(reader)
        scopes.append(scope)

    failures = (b"{", b"[]", b"null", b'"str"', b"12", b"{}",
                b'{"current":[],"previous":null,"previous_safe":false}',
                b'{"current":"mistyped","previous":null,"previous_safe":false}',
                json.dumps({"current": "1" * 64, "previous": None, "previous_safe": False}).encode())
    checks = 0
    for pointer in (inputs.source.pointer, inputs.catalog.pointer):
        original_pointer = pointer.read_bytes()
        try:
            duplicate = b'{"current":null,' + original_pointer[1:]
            for malformed in (*failures, duplicate):
                pointer.write_bytes(malformed)
                for scope, cached in zip(scopes, readers, strict=True):
                    assert open_search(scope, out) is None
                    assert cached.search(space, "documents", query, 10)["status"] == "unavailable"
                    checks += 2
        finally:
            pointer.write_bytes(original_pointer)
    assert all(cached.search(space, "documents", query, 10)["status"] == "ready" for cached in readers)
    proofs["malformed_upstream_pointer_checks"] = checks

    original = rights.load()
    try:
        # Revoke search purpose for a non-representative member with the search cache already open.
        active_scope = Scope(inputs, Path(active_row["gold_dir"]), active_row["generation"], "pit", True)
        active_catalog = inputs.catalog.read(active_scope.parent()["input_capture"]["topic_catalog_generation"])
        reps = {row["representative"]["doc_id"] for row in active_catalog["topics"] if row["status"] == "active"}
        member = next(link for link in readers[0].selection.indexes.links if link[3] not in reps)
        rule = original.policies[0]
        rights.replace({"schema_version": 1, "policies": [
            rule, {**rule, "policy_id": "fixture-search-denial", "doc_id": member[3], "revision_id": member[4],
                   "permissions": {**rule["permissions"], "index_search": None}},
        ]})
        assert all(reader.search(space, "topics", query, 10)["status"] == "unavailable" for reader in readers)
    finally:
        rights.replace({"schema_version": 1, "policies": list(original.policies)})
    proofs["cached_rights_blocked"] = True
    print(json.dumps(proofs, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("prepare", "verify"))
    parser.add_argument("root", type=Path)
    parser.add_argument("--explain", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    if args.stage == "prepare":
        prepare(root, args.explain)
    else:
        verify(root)
