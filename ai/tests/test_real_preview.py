import asyncio
import http.client
import io
import json
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta

import pytest

from ai import consumer as pending_delivery
from ai import service as ai_service
from ai.consumer import PendingConsumer
from ai.contract import ContractError, encode_request, make_item, model_for
from ai.model import mock_encode
from ai.service import EmbeddingService
from ai.tests.http_peer import TOKEN
from analysis.source_rights import RightsStore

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
        service = EmbeddingService(MODEL, TOKEN, loader=lambda _: mock_encode, real_preview_token=PREVIEW_TOKEN)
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
        EmbeddingService(model, TOKEN, real_preview_token=token)


def test_http_preview_requires_explicit_server_mode_and_a_separate_token(monkeypatch):
    pytest.importorskip("fastapi")
    monkeypatch.setenv("NABI_AI_MODE", "cuda")
    monkeypatch.setenv("NABI_AI_TOKEN", TOKEN)
    monkeypatch.setenv("NABI_AI_REAL_PREVIEW_TOKEN", PREVIEW_TOKEN)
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

        monkeypatch.setenv("NABI_AI_ENABLE_REAL_PREVIEW", "1")
        preview_app = ai_service.create_app()
        async with preview_app.router.lifespan_context(preview_app):
            await asyncio.sleep(0)
            mock_body = encode_request(MODEL, "mock", [make_item(MODEL, "mock", "query", "query", TITLE)])
            assert await status(preview_app, TOKEN, real_body) == 403
            assert await status(preview_app, PREVIEW_TOKEN, mock_body) == 403
            assert await status(preview_app, PREVIEW_TOKEN, real_body) == 200
            assert await status(preview_app, TOKEN, mock_body) == 200

    asyncio.run(exercise())


def grants(permissions=None, **exception):
    source = {
        "policy_id": "fixture-base", "dataset": "real", "source": "policy-news",
        "evidence_ref": "fixture/approval", "effective_from": "2020-01-01T00:00:00Z", "expires_at": None,
        "permissions": {"embed": ["title"], "persist_vector": ["vector"]} if permissions is None else permissions,
    }
    rows = [source]
    if exception:
        rows.append({**source, "policy_id": "fixture-exception", "doc_id": DOC, "revision_id": REVISION, **exception})
    return {"schema_version": 1, "policies": rows}


class FixtureTransport:
    def __init__(self, during_send=lambda: None):
        self.deliveries = []
        self.during_send = during_send

    def send(self, model, dataset, items, *, before_send=None):
        with before_send() if before_send is not None else nullcontext():
            self.deliveries.append(json.loads(encode_request(model, dataset, items)))
        self.during_send()
        return {item.embedding_key: {
            "status": "embedded", "vector": [1.0] + [0.0] * 1023, "embedded_at": "2026-12-09T00:00:00Z",
        } for item in items}


@pytest.mark.parametrize("policy", [
    grants({"embed": ["title"]}), grants({"embed": ["body"], "persist_vector": ["vector"]}),
    grants(revoked=True), grants(expires_at=(datetime.now(UTC) - timedelta(days=1)).isoformat()),
])
def test_real_consumer_checks_both_current_grants_before_transport(tmp_path, policy):
    rights = RightsStore(tmp_path / "rights.json")
    rights.replace(policy)
    client = FixtureTransport()
    consumer = PendingConsumer(tmp_path / "state", MODEL, client, dataset="real", rights=rights)
    item = make_item(MODEL, "real", DOC, REVISION, TITLE)

    assert consumer.run([item]) == {"blocked_source_rights": 1}
    assert not consumer.path(item).exists()
    assert client.deliveries == []


def test_real_consumer_blocks_expiry_between_recording_attempt_and_transport(tmp_path, monkeypatch):
    access_ends = datetime(2026, 12, 9, tzinfo=UTC)

    class Clock:
        current = access_ends - timedelta(seconds=1)

        @classmethod
        def now(cls, tz):
            return cls.current.astimezone(tz)

    rights = RightsStore(tmp_path / "rights.json")
    rights.replace(grants(expires_at=access_ends.isoformat()))
    transport = FixtureTransport()
    consumer = PendingConsumer(tmp_path / "state", MODEL, transport, dataset="real", rights=rights)
    item = make_item(MODEL, "real", DOC, REVISION, TITLE)
    store = consumer._write

    def record_attempt(item, attempt, result):
        store(item, attempt, result)
        if result["status"] == "in_progress":
            Clock.current = access_ends

    monkeypatch.setattr(pending_delivery, "datetime", Clock)
    monkeypatch.setattr(consumer, "_write", record_attempt)
    assert consumer.run([item]) == {"blocked_source_rights": 1}
    assert transport.deliveries == []
    state = json.loads(consumer.path(item).read_bytes())
    assert state["status"] == "blocked_source_rights" and state["attempt"] == 0


def test_real_consumer_discards_vector_when_storage_grant_changes_before_response(tmp_path):
    rights = RightsStore(tmp_path / "rights.json")
    rights.replace(grants())

    def revoke_storage():
        rights.replace(grants(permissions={"embed": ["title"], "persist_vector": None}))

    client = FixtureTransport(revoke_storage)
    consumer = PendingConsumer(tmp_path / "state", MODEL, client, dataset="real", rights=rights)
    item = make_item(MODEL, "real", DOC, REVISION, TITLE)
    assert consumer.run([item]) == {"blocked_source_rights": 1}
    state = json.loads(consumer.path(item).read_bytes())
    assert state["status"] == "blocked_source_rights"
    assert "vector" not in state and TITLE not in str(state)
    assert len(client.deliveries) == 1

    rights.replace(grants())
    client.during_send = lambda: None
    assert consumer.run([item]) == {"embedded": 1}
    assert consumer.run([item]) == {"already_final": 1}
    assert consumer.path(item).is_relative_to(tmp_path / "state" / "v1" / "real" / "cuda")
    assert not (tmp_path / "state" / "v1" / "mock").exists()
    state = json.loads(consumer.path(item).read_bytes())
    assert (state["source"], state["dataset"], state["inference_mode"]) == ("policy-news", "real", "cuda")
    assert state["vector"][:2] == [1.0, 0.0]
    assert TITLE not in str(state)


def revoke_before_request_write(monkeypatch, revoke):
    """Substitute the wire only. urllib still builds and sends the real request."""
    writes = []

    class Socket:
        def sendall(self, data):
            writes.append(data)
            raise ConnectionResetError("synthetic transport stopped")

        def close(self):
            pass

    def connect(connection):
        revoke()
        connection.sock = Socket()

    monkeypatch.setattr(http.client.HTTPConnection, "connect", connect)
    return writes


def test_real_consumer_blocks_revocation_committed_during_connect(tmp_path, monkeypatch):
    rights = RightsStore(tmp_path / "rights.json")
    rights.replace(grants())
    writes = revoke_before_request_write(monkeypatch, lambda: rights.replace(grants(revoked=True)))
    client = pending_delivery.EmbeddingClient("http://synthetic.invalid", TOKEN)
    consumer = PendingConsumer(tmp_path / "state", MODEL, client, dataset="real", rights=rights)
    item = make_item(MODEL, "real", DOC, REVISION, TITLE)

    counts = consumer.run([item])

    assert writes == []
    assert counts == {"blocked_source_rights": 1}
    state = json.loads(consumer.path(item).read_bytes())
    assert state["status"] == "blocked_source_rights" and state["attempt"] == 0


def test_real_socket_write_holds_rights_and_response_allows_revocation(tmp_path, monkeypatch):
    rights = RightsStore(tmp_path / "rights.json")
    rights.replace(grants())
    item = make_item(MODEL, "real", DOC, REVISION, TITLE)
    written = bytearray()

    class Socket:
        def sendall(self, data):
            with pytest.raises(BlockingIOError):
                with rights.locked(exclusive=True, blocking=False):
                    pytest.fail("policy replacement acquired the write lock during transmission")
            written.extend(data)

        def makefile(self, *_):
            with rights.locked(exclusive=True, blocking=False):
                pass
            rights.replace(grants(permissions={"embed": ["title"], "persist_vector": None}))
            body = json.dumps({
                **MODEL.identity(), "dataset": "real", "dimension": 1024, "inference_mode": "cuda",
                "inference_ms": 0, "results": [{
                    **item.link(), "status": "embedded", "vector": [1.0] + [0.0] * 1023,
                    "embedded_at": "2026-12-09T00:00:00Z",
                }],
            }).encode()
            return io.BytesIO(f"HTTP/1.1 200 OK\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)

        def close(self):
            pass

    def connect(connection):
        connection.sock = Socket()

    monkeypatch.setattr(http.client.HTTPConnection, "connect", connect)
    client = pending_delivery.EmbeddingClient("http://synthetic.invalid", TOKEN)
    consumer = PendingConsumer(tmp_path / "state", MODEL, client, dataset="real", rights=rights)

    assert consumer.run([item]) == {"blocked_source_rights": 1}
    assert TITLE.encode() in written
    state = json.loads(consumer.path(item).read_bytes())
    assert state["status"] == "blocked_source_rights" and "vector" not in state
