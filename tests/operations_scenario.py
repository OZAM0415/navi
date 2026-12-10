"""Validate the real operations lanes using only a pre-existing synthetic preview fixture."""

import argparse
import json
import os
import shutil
import subprocess
import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from analysis.source_rights import RightsStore
from api.app import Settings, create_app
from api.real_preview import create_real_preview_app
from api.tests.http_runtime import request, running
from api.topic_profile import RealTopicRepository
from jobs.batch.topic_search_inputs import parquet_proof_location, read_snapshot
from jobs.operations_runner import EXIT_TEMPORARY


def scenario(root, synthetic):
    for name in ("collections", "embeddings"):
        shutil.copytree(synthetic / name, root / name)
    for name in ("policy.json", "rights.json", ".rights.json.lock", "space.json"):
        shutil.copy2(synthetic / name, root / name)
    target = root / "real-topic"
    target.mkdir(mode=0o700)
    shutil.move(root / "embeddings", target / "embeddings")
    scoring = root / "scoring.json"
    scoring.write_bytes(Path("infra/ops/topic-scoring.example.json").read_bytes())
    replies = root / "health"
    (replies / "json").mkdir(parents=True)
    (replies / "json/index.html").write_text(json.dumps({
        "status": "ALIVE", "activeapps": [], "workers": [{"state": "ALIVE"}],
    }))
    handler = partial(SimpleHTTPRequestHandler, directory=str(replies))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            config = {
                "schema_version": 1, "data_root": str(root), "collections": str(root / "collections"),
                "silver": str(root / "silver"), "checkpoint": str(root / "checkpoint"),
                "state_root": str(root / "operations"), "workspace": str(target), "rights": str(root / "rights.json"),
                "space": str(root / "space.json"), "policy": str(root / "policy.json"), "scoring": str(scoring),
                "spark_status_url": f"http://127.0.0.1:{server.server_port}/json/",
                "enable_document_embedding": True, "search": True,
            }
            config_path = root / "operations.json"
            config_path.write_text(json.dumps(config))
            command = [sys.executable, "-B", "-m", "jobs.operations_runner", "--config", str(config_path)]
            env = {k: v for k, v in os.environ.items() if k != "NABI_AI_REAL_PREVIEW_TOKEN"}
            subprocess.run([*command, "process"], env=env, check=True)
            pending = json.loads((root / "operations/v1/real/process/embedding/latest.json").read_bytes())
            assert pending["reason"] == "document_gpu_unavailable"
            handoff = json.loads((target / "search-handoff.json").read_bytes())
            prior = (root / "topic-profile.json").read_bytes()
            assert "search_root" not in json.loads(prior)

            subprocess.run([*command, "index"], env=env, check=True)
            subprocess.run([*command, "process"], env=env, check=True)
            profile = json.loads((root / "topic-profile.json").read_bytes())
            assert profile["search_snapshots"] == [handoff["snapshot"]]
            assert (target / "search-handoff.json").is_file()
            second = (root / "topic-profile.json").read_bytes()
            checked = subprocess.check_output([*command, "process"], text=True, env=env)
            assert (root / "topic-profile.json").read_bytes() == second
            stages = [json.loads(line) for line in checked.splitlines()]
            assert not any(item.get("status") == "running" for item in stages)
            assert any(item.get("job") == "serving" and item["status"] == "skipped" for item in stages)
            assert any(item.get("job") == "topic_candidates" and item["status"] == "skipped" for item in stages)
            for manual in ("search_export", "serving"):
                output = subprocess.check_output([*command, "process", "--job", manual], text=True, env=env)
                records = [json.loads(line) for line in output.splitlines()]
                assert [(record["job"], record["status"]) for record in records] == [(manual, "skipped")]
                assert (root / "topic-profile.json").read_bytes() == second

            # Damage an exchange file in the fixture. Recover with a different physical snapshot.
            old_snapshot = Path(handoff["snapshot"])
            exchange = next((old_snapshot / "exchange/documents").glob("*.json"))
            exchange.write_text("synthetic damage\n")
            subprocess.run([*command, "process"], env=env, check=True)
            repaired = json.loads((target / "search-handoff.json").read_bytes())
            assert repaired["generation"] == handoff["generation"] and repaired["snapshot"] != handoff["snapshot"]
            assert exchange.read_text() == "synthetic damage\n"
            subprocess.run([*command, "index"], env=env, check=True)
            subprocess.run([*command, "process"], env=env, check=True)
            profile = json.loads((root / "topic-profile.json").read_bytes())
            assert profile["search_snapshots"] == [repaired["snapshot"]]

            # Losing only the separate proof must block reuse by the independent CPU lane.
            serving = RealTopicRepository(root)
            view = serving.open_active()
            before_loss = view.overview()
            f01 = before_loss["features"]["search"]["reference"]
            space = view.embedding_space
            query = [1.0] + [0.0] * (space.dimension - 1)
            before_search = view.search(space, "documents", query, 3)
            assert before_search["status"] == "ready" and len(before_search["matches"]) == 3
            prior_snapshot = Path(repaired["snapshot"])
            prior_manifest = (prior_snapshot / "snapshot.json").read_bytes()
            proof, _ = parquet_proof_location(prior_snapshot, read_snapshot(prior_snapshot))
            proof.unlink()
            blocked = subprocess.run([*command, "index", "--job", "search_index"], env=env, text=True, capture_output=True)
            assert blocked.returncode == EXIT_TEMPORARY, blocked.stdout
            assert json.loads(blocked.stdout)["reason"] == "search_export_unverified"
            same_publication = serving.open_active().overview()
            assert same_publication["serving_publication"] == before_loss["serving_publication"]
            assert same_publication["topics"] == before_loss["topics"]
            assert same_publication["features"]["search"]["state"] == "corrupt"
            assert view.search(space, "documents", query, 3)["status"] == "corrupt"

            subprocess.run([*command, "process", "--job", "serving"], env=env, check=True)
            assert "search_snapshots" not in json.loads((root / "topic-profile.json").read_bytes())
            subprocess.run([*command, "process", "--job", "search_export"], env=env, check=True)
            reexported = json.loads((target / "search-handoff.json").read_bytes())
            assert reexported["generation"] == repaired["generation"] and reexported["snapshot"] != repaired["snapshot"]
            assert not proof.exists() and (prior_snapshot / "snapshot.json").read_bytes() == prior_manifest
            subprocess.run([*command, "index"], env=env, check=True)
            subprocess.run([*command, "process", "--job", "serving"], env=env, check=True)
            view = serving.open_active()
            recovered = view.overview()
            exact = recovered["features"]["search"]["reference"]
            assert recovered["topics"] == before_loss["topics"]
            assert exact["generation"] == f01["generation"] and exact["publication"] != f01["publication"]
            assert exact["snapshot_sha256"] != f01["snapshot_sha256"]
            assert view.search(space, "documents", query, 3)["matches"] == before_search["matches"]
            with running(create_real_preview_app(root)) as base:
                status, payload, headers = request(base, "/api/v1/topics")
                assert status == 200 and payload["dataset"] == "real" and headers["cache-control"] == "no-store"
                assert payload["data"]["items"] == []
                candidates_path = "/api/v1/topics/candidates"
                code, candidates, headers = request(base, candidates_path)
                assert code == 200 and headers["cache-control"] == "no-store"
                group, = candidates["data"]["items"]
                assert group["document_count"] == 3
                assert 0.60 <= group["min_similarity"] <= group["max_similarity"] <= 1.0
                assert candidates["similarity_threshold"] == 0.60 and candidates["dataset"] == "real"
                assert len(group["documents"]) == 3
                assert all(doc["title"] and doc["url"] is None and doc["document_id"] is None
                           for doc in group["documents"])

                rights = RightsStore(root / "rights.json")
                policy, = rights.load().policies
                display = {**policy["permissions"], "display_evidence": ["source", "doc_id", "revision_id"]}
                rights.replace({"schema_version": 1, "policies": [{**policy, "permissions": display}]})
                try:
                    code, refreshed, _ = request(base, candidates_path)
                    assert code == 200 and refreshed["candidate_generation"] == candidates["candidate_generation"]
                    redacted, = refreshed["data"]["items"]
                    assert len(redacted["documents"]) == 3
                    assert all(doc["title"] is None and doc["url"] is None for doc in redacted["documents"])
                    rights.replace({"schema_version": 1, "policies": [{**policy, "permissions": {
                        **display, "analyze": None,
                    }}]})
                    assert request(base, candidates_path)[0] == 503
                finally:
                    rights.replace({"schema_version": 1, "policies": [policy]})
                assert request(base, candidates_path)[1] == candidates
            with running(create_app(Settings(root / "event", topic_real_root=root, operations_config=config_path))) as base:
                assert request(base, "/ready")[0] == 503
                code, operations, headers = request(base, "/api/v1/operations/status")
                assert code == 200 and headers["cache-control"] == "no-store"
                components = {row["name"]: row for row in operations["components"]}
                assert components["backend"]["state"] == "healthy"
                assert components["event_serving"]["state"] == "pending"
                assert components["topic_serving"]["publication"] == recovered["serving_publication"]
                assert components["topic_serving"]["counts"] == {"documents": 3, "topics": 0}
                assert components["bronze"]["counts"] == {"input_count": 3}
                assert components["silver"]["counts"]["duplicate_count"] == 0
                assert components["topic_candidates"]["counts"] == {"candidates": 1}
                assert components["catalog"]["counts"] == {"topics": 0, "pending": 3}
                assert components["faiss"]["publication"] == exact["publication"]
                assert components["gpu"]["state"] == "unknown"
            print(json.dumps({"event": "operations_synthetic_complete", "gpu_unavailable": True, "search_repaired": True,
                              "parquet_proof_recovered": True, "http": status, "gold": handoff["generation"],
                              "candidate_groups": len(candidates["data"]["items"]), "candidate_rights_revocation": "blocked",
                              "reused_jobs": sum(item["status"] == "skipped" for item in stages)}))
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("synthetic_preview", type=Path)
    args = parser.parse_args()
    args.output.mkdir(mode=0o700, parents=True, exist_ok=False)
    scenario(args.output.resolve(), args.synthetic_preview.resolve())
