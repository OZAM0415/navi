"""Durable, single-writer consumption of approved Silver embedding items."""
import fcntl
import json
import math
import os
import tempfile
import time
from collections import Counter
from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager, ExitStack, contextmanager
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from functools import partial
from hashlib import sha256
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPHandler, HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener

from ai.contract import (
    DIMENSION, MAX_BODY, MAX_ITEMS, REAL_PREVIEW_SOURCE, REAL_PROFILE_SOURCE, REAL_QUERY_SOURCE,
    ContractError, Item, Model, encode_request,
    load_json, make_item, model_for, utc_now, validate_silver_ids, vector_norm,
)

if TYPE_CHECKING:
    from analysis.source_rights import RightsSnapshot, RightsStore

MAX_RESPONSE = 2 * 1024 * 1024
MAX_ATTEMPTS = 5
SendGuard = Callable[[], AbstractContextManager[None]]


class DeliveryError(Exception):
    def __init__(self, code: str, retryable: bool, retry_after: float = 0) -> None:
        super().__init__(code)
        self.retryable = retryable
        self.retry_after = retry_after


class RejectRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class HandoffRejected(Exception):
    """Keep authorization errors distinct from socket errors urllib wraps as URLError."""

    def __init__(self, error: OSError) -> None:
        super().__init__(str(error))
        self.error = error


class _GuardedConnection:
    def __init__(self, *args, before_send: SendGuard, **kwargs) -> None:
        self.before_send = before_send
        super().__init__(*args, **kwargs)

    def send(self, data) -> None:
        if self.sock is None:
            self.connect()
        # The HTTP client can write headers and body separately. Check both writes,
        # after connection setup and under the same lock used by policy replacement.
        with ExitStack() as stack:
            try:
                stack.enter_context(self.before_send())
            except OSError as error:
                raise HandoffRejected(error) from error
            super().send(data)


class _GuardedHTTPConnection(_GuardedConnection, HTTPConnection):
    pass


class _GuardedHTTPSConnection(_GuardedConnection, HTTPSConnection):
    pass


def guarded_opener(before_send: SendGuard):
    class GuardedHTTPHandler(HTTPHandler):
        def http_open(self, request):
            return self.do_open(partial(_GuardedHTTPConnection, before_send=before_send), request)

    class GuardedHTTPSHandler(HTTPSHandler):
        def https_open(self, request):
            return self.do_open(partial(_GuardedHTTPSConnection, before_send=before_send), request)

    return build_opener(ProxyHandler({}), RejectRedirects(), GuardedHTTPHandler(), GuardedHTTPSHandler())


def retry_seconds(header: str | None) -> float:
    if not header:
        return 0
    try:
        return float(int(header)) if header.isdecimal() else max(
            0, (parsedate_to_datetime(header).astimezone(UTC) - datetime.now(UTC)).total_seconds()
        )
    except (TypeError, ValueError, OverflowError):
        return 0


class EmbeddingClient:
    def __init__(self, base_url: str, token: str, timeout: float = 25) -> None:
        address = urlsplit(base_url)
        if (address.scheme not in ("http", "https") or not address.hostname or address.username
                or address.password or address.query or address.fragment or address.path not in ("", "/")):
            raise ValueError("Expected an HTTP service origin without credentials, query, or path")
        if not token:
            raise ValueError("NABI_AI_TOKEN is required")
        self.url = base_url.rstrip("/") + "/internal/v1/embeddings"
        self.token, self.timeout = token, timeout
        self.opener = build_opener(ProxyHandler({}), RejectRedirects())

    def send(
        self, model: Model, dataset: str, items: list[Item], *, before_send: SendGuard | None = None,
    ) -> dict[str, dict]:
        if dataset == "real" and before_send is None:
            raise ValueError("Real document delivery requires a rights guard")
        return self._send(model, dataset, items, REAL_PREVIEW_SOURCE, before_send=before_send)[0]

    def send_query(self, model: Model, items: list[Item]) -> dict[str, dict]:
        return self._send(model, "real", items, REAL_QUERY_SOURCE)[0]

    def send_profiles(
        self, model: Model, items: list[Item], *, before_send: SendGuard,
    ) -> tuple[dict[str, dict], str, str]:
        return self._send(model, "real", items, REAL_PROFILE_SOURCE, before_send=before_send)

    def _send(
        self, model: Model, dataset: str, items: list[Item], source: str, *, before_send: SendGuard | None = None,
    ) -> tuple[dict[str, dict], str, str]:
        request_body = encode_request(model, dataset, items, real_source=source)
        request = Request(
            self.url, data=request_body, method="POST",
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"},
        )
        if before_send is not None and (not math.isfinite(self.timeout) or self.timeout <= 0):
            raise ValueError("Guarded HTTP writes require a finite positive timeout")
        opener = guarded_opener(before_send) if before_send is not None else self.opener
        try:
            with opener.open(request, timeout=self.timeout) as response:
                body = response.read(MAX_RESPONSE + 1)
        except HandoffRejected as error:
            raise error.error from None
        except HTTPError as error:
            with error:
                status = error.code
                retry = status in {408, 429, 500, 502, 503, 504}
                raise DeliveryError(f"http_{status}", retry, retry_seconds(error.headers.get("Retry-After"))) from error
        except (OSError, HTTPException) as error:
            raise DeliveryError("http_transport_error", True) from error
        try:
            if len(body) > MAX_RESPONSE:
                raise ValueError("oversized_response")
            return validate_response(model, dataset, items, load_json(body)), sha256(request_body).hexdigest(), sha256(body).hexdigest()
        except (ValueError, OverflowError) as error:
            raise DeliveryError("invalid_response", True) from error


def validate_response(model: Model, dataset: str, items: list[Item], data: dict) -> dict[str, dict]:
    identity = {**model.identity(), "dataset": dataset, "dimension": DIMENSION, "inference_mode": model.inference_mode}
    if any(type(data.get(field)) is not type(value) or data[field] != value for field, value in identity.items()):
        raise ValueError("response_identity_mismatch")
    elapsed = data.get("inference_ms")
    if type(elapsed) not in (float, int) or not math.isfinite(elapsed) or elapsed < 0:
        raise ValueError("invalid_inference_time")
    expected = {item.embedding_key: item for item in items}
    results = data.get("results")
    if not isinstance(results, list) or len(results) != len(expected):
        raise ValueError("response_count_mismatch")
    validated = {}
    for result in results:
        key = result.get("embedding_key") if isinstance(result, dict) else None
        if not isinstance(key, str) or key in validated or key not in expected:
            raise ValueError("unexpected_embedding_key")
        link = expected[key].link()
        if any(result.get(field) != value for field, value in link.items()):
            raise ValueError("response_document_mismatch")
        status = result.get("status")
        if status == "embedded":
            embedded_at = result.get("embedded_at")
            if not isinstance(embedded_at, str) or not embedded_at.endswith(("+00:00", "Z")):
                raise ValueError("invalid_embedding_timestamp")
            datetime.fromisoformat(embedded_at)
            if not math.isclose(vector_norm(result.get("vector")), 1, abs_tol=1e-5):
                raise ValueError("unnormalized_result")
            validated[key] = {"status": status, "embedded_at": embedded_at, "vector": result["vector"]}
        elif status in ("retryable_error", "permanent_error"):
            code = result.get("error_code")
            if code not in ("input_too_long", "invalid_model_vector"):
                code = "item_error"
            validated[key] = {"status": status, "error_code": code}
        else:
            raise ValueError("unexpected_result_status")
    return validated


class _RevokedDelivery(PermissionError):
    def __init__(self, keys: set[str]) -> None:
        super().__init__("embedding_rights_unavailable")
        self.keys = keys


class PendingConsumer:
    def __init__(
        self, root: Path, model: Model, client: EmbeddingClient, *, dataset: str = "mock",
        rights: "RightsStore | None" = None,
    ) -> None:
        if dataset == "real":
            if model != model_for("cuda") or rights is None:
                raise ValueError("Real preview requires the pinned CUDA model and explicit rights")
        elif dataset != "mock" or rights is not None:
            raise ValueError("Invalid embedding delivery dataset configuration")
        self.root = root / "v1" / dataset / model.inference_mode
        self.model, self.client = model, client
        self.dataset, self.rights = dataset, rights

    def path(self, item: Item) -> Path:
        return self.root / item.embedding_key[:2] / f"{item.embedding_key}.json"

    def _write(
        self, item: Item, attempt: int, result: dict, *, check_before_replace: Callable[[], None] | None = None,
    ) -> None:
        path = self.path(item)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        record = {
            **self.model.identity(), **item.link(), "dataset": self.dataset, "inference_mode": self.model.inference_mode,
            "dimension": DIMENSION, "attempt": attempt, "updated_at": utc_now(), **result,
        }
        if self.dataset == "real":
            record["source"] = REAL_PREVIEW_SOURCE
        temp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix=".tmp-", dir=path.parent, delete=False)
        temporary = Path(temp.name)
        try:
            with temp:
                json.dump(record, temp, ensure_ascii=False, allow_nan=False)
                temp.flush()
                os.fsync(temp.fileno())
            if check_before_replace is not None:
                check_before_replace()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

    def _allowed(self, snapshot: "RightsSnapshot", item: Item, purpose: str, field: str, at: datetime) -> bool:
        return snapshot.decide(
            self.dataset, REAL_PREVIEW_SOURCE, item.doc_id, item.revision_id, purpose, (field,), at=at,
        ).status == "allowed"

    def _can_send(self, snapshot: "RightsSnapshot", item: Item) -> bool:
        at = datetime.now(UTC)
        return (self._allowed(snapshot, item, "embed", "title", at)
                and self._allowed(snapshot, item, "persist_vector", "vector", at))

    def write(self, item: Item, attempt: int, result: dict) -> bool:
        if self.rights is not None:
            self._check_item(item)
            if "vector" in result:
                with self.rights.locked(read_only=True, blocking=False):
                    rights = self.rights.load()

                    def permitted() -> None:
                        if not self._allowed(rights, item, "persist_vector", "vector", datetime.now(UTC)):
                            raise _RevokedDelivery({item.embedding_key})

                    try:
                        permitted()
                        self._write(item, attempt, result, check_before_replace=permitted)
                    except _RevokedDelivery:
                        self._write(item, max(0, attempt - 1), {"status": "blocked_source_rights"})
                        return False
                    return True
        self._write(item, attempt, result)
        return True

    def _prepare(self, items: list[tuple[Item, int]], counts: Counter) -> list[tuple[Item, int]]:
        if self.rights is None:
            for item, attempt in items:
                self.write(item, attempt, {"status": "in_progress"})
            return items

        with self.rights.locked(read_only=True, blocking=False):
            snapshot = self.rights.load()
            prepared = []
            for item, attempt in items:
                if self._can_send(snapshot, item):
                    self.write(item, attempt, {"status": "in_progress"})
                    prepared.append((item, attempt))
                else:
                    counts["blocked_source_rights"] += 1
            ready = []
            for item, attempt in prepared:
                # A grant can expire while the attempt records are being synced.
                if self._can_send(snapshot, item):
                    ready.append((item, attempt))
                else:
                    self.write(item, attempt - 1, {"status": "blocked_source_rights"})
                    counts["blocked_source_rights"] += 1
        return ready

    @contextmanager
    def _send_guard(self, batch: list[Item]):
        with self.rights.locked(read_only=True, blocking=False):
            rights = self.rights.load()
            denied = {item.embedding_key for item in batch if not self._can_send(rights, item)}
            if denied:
                raise _RevokedDelivery(denied)
            yield

    def process_batch(self, items: list[tuple[Item, int]], counts: Counter) -> None:
        items = self._prepare(items, counts)
        while items:
            batch = [item for item, _ in items]
            options = {"before_send": partial(self._send_guard, batch)} if self.rights is not None else {}
            try:
                outcomes = self.client.send(self.model, self.dataset, batch, **options)
                retry_after = 0
                break
            except _RevokedDelivery as error:
                for item, attempt in items:
                    if item.embedding_key in error.keys:
                        self._write(item, attempt - 1, {"status": "blocked_source_rights"})
                        counts["blocked_source_rights"] += 1
                items = [(item, attempt) for item, attempt in items if item.embedding_key not in error.keys]
            except BlockingIOError:
                for item, attempt in items:
                    self._write(item, attempt - 1, {"status": "in_progress"})
                raise
            except DeliveryError as error:
                status = "retryable_error" if error.retryable else "permanent_error"
                outcomes = {item.embedding_key: {"status": status, "error_code": str(error)} for item in batch}
                retry_after = error.retry_after
                break
        else:
            return

        for item, attempt in items:
            outcome = outcomes[item.embedding_key]
            if outcome["status"] == "retryable_error":
                if attempt >= MAX_ATTEMPTS:
                    outcome["status"] = "permanent_error"
                    outcome["retry_exhausted"] = True
                else:
                    outcome["next_attempt_at_epoch"] = time.time() + max(retry_after, min(300, 2 ** attempt))
            persisted = self.write(item, attempt, outcome)
            counts[outcome["status"] if persisted else "blocked_source_rights"] += 1

    def _check_item(self, item: Item) -> None:
        if self.dataset == "real":
            validate_silver_ids(item.doc_id, item.revision_id)
        # Validate the Silver-derived key before using it as a filesystem name.
        if item != make_item(self.model, self.dataset, item.doc_id, item.revision_id, item.text):
            raise ContractError(422, "invalid_embedding_item")

    def run(self, items: Iterable[Item]) -> dict:
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        counts: Counter = Counter()
        batch: dict[str, tuple[Item, int]] = {}
        with (self.root / ".writer.lock").open("a") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            for item in items:
                self._check_item(item)
                path = self.path(item)
                existing = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
                if existing.get("status") in {"embedded", "permanent_error"}:
                    counts["already_final"] += 1
                    continue
                if existing.get("next_attempt_at_epoch", 0) > time.time():
                    counts["deferred"] += 1
                    continue
                if item.embedding_key in batch:
                    continue
                attempt = existing.get("attempt", 0)
                if attempt >= MAX_ATTEMPTS:
                    self.write(item, attempt, {"status": "permanent_error", "error_code": "attempt_limit_reached"})
                    counts["permanent_error"] += 1
                    continue
                candidates = [item_in_batch for item_in_batch, _ in batch.values()] + [item]
                if len(candidates) > MAX_ITEMS or len(encode_request(self.model, self.dataset, candidates)) > MAX_BODY:
                    self.process_batch(list(batch.values()), counts)
                    batch.clear()
                batch[item.embedding_key] = (item, attempt + 1)
            if batch:
                self.process_batch(list(batch.values()), counts)
        return dict(counts)
