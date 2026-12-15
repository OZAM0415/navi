import asyncio
import json

import pytest

from ai import consumer as pending_delivery
from ai import service as ai_service
from ai.consumer import DeliveryError, PendingConsumer
from ai.contract import ContractError, encode_request, make_item, model_for
from ai.model import mock_encode
from ai.service import EmbeddingService
from ai.tests.http_peer import TOKEN

MODEL = model_for("cuda")
PREVIEW_TOKEN = "synthetic-preview-token"
DOC = "d" * 64
REVISION = "a" * 64
TITLE = "합성 정책 제목"


def request_body():
    item = make_item(MODEL, "real", DOC, REVISION, TITLE)
    return encode_request(MODEL, "real", [item])


def test_real_service_requires_the_dedicated_credential_and_document_title():
    async def exercise():
        service = EmbeddingService(MODEL, TOKEN, loader=lambda _: mock_encode, real_document_token=PREVIEW_TOKEN)
        await service.start()
        real_access = service.authorize(f"Bearer {PREVIEW_TOKEN}")
        mock_access = service.authorize(f"Bearer {TOKEN}")
        body = request_body()
        with pytest.raises(ContractError, match="dataset_forbidden"):
            await service.embed(body, real_preview=mock_access)
        request = json.loads(body)
        assert request["source"] == "policy-news"
        assert set(request["items"][0]) == {"doc_id", "revision_id", "embedding_key", "title"}
        for changed in (
            {**request, "source": "other"},
            {**request, "dataset": "mock"},
            {**request, "items": [{**request["items"][0], "text": "unrelated query"}]},
            {**request, "items": [{**request["items"][0], "doc_id": "search-query"}]},
        ):
            with pytest.raises(ContractError):
                await service.embed(json.dumps(changed).encode(), real_preview=real_access)
        result = await service.embed(body, real_preview=real_access)
        assert result["dataset"] == "real"
        assert result["results"][0]["status"] == "embedded"

    asyncio.run(exercise())


@pytest.mark.parametrize("model,token", [(model_for("cpu"), PREVIEW_TOKEN), (MODEL, TOKEN)])
def test_real_service_refuses_cpu_and_shared_token(model, token):
    with pytest.raises(ValueError):
        EmbeddingService(model, TOKEN, real_document_token=token)


@pytest.mark.parametrize("legacy", [False, True])
def test_http_documents_use_a_separate_token(monkeypatch, legacy):
    pytest.importorskip("fastapi")
    monkeypatch.setenv("NABI_AI_MODE", "cuda")
    monkeypatch.setenv("NABI_AI_TOKEN", TOKEN)
    monkeypatch.delenv("NABI_AI_REAL_DOCUMENT_TOKEN", raising=False)
    monkeypatch.delenv("NABI_AI_REAL_PREVIEW_TOKEN", raising=False)
    monkeypatch.delenv("NABI_AI_ENABLE_REAL_PREVIEW", raising=False)

    async def mock_start(service):
        service.encoder = mock_encode

    monkeypatch.setattr(EmbeddingService, "start", mock_start)

    async def status(app, token, body):
        messages = []

        async def send(message):
            messages.append(message)

        async def receive():
            return {"type": "http.request", "body": body}

        await app({
            "type": "http", "method": "POST", "path": "/internal/v1/embeddings", "root_path": "",
            "http_version": "1.1", "scheme": "http", "query_string": b"", "headers": [
                (b"authorization", f"Bearer {token}".encode()), (b"content-type", b"application/json"),
            ],
        }, receive, send)
        return messages[0]["status"]

    async def exercise():
        default_app = ai_service.create_app()
        real_body = request_body()
        assert await status(default_app, PREVIEW_TOKEN, real_body) == 401
        assert await status(default_app, TOKEN, real_body) == 403

        if legacy:
            monkeypatch.setenv("NABI_AI_REAL_PREVIEW_TOKEN", PREVIEW_TOKEN)
            monkeypatch.setenv("NABI_AI_ENABLE_REAL_PREVIEW", "1")
        else:
            monkeypatch.setenv("NABI_AI_REAL_DOCUMENT_TOKEN", PREVIEW_TOKEN)
        document_app = ai_service.create_app()
        async with document_app.router.lifespan_context(document_app):
            await asyncio.sleep(0)
            mock_body = encode_request(MODEL, "mock", [make_item(MODEL, "mock", "query", "query", TITLE)])
            assert await status(document_app, TOKEN, real_body) == 403
            assert await status(document_app, PREVIEW_TOKEN, mock_body) == 403
            assert await status(document_app, PREVIEW_TOKEN, real_body) == 200
            assert await status(document_app, TOKEN, mock_body) == 200

    asyncio.run(exercise())


class FixtureTransport:
    def __init__(self):
        self.deliveries = []

    def verify_document_access(self, model):
        assert model == MODEL

    def send(self, model, dataset, items):
        self.deliveries.append(json.loads(encode_request(model, dataset, items)))
        return {item.embedding_key: {
            "status": "embedded", "vector": [1.0] + [0.0] * 1023, "embedded_at": "2026-12-09T00:00:00Z",
        } for item in items}


def test_dry_run_recovers_legacy_blocks_and_reuses_existing_vectors(tmp_path):
    transport = FixtureTransport()
    consumer = PendingConsumer(tmp_path / "state", MODEL, transport, dataset="real")
    complete = make_item(MODEL, "real", DOC, REVISION, TITLE)
    recover = make_item(MODEL, "real", "e" * 64, REVISION, TITLE)
    assert consumer.run([complete]) == {"embedded": 1}
    consumer.write(recover, 0, {"status": "blocked_source_rights"})
    before = {item: consumer.path(item).read_bytes() for item in (complete, recover)}
    assert consumer.inspect([complete, recover]) == {
        "already_final": 1, "already_embedded": 1, "would_embed": 1, "recoverable_blocked_state": 1,
    }
    assert len(transport.deliveries) == 1
    assert all(consumer.path(item).read_bytes() == data for item, data in before.items())
    assert consumer.run([complete, recover]) == {"embedded": 1, "already_final": 1}
    assert len(transport.deliveries) == 2
    assert consumer.inspect([complete, recover]) == {"already_final": 2, "already_embedded": 2}
    record = json.loads(consumer.path(recover).read_bytes())
    assert record["attempt"] == 1 and record["source"] == "policy-news" and "title" not in record
    assert consumer.path(complete).read_bytes() == before[complete]
    assert not (tmp_path / "state" / "v1" / "mock").exists()


@pytest.mark.parametrize(("field", "invalid"), [
    ("vector", [0.0] * 1024), ("dimension", 1023), ("inference_mode", "cpu"),
    ("source", "mock"), ("revision_id", "b" * 64),
])
def test_real_consumer_rejects_mismatched_or_invalid_existing_state(tmp_path, field, invalid):
    client = FixtureTransport()
    consumer = PendingConsumer(tmp_path, MODEL, client, dataset="real")
    item = make_item(MODEL, "real", DOC, REVISION, TITLE)
    assert consumer.run([item]) == {"embedded": 1}
    saved = consumer.path(item)
    forged = json.loads(saved.read_bytes())
    forged[field] = invalid
    saved.write_text(json.dumps(forged))
    before = saved.read_bytes()

    with pytest.raises(ValueError, match="embedding_state_"):
        consumer.inspect([item])
    with pytest.raises(ValueError, match="embedding_state_"):
        consumer.run([item])
    assert len(client.deliveries) == 1 and saved.read_bytes() == before


def test_real_retry_preserves_identity_and_backoff_without_a_policy_file(tmp_path, monkeypatch):
    client = FixtureTransport()
    consumer = PendingConsumer(tmp_path, MODEL, client, dataset="real")
    item = make_item(MODEL, "real", DOC, REVISION, TITLE)
    now = [100.0]
    monkeypatch.setattr(pending_delivery.time, "time", lambda: now[0])

    def temporarily_unavailable(model, dataset, items):
        assert model == MODEL and dataset == "real" and items == [item]
        raise DeliveryError("http_503", True, retry_after=20)

    with monkeypatch.context() as outage:
        outage.setattr(client, "send", temporarily_unavailable)
        assert consumer.run([item]) == {"retryable_error": 1}
    state = json.loads(consumer.path(item).read_bytes())
    assert state["next_attempt_at_epoch"] == 120.0 and state["attempt"] == 1
    assert consumer.run([item]) == {"deferred": 1} and client.deliveries == []
    now[0] = 121.0
    assert consumer.run([item]) == {"embedded": 1}
    assert client.deliveries[0]["items"][0]["embedding_key"] == item.embedding_key
    assert json.loads(consumer.path(item).read_bytes())["attempt"] == 2
