import asyncio
import builtins
import json
import math
import sys
import time
from threading import Event
from types import ModuleType

import pytest

from ai.consumer import EmbeddingClient, PendingConsumer, validate_response
from ai.contract import (
    DIMENSION, MAX_BODY, MAX_ITEMS, MAX_TOKENS, ContractError, encode_request, make_item, model_for,
    parse_request, vector_norm,
)
from ai.model import ModelUnavailable, mock_encode
from ai.service import EmbeddingService, create_app
from ai.tests.http_peer import TOKEN, peer

MODEL = model_for("mock")


def item(doc_id="doc-1", revision_id="rev-1", text="합성 문서"):
    return make_item(MODEL, "mock", doc_id, revision_id, text)


def payload(*items):
    return encode_request(MODEL, "mock", list(items))


def test_single_and_batch_correlation():
    async def exercise():
        service = EmbeddingService(MODEL, TOKEN)
        await service.start()
        assert service.readiness()["status"] == "ready"
        first, second = item(), item("doc-2", text="다른 표제")
        single = await service.embed(payload(first))
        batch = await service.embed(payload(first, second))
        batch["results"].reverse()
        parsed = validate_response(MODEL, "mock", [first, second], batch)
        assert len(parsed[first.embedding_key]["vector"]) == DIMENSION
        assert math.isclose(vector_norm(parsed[first.embedding_key]["vector"]), 1)
        assert parsed[first.embedding_key]["vector"] == single["results"][0]["vector"]
        assert parsed[first.embedding_key]["vector"] != parsed[second.embedding_key]["vector"]
        batch["results"][0]["revision_id"] = "invalid"
        with pytest.raises(ValueError, match="response_document_mismatch"):
            validate_response(MODEL, "mock", [first, second], batch)

    asyncio.run(exercise())


def test_per_item_length_and_invalid_vector():
    async def exercise():
        service = EmbeddingService(MODEL, TOKEN)
        await service.start()
        batch = await service.embed(payload(item(), item("long", text="ab " * MAX_TOKENS)))
        assert [row["status"] for row in batch["results"]] == ["embedded", "permanent_error"]
        assert batch["results"][1]["error_code"] == "input_too_long"
        service.encoder = lambda texts: [[0.0] * DIMENSION, [math.nan] * DIMENSION]
        failed = await service.embed(payload(item(), item("nan")))
        assert {row["error_code"] for row in failed["results"]} == {"invalid_model_vector"}

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "body,status", [
        (b"?" * (MAX_BODY + 1), 413), (b"{broken", 400), (b'{"a":1,"a":2}', 400),
        (payload(item(), item()), 422), (payload(item()).replace(b'"schema_version":1', b'"schema_version":true'), 422),
        (payload(item()).replace(b'"mock-v1"', b'"wrong"'), 409),
        (payload(item()).replace(b'"dataset":"mock"', b'"dataset":"real"'), 403),
        (payload(*(item(f"doc-{index}") for index in range(MAX_ITEMS + 1))), 422),
    ],
)
def test_rejects_bad_requests(body, status):
    with pytest.raises(ContractError) as error:
        parse_request(MODEL, body)
    assert error.value.status == status


@pytest.mark.parametrize("vector", [[math.inf] * DIMENSION, [0] * DIMENSION, [1], [True] * DIMENSION])
def test_requires_finite_nonzero_vector(vector):
    with pytest.raises(ValueError):
        vector_norm(vector)


def test_timeout_holds_slot_until_compute_finishes():
    started, release = Event(), Event()

    def wait(texts):
        started.set()
        release.wait(2)
        return mock_encode(texts)

    async def exercise():
        service = EmbeddingService(MODEL, TOKEN, timeout=0.02, loader=lambda _: wait)
        await service.start()
        try:
            with pytest.raises(ContractError, match="inference_timeout"):
                await service.embed(payload(item()))
            assert started.is_set()
            with pytest.raises(ContractError) as error:
                await service.embed(payload(item("doc-2")))
            assert error.value.status == 429
        finally:
            release.set()
            await service.active

    asyncio.run(exercise())


def test_cuda_failure_is_reported_without_cpu_fallback():
    def unavailable(mode):
        assert mode.inference_mode == "cuda"
        raise ModelUnavailable("cuda_unavailable")

    service = EmbeddingService(model_for("cuda"), TOKEN, loader=unavailable)
    asyncio.run(service.start())
    assert service.readiness()["error_code"] == "cuda_unavailable"
    assert service.encoder is None


def test_model_import_failure_reports_sanitized_stage_and_traceback(monkeypatch, caplog):
    sensitive = f"Bearer {TOKEN} private-path=/private/secret"
    real_import = builtins.__import__

    def failing_import(name, *args, **kwargs):
        if name == "transformers":
            raise KeyError(sensitive)
        return real_import(name, *args, **kwargs)

    monkeypatch.setitem(sys.modules, "torch", ModuleType("torch"))
    monkeypatch.setattr(builtins, "__import__", failing_import)
    service = EmbeddingService(model_for("cuda"), TOKEN)
    asyncio.run(service.start())

    assert service.readiness()["error_code"] == "model_initialization_failed"
    record, = caplog.records
    entry = json.loads(record.message)
    assert entry["event"] == "model_unavailable"
    assert entry["stage"] == "transformers_import"
    assert entry["exception_type"] == "KeyError"
    assert [frame["function"] for frame in entry["traceback"][0]["frames"]][-1] == "failing_import"
    assert all("/" not in frame["file"] for frame in entry["traceback"][0]["frames"])
    assert TOKEN not in record.message and "private-path" not in record.message


def test_http_retry_and_persistent_dedup(tmp_path, monkeypatch):
    now = time.time()
    with peer(first_failure=429) as (url, calls):
        first = item()
        queue = PendingConsumer(tmp_path, MODEL, EmbeddingClient(url, TOKEN))
        assert queue.run([first]) == {"retryable_error": 1}
        failure = json.loads(queue.path(first).read_text())
        assert failure["next_attempt_at_epoch"] >= now + 9
        assert queue.run([first]) == {"deferred": 1}
        monkeypatch.setattr(time, "time", lambda: now + 12)
        assert queue.run([first]) == {"embedded": 1}
        assert queue.run([first]) == {"already_final": 1}
        assert len(calls) == 2
        assert calls[0]["items"][0]["embedding_key"] == calls[1]["items"][0]["embedding_key"]
        record = json.loads(queue.path(first).read_text())
        assert record["status"] == "embedded" and record["attempt"] == 2
        assert "text" not in record
        assert len(list(tmp_path.rglob("*.json"))) == 1


def test_interrupted_attempt_recovers(tmp_path):
    with peer() as (url, calls):
        queue = PendingConsumer(tmp_path, MODEL, EmbeddingClient(url, TOKEN))
        first = item()
        queue.write(first, 1, {"status": "in_progress"})
        assert queue.run([first]) == {"embedded": 1}
        assert json.loads(queue.path(first).read_text())["attempt"] == 2
        assert len(calls) == 1


def test_http_timeout_preserves_retry_state(tmp_path):
    with peer(first_delay=0.15) as (url, calls):
        queue = PendingConsumer(tmp_path, MODEL, EmbeddingClient(url, TOKEN, timeout=0.05))
        first = item()
        assert queue.run([first]) == {"retryable_error": 1}
        stored = json.loads(queue.path(first).read_text())
        assert stored["error_code"] == "http_transport_error" and stored["attempt"] == 1
        assert len(calls) == 1


@pytest.mark.parametrize("mode", ["cpu", "cuda"])
def test_real_data_enrollment_is_still_blocked(mode):
    model = model_for(mode)
    record = make_item(model, "real", "denied", "rev-1", "합성 문장")
    with pytest.raises(ContractError, match="dataset_forbidden"):
        parse_request(model, encode_request(model, "real", [record]))


def test_http_unauthorized_is_terminal(tmp_path):
    with peer() as (url, calls):
        queue = PendingConsumer(tmp_path, MODEL, EmbeddingClient(url, "wrong"))
        first = item()
        assert queue.run([first]) == {"permanent_error": 1}
        assert json.loads(queue.path(first).read_text())["error_code"] == "http_401"
        assert queue.run([first]) == {"already_final": 1}
        assert not calls


def test_fastapi_routes_when_runtime_is_available():
    pytest.importorskip("fastapi", reason="AI web dependencies require installation approval")
    service = EmbeddingService(MODEL, TOKEN)
    app = create_app(service)

    async def request(path, body=b"", headers=()):
        messages, reads = [], 0

        async def send(message):
            messages.append(message)

        async def receive():
            nonlocal reads
            reads += 1
            return {"type": "http.request", "body": body} if reads == 1 else {"type": "http.disconnect"}

        scope = {
            "type": "http", "method": "GET" if path in {"/health", "/ready"} else "POST", "path": path,
            "root_path": "", "http_version": "1.1", "scheme": "http", "query_string": b"", "headers": list(headers),
        }
        await app(scope, receive, send)
        return messages[0]["status"], json.loads(messages[-1]["body"])

    async def exercise():
        async with app.router.lifespan_context(app):
            assert (await request("/health"))[0] == 200
            async with asyncio.timeout(2):
                while service.encoder is None:
                    await asyncio.sleep(0.01)
            assert (await request("/ready"))[1]["status"] == "ready"
            path = "/internal/v1/embeddings"
            assert (await request(path, payload(item())))[0] == 401
            auth = [(b"authorization", f"Bearer {TOKEN}".encode())]
            assert (await request(path, payload(item()), auth))[0] == 415
            headers = auth + [(b"content-type", b"application/json")]
            assert (await request(path, b"0" * (MAX_BODY + 1), headers))[0] == 413
            status, data = await request(path, payload(item()), headers)
            assert status == 200 and data["results"][0]["status"] == "embedded"

            def fail_loading(_):
                raise OSError("sensitive startup failure details")

            service.loader = fail_loading
            await service.start()
            assert (await request("/health")) == (200, {"status": "alive"})
            status, readiness = await request("/ready")
            assert status == 503 and readiness["error_code"] == "model_files_unavailable"
            assert "sensitive" not in json.dumps(readiness)
            assert await request(path, payload(item()), headers) == (503, {"error_code": "model_files_unavailable"})

    asyncio.run(exercise())
