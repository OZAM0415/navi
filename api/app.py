"""User-facing REST API for committed Serving snapshots."""

import asyncio
import logging
import os
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from threading import BoundedSemaphore
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError, ResponseValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import AwareDatetime
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from ai.consumer import EmbeddingClient
from analysis.topic_serving_store import INVALID as TOPIC_PROFILE_ERRORS
from analysis.topic_singletons import TopicSingletonStore
from api import schemas as s
from api import service
from api.operations_status import PATH as OPERATIONS_STATUS_PATH, OperationsStatus, operations_status
from api.repository import ReadState, Repository
from api.topic_profile import RealTopicRepository, TopicProfile
from api.topic_routes import TOPIC_SEARCH_PATH, TopicNoStore, is_topic_path, topic_router
from api.topic_serving import ActiveTopicRepository
from api.topic_singleton_routes import singleton_router

PREFIX = "/api/v1"
MAX_SEARCH_BYTES = 32 * 1024
ERROR_RESPONSES = {status: {"model": s.ErrorBody} for status in (404, 413, 422, 503)}
LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class Settings:
    serving_root: Path
    search_root: Path | None = None
    refresh_seconds: float = 5.0
    ai_origin: str | None = None
    ai_token: str | None = None
    ai_timeout: float = 5.0
    cors_origins: tuple[str, ...] = ()
    topic_profile: Path | None = None
    topic_real_root: Path | None = None
    real_query_origin: str | None = None
    real_query_token: str | None = field(default=None, repr=False)
    operations_config: Path | None = None
    collect_schedule: str | None = None

    def __post_init__(self) -> None:
        if not 0.05 <= self.refresh_seconds <= 3600 or not 0.05 <= self.ai_timeout <= 30:
            raise ValueError("Invalid Backend timeout or refresh interval")
        if bool(self.ai_origin) != bool(self.ai_token):
            raise ValueError("Configure the AI origin and token together")
        for value in self.cors_origins:
            parsed = urlsplit(value)
            if (parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password
                    or parsed.path or parsed.query or parsed.fragment or "*" in parsed.netloc):
                raise ValueError("CORS configuration requires explicit HTTP origins")

    @classmethod
    def from_env(cls) -> "Settings":
        search_root = os.getenv("NABI_API_SEARCH_ROOT")
        topic_profile = os.getenv("NABI_API_TOPIC_PROFILE")
        real_root = os.getenv("NABI_API_TOPIC_REAL_ROOT")
        operations_config = os.getenv("NABI_API_OPERATIONS_CONFIG")
        return cls(Path(os.getenv("NABI_API_SERVING_ROOT", ".data/serving")), Path(search_root) if search_root else None,
                   float(os.getenv("NABI_API_REFRESH_SECONDS", "5")), os.getenv("NABI_API_AI_ORIGIN"),
                   os.getenv("NABI_AI_TOKEN") if os.getenv("NABI_API_AI_ORIGIN") else None,
                   float(os.getenv("NABI_API_AI_TIMEOUT", "5")),
                   tuple(origin.strip() for origin in os.getenv("NABI_API_CORS_ORIGINS", "").split(",") if origin.strip()),
                   Path(topic_profile) if topic_profile else None,
                   Path(real_root) if real_root else None, os.getenv("NABI_API_REAL_QUERY_AI_ORIGIN"),
                   os.getenv("NABI_AI_REAL_QUERY_TOKEN"), Path(operations_config) if operations_config else None,
                   os.getenv("NABI_CRON_COLLECT_SCHEDULE"))


class SearchBodyLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope["path"] not in (f"{PREFIX}/search", TOPIC_SEARCH_PATH) or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return
        body = bytearray()
        while True:
            event = await receive()
            if event["type"] == "http.disconnect":
                return
            chunk = event.get("body", b"")
            if len(chunk) + len(body) > MAX_SEARCH_BYTES:
                await JSONResponse({"error": {"code": "search_body_too_large"}}, status_code=413)(scope, receive, send)
                return
            body.extend(chunk)
            if not event.get("more_body"):
                break
        replayed = False

        async def replay():
            nonlocal replayed
            if replayed:
                return await receive()
            replayed = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, replay, send)


def envelope[T](state: ReadState, data: T) -> dict:
    return {**state.view.generation.model_dump(), "stale": state.previous, "data": data}


def create_app(settings: Settings | None = None, *, topic_repository: ActiveTopicRepository | None = None,
               topic_preview: bool = False) -> FastAPI:
    settings = settings or Settings.from_env()
    topic_dataset = "real" if topic_preview or settings.topic_real_root is not None else "mock"
    if not topic_preview and topic_repository is None:
        try:
            if settings.topic_real_root is not None:
                topic_repository = RealTopicRepository(settings.topic_real_root)
            elif settings.topic_profile is not None:
                topic_repository = TopicProfile.model_validate_json(settings.topic_profile.read_bytes()).repository()
        except TOPIC_PROFILE_ERRORS:
            LOG.warning("topic_profile_unavailable")
    repo = None if topic_preview else Repository(settings.serving_root, settings.search_root)
    client = (EmbeddingClient(settings.ai_origin, settings.ai_token, settings.ai_timeout)
              if not topic_preview and settings.ai_origin else None)
    topic_client = client if topic_dataset == "mock" else None
    open_candidates = None
    if topic_dataset == "real":
        candidate_root = settings.serving_root if topic_preview else settings.topic_real_root
        if candidate_root is not None:
            open_candidates = RealTopicRepository(candidate_root).open_candidates
    elif (mock_profile := settings.topic_profile) is not None:
        def open_candidates():
            return TopicProfile.model_validate_json(mock_profile.read_bytes()).open_candidates()
    if topic_dataset == "real" and not topic_preview and (settings.real_query_origin or settings.real_query_token):
        try:
            if (not settings.real_query_origin or not settings.real_query_token
                    or not settings.real_query_token.isascii()
                    or any(char.isspace() for char in settings.real_query_token)
                    or settings.real_query_token == settings.ai_token):
                raise ValueError("Real query embedding requires a separate token and an explicit origin")
            topic_client = EmbeddingClient(settings.real_query_origin, settings.real_query_token, settings.ai_timeout)
        except ValueError:
            LOG.warning("topic_real_query_ai_unavailable")
    search_slots = BoundedSemaphore(4)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if repo is None:
            yield
            return
        await asyncio.to_thread(repo.refresh)

        async def poll() -> None:
            while True:
                await asyncio.sleep(settings.refresh_seconds)
                await asyncio.to_thread(repo.refresh)

        task = asyncio.create_task(poll())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    app = FastAPI(title="NABI Backend", version="1.0", lifespan=lifespan, docs_url=None, redoc_url=None,
                  telemetry={"auto_configure": False, "tracing": False, "metrics": False, "logs": False})
    app.add_middleware(SearchBodyLimit)
    if topic_preview:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"], www_redirect=False)
    elif settings.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=list(settings.cors_origins), allow_methods=["GET", "POST"],
                           allow_headers=["Content-Type"], expose_headers=["X-NABI-Serving-Generation"])

    app.add_middleware(TopicNoStore, extra_paths=() if topic_preview else (OPERATIONS_STATUS_PATH,))
    app.include_router(topic_router(
        topic_repository, topic_client, search_slots, dataset=topic_dataset, open_candidates=open_candidates,
    ))
    # Reuse the server-selected input paths. The v2 data itself lives in a separate publication.
    if not topic_preview:
        singleton_profile = settings.topic_real_root / "topic-profile.json" if settings.topic_real_root else settings.topic_profile

        def open_singletons(reference):
            store = TopicSingletonStore.from_profile(singleton_profile, topic_dataset, real_root=settings.topic_real_root)
            return store.read_active(reference)

        app.include_router(singleton_router(open_singletons if singleton_profile is not None else None))

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request, _error):
        return JSONResponse({"error": {"code": "invalid_request"}}, status_code=422)

    @app.exception_handler(ResponseValidationError)
    async def invalid_response(_request, _error):
        LOG.error("backend_response_validation_failed")
        return JSONResponse({"error": {"code": "response_validation_failed"}}, status_code=500)

    @app.exception_handler(500)
    async def unexpected_error(request: Request, _error: Exception):
        if is_topic_path(request.scope["path"]) or request.scope["path"] == OPERATIONS_STATUS_PATH:
            return JSONResponse({"error": {"code": "internal_error"}}, status_code=500,
                                headers={"Cache-Control": "no-store"})
        return PlainTextResponse("Internal Server Error", status_code=500)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_request, error):
        code = error.detail if isinstance(error.detail, str) and error.detail.isascii() and error.detail.isidentifier() else "http_error"
        return JSONResponse({"error": {"code": code}}, status_code=error.status_code, headers=error.headers)

    @app.get("/health")
    def health() -> s.Health:
        return s.Health()

    if repo is None:
        return app

    def active(response: Response) -> ReadState:
        state = repo.state
        if state.view is None:
            raise HTTPException(503, "serving_not_ready")
        response.headers["X-NABI-Serving-Generation"] = state.view.generation.serving_generation
        return state

    Active = Annotated[ReadState, Depends(active)]
    Pagination = Annotated[s.Paging, Depends()]
    Sort = Literal["recent", "trend", "documents"]

    def service_status(state: ReadState) -> s.Status:
        view = state.view
        readiness = "unavailable" if view is None else "previous" if state.previous else "ready" if view.events else "empty"
        return s.Status(data_state=readiness, active=view.generation if view else None,
                        loading_failed=state.loading_failed, events=len(view.events) if view else 0,
                        industry_available=bool(view and view.generation.industry_generation),
                        search_state=("index_unavailable" if not view or view.search is None else
                                      "ai_unconfigured" if client is None else "ready_to_request"))

    @app.get("/ready", responses={503: {"model": s.Status}})
    def ready(response: Response) -> s.Status:
        state = repo.state
        if state.view is None:
            response.status_code = 503
        return service_status(state)

    @app.get(f"{PREFIX}/status")
    def status() -> s.Status:
        return service_status(repo.state)

    @app.get(OPERATIONS_STATUS_PATH, responses={404: {"model": s.ErrorBody}})
    def real_operations_status() -> OperationsStatus:
        if settings.topic_real_root is None:
            raise HTTPException(404, "operations_status_not_enabled")
        return operations_status(settings.topic_real_root, settings.operations_config, settings.collect_schedule,
                                 repo.state, query_configured=topic_client is not None)

    @app.get(f"{PREFIX}/events", responses=ERROR_RESPONSES, response_model=s.Envelope[s.Page[s.EventOverview]])
    def events(state: Active, paging: Pagination, status: s.Code | None = None, source: s.Code | None = None,
               industry_code: s.Code | None = None, sort: Sort = "recent"):
        return envelope(state, paging.page(service.list_events(state.view, status, source, industry_code, sort)))

    @app.get(f"{PREFIX}/trends", responses=ERROR_RESPONSES, response_model=s.Envelope[s.Page[s.EventOverview]])
    def trends(state: Active, paging: Pagination, status: s.Code | None = None, source: s.Code | None = None,
               industry_code: s.Code | None = None, sort: Sort = "trend"):
        return envelope(state, paging.page(service.list_events(state.view, status, source, industry_code, sort)))

    @app.get(f"{PREFIX}/events/{{event_id}}", responses=ERROR_RESPONSES, response_model=s.Envelope[s.EventOverview])
    def event(state: Active, event_id: s.Code):
        return envelope(state, service.event(state.view, event_id))

    @app.get(f"{PREFIX}/events/{{event_id}}/timeline", responses=ERROR_RESPONSES, response_model=s.Envelope[s.Page[s.TimelineWindow]])
    def timeline(state: Active, event_id: s.Code, paging: Pagination, start: AwareDatetime | None = None, end: AwareDatetime | None = None):
        view = state.view
        service.event(view, event_id)
        if start is not None and end is not None and start >= end:
            raise HTTPException(422, "invalid_time_range")
        windows = [s.TimelineWindow(**row.model_dump(), weights=view.identity.weights,
                                   sources=view.window_sources.get(row.event_window_id, ()))
                   for row in view.windows.get(event_id, ())
                   if (start is None or start <= row.window_start) and (end is None or row.window_start < end)]
        return envelope(state, paging.page(windows))

    @app.get(f"{PREFIX}/events/{{event_id}}/documents", responses=ERROR_RESPONSES, response_model=s.Envelope[s.Page[s.Document]])
    def documents(state: Active, event_id: s.Code, paging: Pagination, source: s.Code | None = None):
        view = state.view
        service.event(view, event_id)
        selected = [row for row in view.event_documents.get(event_id, ()) if source is None or row.source == source]
        return envelope(state, paging.page(selected))

    @app.get(f"{PREFIX}/events/{{event_id}}/industries", responses=ERROR_RESPONSES, response_model=s.Envelope[s.IndustryGraph])
    def industry_graph(state: Active, event_id: s.Code, max_hops: Annotated[int, Query(ge=1, le=2)] = 2,
                       node_limit: Annotated[int, Query(ge=1, le=100)] = 40, edge_limit: Annotated[int, Query(ge=1, le=500)] = 150,
                       path_limit: Annotated[int, Query(ge=1, le=500)] = 100):
        service.event(state.view, event_id)
        return envelope(state, service.graph(state.view, event_id, max_hops, node_limit, edge_limit, path_limit))

    @app.get(f"{PREFIX}/industries", responses=ERROR_RESPONSES, response_model=s.Envelope[s.Page[s.IndustryProduct]])
    def industries(state: Active, paging: Pagination):
        view = state.view
        service.require_industry(view)
        nodes = {row.industry_code: s.IndustryProduct.model_validate(row.model_dump())
                 for group in view.nodes.values() for row in group}
        return envelope(state, paging.page([nodes[key] for key in sorted(nodes)]))

    @app.get(f"{PREFIX}/sources", responses=ERROR_RESPONSES, response_model=s.Envelope[list[s.Source]])
    def sources(state: Active):
        return envelope(state, state.view.sources)

    @app.post(f"{PREFIX}/search", responses=ERROR_RESPONSES, response_model=s.Envelope[s.SearchResult])
    def search(state: Active, request: s.SearchRequest):
        if not search_slots.acquire(blocking=False):
            raise HTTPException(503, "search_busy")
        try:
            return envelope(state, service.semantic_search(state.view, client, request))
        finally:
            search_slots.release()

    return app
