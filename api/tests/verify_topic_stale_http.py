"""Verify same-publication fallback in Chrome with an isolated v2 Topic fixture."""

import argparse
from collections.abc import Iterator
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.parse import urlencode

from analysis.topic_serving_store import binding
from api.app import Settings, create_app
from api.tests.http_runtime import request, running
from api.tests.topic_fixture import TopicFixture, topic_fixture


ROOT = Path(__file__).resolve().parents[2]
DETAIL = "/api/v1/topics/topic-a"
READY = "STALE_HTTP_ANCHOR_READY"


@contextmanager
def static_frontend(script: Path, backend: str, port: int) -> Iterator[str]:
    origin = f"http://127.0.0.1:{port}"
    env = {**os.environ, "HOST": "127.0.0.1", "PORT": str(port), "NABI_WEB_BACKEND_ORIGIN": backend}
    with subprocess.Popen(["node", str(script)], env=env) as process:
        try:
            until = monotonic() + 10
            while process.poll() is None and monotonic() < until:
                try:
                    if request(origin, "/healthz")[0] == 200:
                        break
                except OSError:
                    pass
                sleep(0.05)
            else:
                raise RuntimeError("Local static frontend did not become ready")
            yield origin
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()


def enable_fallback(fixture: TopicFixture, backend: str, baseline: dict) -> None:
    reference = {key: baseline[key] for key in ("serving_generation", "serving_publication")}
    # Change the independent F01 binding so the writer promotes a different S01 publication under the same G01.
    fixture.features["search"] = binding("unavailable")
    replacement = fixture.republish()
    code, current, _ = request(backend, DETAIL)
    assert code == 200 and current["stale"] is False
    assert current["topic_gold_generation"] == baseline["topic_gold_generation"]
    assert current["serving_publication"] == replacement.publication != reference["serving_publication"]

    (fixture.folder / "topics.jsonl").write_bytes(b"damaged synthetic core table\n")
    for path, query in ((DETAIL, reference), (DETAIL + "/industries", {**reference, "max_hops": 2})):
        code, fallback, headers = request(backend, f"{path}?{urlencode(query)}")
        assert code == 200 and headers["Cache-Control"] == "no-store" and fallback["stale"] is True
        assert all(fallback[key] == value for key, value in reference.items())
    print("PASS same-publication fallback for actual pinned Backend detail and industry GETs", flush=True)


def verify_browser(origin: str, output: Path, fixture: TopicFixture, backend: str, baseline: dict) -> int:
    command = ["node", str(ROOT / "web/scripts/topic-browser-smoke.mjs"), origin, str(output), "stale-http"]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True) as browser:
        assert browser.stdin is not None and browser.stdout is not None
        ready = False
        try:
            for line in browser.stdout:
                if line.strip() == READY:
                    assert not ready, "Unexpected repeated stale regression handshake"
                    enable_fallback(fixture, backend, baseline)
                    browser.stdin.write("proceed\n")
                    browser.stdin.flush()
                    ready = True
                else:
                    print(line, end="", flush=True)
        finally:
            browser.stdin.close()
        code = browser.wait()
        if not code and not ready:
            raise RuntimeError("Browser exited without exercising the fallback")
        return code


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     epilog="Start Chrome on the loopback NABI_CHROME_DEBUG_URL first (default port 9225).")
    parser.add_argument("--port", type=int, required=True, help="unused loopback port for the static frontend")
    parser.add_argument("--output", type=Path, required=True, help="directory for the Chrome report")
    parser.add_argument("--frontend", type=Path, default=ROOT / "web/serve.mjs",
                        help="static server script beside the DEMO-enabled dist directory")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")

    with TemporaryDirectory(prefix="nabi-topic-stale-") as temp:
        root = Path(temp)
        fixture = topic_fixture(root / "topic", version=2)
        app = create_app(Settings(root / "event"), topic_repository=fixture.repository)
        with running(app) as backend, static_frontend(args.frontend.resolve(strict=True), backend, args.port) as origin:
            code, baseline, _ = request(origin, DETAIL)
            assert code == 200 and baseline["dataset"] == "mock" and baseline["stale"] is False
            assert baseline["serving_generation"] == fixture.generation
            assert baseline["serving_publication"] == fixture.publication and fixture.publication is not None
            return verify_browser(origin, args.output, fixture, backend, baseline)


if __name__ == "__main__":
    raise SystemExit(main())
