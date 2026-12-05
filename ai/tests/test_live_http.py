"""Uvicorn/FastAPI integration over an actual loopback socket."""
import json
import socket
import time
from threading import Event, Thread
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

import pytest

from ai.consumer import EmbeddingClient, PendingConsumer
from ai.contract import encode_request, make_item, model_for
from ai.model import mock_encode
from ai.service import EmbeddingService, create_app
from ai.tests.http_peer import PATH, TOKEN

MODEL = model_for("mock")


def wait_until(predicate, timeout=5):
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() >= deadline:
            pytest.fail("Timed out waiting for test server state")
        time.sleep(0.01)


def test_uvicorn_readiness_timeout_and_pending_restart(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    uvicorn = pytest.importorskip("uvicorn")
    model_loading, load_release = Event(), Event()
    slow, inference_started, inference_release = Event(), Event(), Event()

    def encode(texts):
        if slow.is_set():
            inference_started.set()
            inference_release.wait(5)
        return mock_encode(texts)

    def load(_):
        model_loading.set()
        load_release.wait(5)
        return encode

    service = EmbeddingService(MODEL, TOKEN, timeout=0.3, loader=load)
    server = uvicorn.Server(uvicorn.Config(create_app(service), access_log=False, log_config=None))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
        opener = build_opener(ProxyHandler({}))
        worker = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        worker.start()
        doc = make_item(MODEL, "mock", "http-doc", "first", "합성 문서")
        next_revision = make_item(MODEL, "mock", "http-doc", "second", "합성 문서 갱신")

        def request(path, documents=None):
            data = encode_request(MODEL, "mock", documents) if documents else None
            headers = {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"}
            try:
                with opener.open(Request(origin + path, data=data, headers=headers), timeout=2) as response:
                    return response.status, json.load(response)
            except HTTPError as error:
                with error:
                    return error.code, json.load(error)

        try:
            wait_until(lambda: server.started and model_loading.is_set())
            assert request("/health") == (200, {"status": "alive"})
            status, readiness = request("/ready")
            assert status == 503 and readiness["error_code"] == "loading"
            assert request(PATH, [doc]) == (503, {"error_code": "loading"})

            load_release.set()
            wait_until(lambda: request("/ready")[0] == 200)
            client = EmbeddingClient(origin, TOKEN)
            assert len(client.send(MODEL, "mock", [doc])) == 1
            assert set(client.send(MODEL, "mock", [doc, next_revision])) == {
                doc.embedding_key, next_revision.embedding_key,
            }
            assert request(PATH, [doc, doc]) == (422, {"error_code": "invalid_or_duplicate_embedding_key"})

            slow.set()
            assert request(PATH, [doc]) == (503, {"error_code": "inference_timeout"})
            assert request(PATH, [doc]) == (429, {"error_code": "inference_busy"})
            assert inference_started.is_set()
            inference_release.set()
            wait_until(lambda: service.active.done())
            inference_release.clear()

            pending = PendingConsumer(tmp_path, MODEL, EmbeddingClient(origin, TOKEN, timeout=0.05))
            assert pending.run([doc]) == {"retryable_error": 1}
            failed = json.loads(pending.path(doc).read_text())
            assert failed["error_code"] == "http_transport_error"
            assert pending.run([doc]) == {"deferred": 1}

            slow.clear()
            inference_release.set()
            wait_until(lambda: service.active.done())
            monkeypatch.setattr(time, "time", lambda: failed["next_attempt_at_epoch"] + 1)
            resumed = PendingConsumer(tmp_path, MODEL, client)
            resumed.write(next_revision, 1, {"status": "in_progress"})
            assert resumed.run([doc, next_revision]) == {"embedded": 2}
            assert resumed.run([doc, next_revision]) == {"already_final": 2}
            saved = [json.loads(path.read_text()) for path in tmp_path.rglob("*.json")]
            assert len(saved) == 2 and all(row["attempt"] == 2 for row in saved)
        finally:
            load_release.set()
            inference_release.set()
            server.should_exit = True
            worker.join(timeout=7)
            assert not worker.is_alive()
