"""Validation helpers for pinned Topic Serving selection."""
from contextlib import contextmanager


class FixtureAuthority:
    """Small local store fixture with a controllable common authorization boundary."""
    def __init__(self, directory, common):
        self.path, self.common = directory, common
        self.head = common["topic_gold_generation"]
        self.rights = None
        self.active = True

    def directory(self, root):
        return self.path

    def active_generation(self):
        return self.head

    def parent(self, generation):
        return {}, {**self.common, "topic_gold_generation": generation}

    def pinned(self, parent):
        return [], [], {}

    @contextmanager
    def guard(self, generation, parent, *, active):
        if active and self.head != generation:
            raise ValueError("G01 changed")
        yield self.rights


def verify(root, *, run_faults=True):
    import json
    from contextlib import contextmanager
    from datetime import UTC, datetime, timedelta
    from time import perf_counter
    from unittest.mock import patch

    from analysis.source_rights import RightsSnapshot
    from api.topic_serving import TopicServingRepository
    from jobs.batch.topic_search_inputs import parquet_proof_location
    from tests.topic_serving_scenario import SPACE, scenarios

    original = json.loads((root / "serving-publications.json").read_bytes())
    results = {}
    query = [1.0, *([0.0] * 1023)]
    for row, authority in scenarios(root):
        repository = TopicServingRepository(root / "serving-out", authority)
        expected = original[row["namespace"]]
        start = perf_counter()
        view = repository.open_active() if row["active"] else repository.open_archive(row["generation"])
        selection_ms = (perf_counter() - start) * 1000
        assert view is not None and view.generation == expected["generation"]
        assert view.publication == expected.get("publication")
        exact = repository.open_exact(view.generation, publication=view.publication)
        assert exact is not None and (exact.generation, exact.publication) == (view.generation, view.publication)
        start = perf_counter()
        overview = view.overview()
        first_overview_ms = (perf_counter() - start) * 1000
        assert overview["status"] == "ready" and len(overview["topics"]) == 1, overview
        assert all(feature["state"] == "ready" for feature in overview["features"].values()), overview
        topic = overview["topics"][0]["topic_id"]
        assert overview["topics"][0]["latest_window"]["baseline_status"] == "insufficient_baseline"
        assert view.read("corpus_windows")["rows"][0]["observed_eligible_documents"] == 4
        pubs = view.read("corpus_window_publishers")["rows"]
        assert any(r["publisher_id"] is None for r in pubs)
        assert view.read("topic_events")["event_links_status"] == "not_linked"
        assert len(view.read("topic_documents", topic_id=topic)["rows"]) == 3
        start = perf_counter()
        edges = view.read("topic_industry_edges", topic_id=topic)["rows"]
        first_edges_ms = (perf_counter() - start) * 1000
        assert len(edges) == 1024 and any(row["amount_million_krw"] < 0 for row in edges)
        assert len(view.read("topic_industry_paths", topic_id=topic)["rows"]) == 3932
        start = perf_counter()
        result = view.search(SPACE, "documents", query, 10)
        first_search_ms = (perf_counter() - start) * 1000
        assert result["status"] == "ready" and len(result["matches"]) == 5, result
        assert any(hit["reference"]["title"] is not None for hit in result["matches"])
        assert len(view.search(SPACE, "documents", query, 10, topic_id=topic)["matches"]) == 3
        assert len(view.search(SPACE, "topics", query, 10)["matches"]) == 1
        assert view.search(SPACE, "documents", query, 10, topic_id="missing")["matches"] == []
        results[row["namespace"]] = dict(selection_ms=selection_ms, first_overview_ms=first_overview_ms,
                                         first_edges_ms=first_edges_ms, first_search_ms=first_search_ms)
        if not row["active"]:
            continue
        parts = {"documents": view.read_part("documents"),
                 "search": view.search_part(SPACE, "documents", query, 10)}
        assert view.finalize_response(parts)["parts"]["search"] == result
        rights = authority.inputs.source.rights
        hidden = [{**policy, "permissions": {**policy["permissions"], "display_evidence": None}}
                  for policy in rights.load().policies]
        with patch.object(rights, "load", return_value=RightsSnapshot.parse({"schema_version": 1, "policies": hidden})):
            finalized = view.finalize_response(parts)
        assert finalized["features"] == {"search": "ready"}
        assert all(doc["title"] is None for doc in finalized["parts"]["documents"]["rows"])
        expected = [{**hit, "reference": {**hit["reference"], "title": None, "canonical_url": None}}
                    for hit in result["matches"]]
        assert finalized["parts"]["search"]["matches"] == expected
        for name in ("core", "industry", "search"):
            alternate = TopicServingRepository(root / f"partial-{name}", authority).open_active()
            if alternate is None and not run_faults:
                continue
            assert alternate is not None
            states = alternate.overview()["features"]
            assert {feature: state["state"] for feature, state in states.items()} == {
                feature: "ready" if feature == name else "not_ready" for feature in ("industry", "search")
            }
        if not run_faults:
            continue

        @contextmanager
        def damage(path, replacement):
            initial = path.read_bytes()
            try:
                path.write_bytes(replacement)
                yield
            finally:
                path.write_bytes(initial)

        gold_parent = authority.parent(row["generation"])[0]
        silver_file = authority.inputs.silver / next(
            path for path in gold_parent["input_capture"]["silver_files"] if "/documents/" in path and path.endswith(".parquet")
        )
        with damage(silver_file, b"stale pinned Silver"):
            assert view.read("topics")["status"] == "unavailable"

        search_ref = overview["features"]["search"]["reference"]
        found = authority.search(row["generation"], authority.parent(row["generation"])[0], search_ref["publication"])
        snapshot = authority.search_location.snapshots[0]
        proof_path, _ = parquet_proof_location(snapshot, json.loads((snapshot / "snapshot.json").read_bytes()))
        from analysis.topic_serving_inputs import feature_state

        proof = json.loads(proof_path.read_bytes())
        with damage(proof_path, json.dumps({**proof, "logical_population_sha256": "0" * 64}).encode()):
            state, _ = feature_state(lambda: authority.search(
                row["generation"], gold_parent, search_ref["publication"], verify_population=True,
            ))
            assert state["state"] == "corrupt"
        industry_ref = overview["features"]["industry"]["reference"]
        manifest_path = authority.industry_location.profile / "generations" / industry_ref["generation"] / "manifest.json"
        for path in (proof_path, found[1] / "documents.faiss"):
            with damage(path, b"damaged"):
                states = view.overview()["features"]
                assert states["search"]["state"] == "corrupt" and states["industry"]["state"] == "ready", states
                assert view.search(SPACE, "documents", query, 10)["status"] == "corrupt"
        with damage(manifest_path, b"[]"):
            states = view.overview()["features"]
            assert states["industry"]["state"] == "corrupt" and states["search"]["state"] == "ready"

        for path in (authority.inputs.source.pointer, authority.inputs.catalog.pointer,
                     authority.gold_dir / "current.json"):
            with damage(path, b'{"current":null,"current":"duplicate"}'):
                assert repository.open_active(allow_fallback=True) is None
                assert view.overview()["status"] == "unavailable"

        store = authority.inputs.source.rights
        baseline = list(store.load().policies)
        member = view.search(SPACE, "documents", query, 10, topic_id=topic)["matches"][-1]["reference"]
        try:
            display = {key: fields for key, fields in baseline[0]["permissions"].items()
                       if key != "display_evidence"}
            store.replace({"schema_version": 1, "policies": [{**baseline[0], "permissions": display}]})
            present = view.search(SPACE, "documents", query, 10)
            assert present["status"] == "ready"
            assert all(hit["reference"]["title"] is None for hit in present["matches"])
            assert view.read("topic_industry_evidence")["rows"] == []
            assert view.read("topic_industry_edges")["status"] == "ready"
            revoke_search = {**baseline[0], "policy_id": "deny-search-for-contributor",
                             "doc_id": member["doc_id"], "revision_id": member["revision_id"],
                             "permissions": {**baseline[0]["permissions"], "index_search": None}}
            store.replace({"schema_version": 1, "policies": [*baseline, revoke_search]})
            assert view.search(SPACE, "topics", query, 10)["status"] == "unavailable"
            overview = view.overview()
            assert overview["status"] == "ready" and overview["features"]["industry"]["state"] == "ready"
            store.replace({"schema_version": 1, "policies": [{**baseline[0], "revoked": True}]})
            assert view.overview()["status"] == "unavailable"
            expiry = datetime.now(UTC) + timedelta(minutes=1)
            fixed = store.replace({"schema_version": 1, "policies": [{**baseline[0], "expires_at": expiry.isoformat()}]})
            assert view.validate_current()["status"] == "ready"

            class AfterExpiry(datetime):
                @classmethod
                def now(cls, tz=None):
                    return (expiry + timedelta(seconds=1)).astimezone(tz)

            with patch("jobs.batch.topic_gold_inputs.datetime", AfterExpiry):
                assert view.validate_current()["status"] == "unavailable"
                assert store.load().generation == fixed.generation
        finally:
            store.replace({"schema_version": 1, "policies": baseline})
    print(json.dumps(results, sort_keys=True))
