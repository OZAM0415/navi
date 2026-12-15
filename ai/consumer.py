"""Durable, single-writer consumption of selected Silver embedding items."""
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
from hashlib import sha256
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from ai.contract import (
    DIMENSION, MAX_BODY, MAX_ITEMS, REAL_PREVIEW_SOURCE, REAL_PROFILE_SOURCE, REAL_QUERY_SOURCE,
    ContractError, Item, Model, encode_request,
    load_json, make_item, model_for, utc_now, validate_silver_ids, vector_norm,
)

MAX_RESPONSE = 2 * 1024 * 1024
MAX_ATTEMPTS = 5
RETRYABLE_HTTP_STATUS = {408, 429, 500, 502, 503, 504}
EMBEDDING_RECONCILIATION = "silver-source-scope-v3"
TERMINAL = {"embedded": "already_embedded", "permanent_error": "already_failed"}
LEGACY_BLOCKED_STATUS = "blocked_source_rights"


def document_embedding_token() -> str | None:
    return os.getenv("NABI_AI_REAL_DOCUMENT_TOKEN") or os.getenv("NABI_AI_REAL_PREVIEW_TOKEN")


def embedding_state_ref(directory: Path) -> str:
    """Bind a successful reconciliation to the actual durable state files."""
    files = {}
    for path in sorted(directory.glob("*/*.json")):
        if path.resolve() != path or not path.is_file():
            raise ValueError("invalid_embedding_state_path")
        with path.open("rb") as stream:
            files[path.relative_to(directory).as_posix()] = sha256(stream.read()).hexdigest()
    return sha256(json.dumps(files, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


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
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("Embedding HTTP timeout must be finite and positive")
        self.url = base_url.rstrip("/") + "/internal/v1/embeddings"
        self.token, self.timeout = token, timeout
        self.opener = build_opener(ProxyHandler({}), RejectRedirects())

    def send(self, model: Model, dataset: str, items: list[Item]) -> dict[str, dict]:
        return self._send(model, dataset, items, REAL_PREVIEW_SOURCE)[0]

    def send_query(self, model: Model, items: list[Item]) -> dict[str, dict]:
        return self._send(model, "real", items, REAL_QUERY_SOURCE)[0]

    def send_profiles(self, model: Model, items: list[Item]) -> tuple[dict[str, dict], str, str]:
        return self._send(model, "real", items, REAL_PROFILE_SOURCE)

    def _request(self, body: bytes) -> Request:
        return Request(self.url, data=body, method="POST", headers={
            "Authorization": f"Bearer {self.token}", "Content-Type": "application/json",
        })

    def verify_document_access(self, model: Model) -> None:
        """Prove the real document capability without sending a title or running inference."""
        request = self._request(encode_request(model, "real", []))
        try:
            with self.opener.open(request, timeout=self.timeout):
                pass
        except HTTPError as error:
            with error:
                if error.code != 422:
                    raise DeliveryError(f"http_{error.code}", error.code in RETRYABLE_HTTP_STATUS) from None
                try:
                    if load_json(error.read(1025)) == {"error_code": "invalid_batch_size"}:
                        return
                except (ValueError, OSError, HTTPException):
                    pass
        except (OSError, HTTPException):
            raise DeliveryError("http_transport_error", True) from None
        raise DeliveryError("document_capability_unverified", False)

    def _send(
        self, model: Model, dataset: str, items: list[Item], source: str,
    ) -> tuple[dict[str, dict], str, str]:
        request_body = encode_request(model, dataset, items, real_source=source)
        request = self._request(request_body)
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                body = response.read(MAX_RESPONSE + 1)
        except HTTPError as error:
            with error:
                status = error.code
                retry = status in RETRYABLE_HTTP_STATUS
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


class PendingConsumer:
    def __init__(
        self, root: Path, model: Model, client: EmbeddingClient | None, *, dataset: str = "mock",
    ) -> None:
        if dataset == "real":
            if model != model_for("cuda"):
                raise ValueError("Real document embedding requires the pinned CUDA model")
        elif dataset != "mock":
            raise ValueError("Invalid embedding delivery dataset configuration")
        self.root = root / "v1" / dataset / model.inference_mode
        self.model, self.client = model, client
        self.dataset = dataset

    def path(self, item: Item) -> Path:
        return self.root / item.embedding_key[:2] / f"{item.embedding_key}.json"

    def write(self, item: Item, attempt: int, result: dict) -> None:
        self._check_item(item)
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
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

    def process_batch(self, items: list[tuple[Item, int]], counts: Counter) -> None:
        for item, attempt in items:
            self.write(item, attempt, {"status": "in_progress"})
        batch = [item for item, _ in items]
        try:
            outcomes = self.client.send(self.model, self.dataset, batch)
            retry_after = 0
        except DeliveryError as error:
            status = "retryable_error" if error.retryable else "permanent_error"
            outcomes = {item.embedding_key: {"status": status, "error_code": str(error)} for item in batch}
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

    def _check_item(self, item: Item) -> None:
        if self.dataset == "real":
            validate_silver_ids(item.doc_id, item.revision_id)
        # Validate the Silver-derived key before using it as a filesystem name.
        if item != make_item(self.model, self.dataset, item.doc_id, item.revision_id, item.text):
            raise ContractError(422, "invalid_embedding_item")

    def _saved(self, item: Item) -> dict:
        path = self.path(item)
        if path.is_symlink():
            raise ValueError("invalid_embedding_state_path")
        try:
            state = load_json(path.read_bytes())
        except FileNotFoundError:
            return {}
        identity = {**item.link(), "dataset": self.dataset, "dimension": DIMENSION,
                    "inference_mode": self.model.inference_mode, "model_id": self.model.model_id,
                    "model_revision": self.model.model_revision, "preprocessing_version": self.model.identity()["preprocessing_version"]}
        if self.dataset == "real":
            identity["source"] = REAL_PREVIEW_SOURCE
        if any(type(state.get(key)) is not type(value) or state[key] != value for key, value in identity.items()):
            raise ValueError("embedding_state_identity_mismatch")
        if state.get("status") == "embedded":
            try:
                normalized = math.isclose(vector_norm(state.get("vector")), 1, abs_tol=1e-5)
            except ValueError as error:
                raise ValueError("embedding_state_vector_invalid") from error
            if not normalized:
                raise ValueError("embedding_state_vector_invalid")
        if type(state.get("attempt", 0)) is not int or state.get("attempt", 0) < 0:
            raise ValueError("invalid_embedding_attempt")
        return state

    def inspect(self, items: Iterable[Item]) -> dict:
        """Observe the current plan without creating a writer directory or delivering titles."""
        now = time.time()
        counts: Counter = Counter()
        seen = set()
        for item in items:
            self._check_item(item)
            if item.embedding_key in seen:
                continue
            seen.add(item.embedding_key)
            saved = self._saved(item)
            status = saved.get("status")
            if status in TERMINAL:
                counts["already_final"] += 1
                counts[TERMINAL[status]] += 1
            elif saved.get("next_attempt_at_epoch", 0) > now:
                counts["deferred"] += 1
            elif saved.get("attempt", 0) >= MAX_ATTEMPTS:
                counts["permanent_error"] += 1
            else:
                counts["would_embed"] += 1
                if status == LEGACY_BLOCKED_STATUS:
                    counts["recoverable_blocked_state"] += 1
        return dict(counts)

    def run(self, items: Iterable[Item], *, with_receipt: bool = False) -> dict:
        if self.client is None:
            raise ValueError("Embedding delivery requires a client")
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        counts: Counter = Counter()
        batch: dict[str, tuple[Item, int]] = {}
        with (self.root / ".writer.lock").open("a") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            for item in items:
                self._check_item(item)
                existing = self._saved(item)
                status = existing.get("status")
                if status in TERMINAL:
                    counts["already_final"] += 1
                    if with_receipt:
                        counts[TERMINAL[status]] += 1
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
            return dict(counts) | ({"embedding_state_ref": embedding_state_ref(self.root)} if with_receipt else {})
