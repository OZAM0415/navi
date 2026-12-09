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

from api.real_preview import create_real_preview_app
from api.tests.http_runtime import request, running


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
            with running(create_real_preview_app(root)) as base:
                status, payload, headers = request(base, "/api/v1/topics")
                assert status == 200 and payload["dataset"] == "real" and headers["cache-control"] == "no-store"
            print(json.dumps({"event": "operations_synthetic_complete", "gpu_unavailable": True, "search_repaired": True, "http": status,
                              "gold": handoff["generation"], "reused_jobs": sum(item["status"] == "skipped" for item in stages)}))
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
