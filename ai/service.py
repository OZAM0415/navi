"""Embedding service logic and FastAPI transport."""
import asyncio
import hmac
import json
import logging
import os
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import PurePath
from traceback import walk_tb

from ai.contract import (
    DIMENSION, MAX_BODY, REAL_PREVIEW_SOURCE, REAL_PROFILE_SOURCE, REAL_QUERY_SOURCE,
    ContractError, Item, Model, model_for, parse_request, utc_now, vector_norm,
)
from ai.model import Encode, EncoderInitializationError, ModelUnavailable, load_encoder

LOGGER = logging.getLogger("uvicorn.error.nabi.embedding")


def initialization_code(error: BaseException) -> str:
    if isinstance(error, ModelUnavailable) and str(error) in {
        "cuda_unavailable", "cuda_initialization_failed", "model_dimension_mismatch",
    }:
        return str(error)
    if isinstance(error, ModuleNotFoundError):
        return "model_dependency_missing"
    if isinstance(error, OSError):
        return "model_files_unavailable"
    if type(error).__name__ == "OutOfMemoryError":
        return "cuda_out_of_memory"
    return "model_initialization_failed"


def safe_traceback(error: BaseException) -> list[dict[str, object]]:
    # Frame metadata is useful for diagnostics without reading source or rendering exception messages.
    chain = []
    current: BaseException | None = error
    while current is not None and len(chain) < 4:
        frames = [{"file": PurePath(frame.f_code.co_filename).name, "line": line, "function": frame.f_code.co_name}
                  for frame, line in walk_tb(current.__traceback__)]
        chain.append({"exception_type": type(current).__name__, "frames": frames[-16:]})
        current = current.__cause__
    return chain


class EmbeddingService:
    def __init__(
        self, model: Model, token: str, timeout: float = 20, loader: Callable[[Model], Encode] = load_encoder,
        *, real_document_token: str | None = None, real_query_token: str | None = None,
        real_profile_token: str | None = None,
    ) -> None:
        if not token or not token.isascii() or any(character.isspace() for character in token):
            raise ValueError("NABI_AI_TOKEN must contain a nonempty ASCII bearer token")
        if not 0 < timeout <= 300:
            raise ValueError("NABI_AI_TIMEOUT_SECONDS must be greater than 0 and at most 300")
        self.real_tokens = {source: value for source, value in (
            (REAL_PREVIEW_SOURCE, real_document_token), (REAL_QUERY_SOURCE, real_query_token),
            (REAL_PROFILE_SOURCE, real_profile_token),
        ) if value is not None}
        if self.real_tokens and (model != model_for("cuda")
                or len(set(self.real_tokens.values()) | {token}) != len(self.real_tokens) + 1
                or any(not v or not v.isascii() or any(c.isspace() for c in v) for v in self.real_tokens.values())):
            raise ValueError("Real embedding capabilities require pinned CUDA and distinct ASCII bearer tokens")
        self.model, self.token, self.timeout, self.loader = model, token, timeout, loader
        self.encoder: Encode | None = None
        self.startup_error = "loading"
        self.active: asyncio.Task | None = None

    async def start(self) -> None:
        self.encoder = None
        self.startup_error = "loading"
        try:
            self.encoder = await asyncio.to_thread(self.loader, self.model)
        except Exception as failure:
            error = failure
            stage = "startup"
            if isinstance(failure, EncoderInitializationError) and failure.__cause__ is not None:
                error = failure.__cause__
                stage = failure.stage
            self.startup_error = initialization_code(error)
            self.log("model_unavailable", level=logging.ERROR, code=self.startup_error, stage=stage,
                     exception_type=type(error).__name__, traceback=safe_traceback(error))
        else:
            self.log("model_ready" if self.encoder else "model_unavailable",
                     code=None if self.encoder else self.startup_error)

    def log(self, event: str, *, level: int = logging.INFO, **fields: object) -> None:
        LOGGER.log(level, json.dumps({"event": event, "inference_mode": self.model.inference_mode, **fields}))

    def authorize(self, authorization: str) -> bool | str:
        """Resolve the capability from credentials before parsing request content."""
        if authorization.isascii():
            if hmac.compare_digest(authorization, f"Bearer {self.token}"):
                return False
            for source, token in self.real_tokens.items():
                if hmac.compare_digest(authorization, f"Bearer {token}"):
                    return source
        raise ContractError(401, "unauthorized")

    def readiness(self) -> dict:
        return {
            **self.model.identity(), "inference_mode": self.model.inference_mode, "dimension": DIMENSION,
            "status": "ready" if self.encoder else "unavailable", "error_code": None if self.encoder else self.startup_error,
        }

    def infer(self, encoder: Encode, dataset: str, items: list[Item]) -> dict:
        started = time.perf_counter()
        try:
            encoded = encoder([item.text for item in items])
            if len(encoded) != len(items):
                raise ValueError("invalid_model_batch_size")
        except Exception as error:
            code = "cuda_out_of_memory" if type(error).__name__ == "OutOfMemoryError" else "inference_failed"
            self.log("inference_failed", code=code)
            raise ContractError(503, code) from error
        timestamp = utc_now()
        results = []
        for item, vector in zip(items, encoded, strict=True):
            result = item.link()
            if vector is None:
                result.update(status="permanent_error", error_code="input_too_long")
            else:
                try:
                    norm = vector_norm(vector)
                    result.update(status="embedded", vector=[number / norm for number in vector], embedded_at=timestamp)
                except ValueError:
                    result.update(status="retryable_error", error_code="invalid_model_vector")
            results.append(result)
        elapsed = round((time.perf_counter() - started) * 1000, 3)
        self.log("embedding_batch", count=len(items), embedded=sum(row["status"] == "embedded" for row in results),
                 inference_ms=elapsed)
        return {
            **self.model.identity(), "dataset": dataset, "inference_mode": self.model.inference_mode,
            "dimension": DIMENSION, "inference_ms": elapsed, "results": results,
        }

    async def embed(self, body: bytes, *, real_preview: bool | str = False) -> dict:
        source = REAL_PREVIEW_SOURCE if real_preview is True else real_preview
        enabled = source if source in self.real_tokens else False
        dataset, items = parse_request(self.model, body, real_preview=enabled)
        if self.encoder is None:
            raise ContractError(503, self.startup_error)
        if self.active is not None and not self.active.done():
            raise ContractError(429, "inference_busy")
        self.active = asyncio.create_task(asyncio.to_thread(self.infer, self.encoder, dataset, items))
        self.active.add_done_callback(lambda done: None if done.cancelled() else done.exception())
        try:
            return await asyncio.wait_for(asyncio.shield(self.active), self.timeout)
        except TimeoutError as error:
            self.log("inference_timeout")
            raise ContractError(503, "inference_timeout") from error


def create_app(service: EmbeddingService | None = None):
    from fastapi import FastAPI
    from starlette.requests import Request
    from starlette.responses import JSONResponse

    if service is None:
        def capability(name: str) -> str | None:
            if os.getenv(f"NABI_AI_ENABLE_REAL_{name}") != "1":
                return None
            token = os.getenv(f"NABI_AI_REAL_{name}_TOKEN")
            if not token:
                raise ValueError(f"NABI_AI_REAL_{name}_TOKEN is required for this capability")
            return token
        document_token = os.getenv("NABI_AI_REAL_DOCUMENT_TOKEN") or capability("PREVIEW")
        service = EmbeddingService(
            model_for(os.getenv("NABI_AI_MODE", "mock")), os.environ.get("NABI_AI_TOKEN", ""),
            float(os.getenv("NABI_AI_TIMEOUT_SECONDS", "20")), real_document_token=document_token,
            real_query_token=capability("QUERY"), real_profile_token=capability("PROFILE"),
        )

    @asynccontextmanager
    async def lifespan(_):
        loading = asyncio.create_task(service.start())
        try:
            yield
        finally:
            await loading
            if service.active and not service.active.done():
                await asyncio.gather(service.active, return_exceptions=True)

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/health")
    async def health() -> dict:
        return {"status": "alive"}

    @app.get("/ready")
    async def ready():
        return JSONResponse(service.readiness(), status_code=200 if service.encoder else 503)

    @app.post("/internal/v1/embeddings")
    async def embeddings(request: Request):
        try:
            real_preview = service.authorize(request.headers.get("authorization", ""))
            if (request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json"
                    or request.headers.get("content-encoding", "identity").lower() != "identity"):
                raise ContractError(415, "unsupported_content_type")
            body = bytearray()
            async for chunk in request.stream():
                if len(body) + len(chunk) > MAX_BODY:
                    raise ContractError(413, "request_too_large")
                body.extend(chunk)
            return JSONResponse(await service.embed(bytes(body), real_preview=real_preview))
        except ContractError as error:
            headers = {"WWW-Authenticate": "Bearer"} if error.status == 401 else {}
            if error.status == 429:
                headers["Retry-After"] = "2"
            return JSONResponse({"error_code": error.code}, status_code=error.status, headers=headers)

    return app
