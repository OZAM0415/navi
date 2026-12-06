"""Durable, single-writer consumption of approved Silver embedding items."""
import fcntl
import json
import math
import os
import tempfile
import time
from collections import Counter
from collections.abc import Iterable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from ai.contract import (
    DIMENSION, MAX_BODY, MAX_ITEMS, ContractError, Item, Model, encode_request, load_json, make_item,
    utc_now, vector_norm,
)

MAX_RESPONSE = 2 * 1024 * 1024
MAX_ATTEMPTS = 5


class DeliveryError(Exception):
    def __init__(self, code: str, retryable: bool, retry_after: float = 0) -> None:
        super().__init__(code)
        self.retryable = retryable
        self.retry_after = retry_after


class RejectRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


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

    def send(self, model: Model, dataset: str, items: list[Item]) -> dict[str, dict]:
        request = Request(
            self.url, data=encode_request(model, dataset, items), method="POST",
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"},
        )
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                body = response.read(MAX_RESPONSE + 1)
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
            return validate_response(model, dataset, items, load_json(body))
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


class PendingConsumer:
    def __init__(self, root: Path, model: Model, client: EmbeddingClient) -> None:
        self.root = root / "v1" / "mock" / model.inference_mode
        self.model, self.client = model, client

    def path(self, item: Item) -> Path:
        return self.root / item.embedding_key[:2] / f"{item.embedding_key}.json"

    def write(self, item: Item, attempt: int, result: dict) -> None:
        path = self.path(item)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        record = {
            **self.model.identity(), **item.link(), "dataset": "mock", "inference_mode": self.model.inference_mode,
            "dimension": DIMENSION, "attempt": attempt, "updated_at": utc_now(), **result,
        }
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix=".tmp-", dir=path.parent, delete=False) as temp:
            json.dump(record, temp, ensure_ascii=False, allow_nan=False)
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(temp.name, path)

    def process_batch(self, items: list[tuple[Item, int]], counts: Counter) -> None:
        for item, attempt in items:
            self.write(item, attempt, {"status": "in_progress"})
        try:
            outcomes = self.client.send(self.model, "mock", [item for item, _ in items])
            retry_after = 0
        except DeliveryError as error:
            status = "retryable_error" if error.retryable else "permanent_error"
            outcomes = {item.embedding_key: {"status": status, "error_code": str(error)} for item, _ in items}
            retry_after = error.retry_after

        for item, attempt in items:
            outcome = outcomes[item.embedding_key]
            if outcome["status"] == "retryable_error":
                if attempt >= MAX_ATTEMPTS:
                    outcome["status"] = "permanent_error"
                    outcome["retry_exhausted"] = True
                else:
                    outcome["next_attempt_at_epoch"] = time.time() + max(retry_after, min(300, 2 ** attempt))
            self.write(item, attempt, outcome)
            counts[outcome["status"]] += 1

    def run(self, items: Iterable[Item]) -> dict:
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        counts: Counter = Counter()
        batch: dict[str, tuple[Item, int]] = {}
        with (self.root / ".writer.lock").open("a") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            for item in items:
                # Silver derives this key; validate it before using it as a filesystem name.
                if item != make_item(self.model, "mock", item.doc_id, item.revision_id, item.text):
                    raise ContractError(422, "invalid_embedding_item")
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
                if len(candidates) > MAX_ITEMS or len(encode_request(self.model, "mock", candidates)) > MAX_BODY:
                    self.process_batch(list(batch.values()), counts)
                    batch.clear()
                batch[item.embedding_key] = (item, attempt + 1)
            if batch:
                self.process_batch(list(batch.values()), counts)
        return dict(counts)
