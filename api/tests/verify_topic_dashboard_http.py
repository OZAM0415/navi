"""Run a local frontend command against the saved A01 Topic and Event fixtures."""

import argparse
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from ai.contract import model_for
from ai.service import EmbeddingService, create_app as create_ai_app
from api.app import Settings, create_app
from api.tests.http_runtime import request, running
from api.tests.verify_topic_fixture_http import MOCK_TOKEN, scenarios, write_profile


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True, help="existing synthetic S01 run at its captured path")
    parser.add_argument("--event-fixture", type=Path, required=True, help="existing synthetic Event Serving run")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="frontend or browser command after --")
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("a frontend command is required after --")

    fixture = args.fixture.resolve(strict=True)
    events = args.event_fixture.resolve(strict=True)
    scenario = next(row for row, _ in scenarios(fixture) if row["active"])
    embeddings = EmbeddingService(model_for("mock"), MOCK_TOKEN)
    with TemporaryDirectory(prefix="nabi-topic-dashboard-") as temp, running(create_ai_app(embeddings)) as ai:
        deadline = monotonic() + 5
        while request(ai, "/ready")[0] != 200:
            if monotonic() >= deadline:
                raise RuntimeError("Synthetic embedding service did not become ready")
            sleep(0.01)
        settings = Settings(events / "serving", events / "index", ai_origin=ai, ai_token=MOCK_TOKEN,
                            topic_profile=write_profile(fixture, scenario, Path(temp).resolve()))
        with running(create_app(settings)) as backend:
            code, overview, _ = request(backend, "/api/v1/topics?limit=1")
            event_code, events_overview, _ = request(backend, "/api/v1/events?limit=1")
            if code != 200 or overview.get("dataset") != "mock" or overview["data"]["total"] < 1:
                raise RuntimeError("Saved Topic fixture is unavailable")
            if event_code != 200 or events_overview.get("dataset") != "mock" or not events_overview["data"]["items"]:
                raise RuntimeError("Saved Event fixture is unavailable")
            result = subprocess.run(command, check=False, env={**os.environ, "NABI_WEB_BACKEND_ORIGIN": backend,
                                                               "NABI_TOPIC_BACKEND_ORIGIN": backend})
            raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
