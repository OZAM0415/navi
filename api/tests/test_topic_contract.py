"""Keep the A02 contract and the unchanged Event projection tied to the live app."""

import json
from pathlib import Path

from pydantic import TypeAdapter

from api.app import Settings, create_app
from api.schemas import ErrorBody, Page
from api.tests.http_runtime import event_openapi
from api.topic_schemas import (
    TopicDetail, TopicDocument, TopicEnvelope, TopicEventPage, TopicIndustryGraph, TopicOverview,
    TopicSearchRequest, TopicSearchResult, TopicTimelineWindow,
)

ROOT = Path(__file__).resolve().parents[2] / "contracts/api"
TOPICS = "/api/v1/topics"
MODELS = {
    "list": ("/", Page[TopicOverview]),
    "detail": ("/{topic_id}", TopicDetail),
    "timeline": ("/{topic_id}/timeline", Page[TopicTimelineWindow]),
    "documents": ("/{topic_id}/documents", Page[TopicDocument]),
    "article_list": ("/documents", Page[TopicDocument]),
    "events": ("/{topic_id}/events", TopicEventPage),
    "industries": ("/{topic_id}/industries", TopicIndustryGraph),
    "search_documents": ("/search", TopicSearchResult),
}


def test_combined_openapi_keeps_event_projection_and_matches_snapshot(tmp_path):
    generated = create_app(Settings(tmp_path)).openapi()
    event_openapi(generated)
    assert generated == json.loads((ROOT / "openapi.topic.v1.json").read_bytes())
    assert {path for path in generated["paths"] if path.startswith(TOPICS)} == {f"{TOPICS}/candidates"} | {
        TOPICS + suffix.rstrip("/") for suffix, _ in MODELS.values()
    }


def test_captured_examples_roundtrip_using_public_models():
    examples = json.loads((ROOT / "topic_examples/http.json").read_bytes())
    assert MODELS.keys() <= examples.keys()
    primary = examples["list"]["response"]["json"]
    topic_id = primary["data"]["items"][0]["topic_id"]
    extra = {"list_next": MODELS["list"], "search_topics": MODELS["search_documents"],
             "search_empty": MODELS["search_documents"]}

    for name, capture in examples.items():
        req, response = capture["request"], capture["response"]
        assert response["cache_control"] == "no-store"
        if req["method"] == "POST" and response["status"] == 200:
            TopicSearchRequest.model_validate(req["json"])
        if response["status"] != 200:
            assert ErrorBody.model_validate(response["json"]).model_dump() == response["json"]
            continue
        suffix, model = (MODELS | extra)[name]
        assert req["path"].split("?", 1)[0] == TOPICS + suffix.rstrip("/").format(topic_id=topic_id)
        adapter = TypeAdapter(TopicEnvelope[model])
        parsed = adapter.validate_python(response["json"])
        assert adapter.dump_python(parsed, mode="json") == response["json"]
        assert (parsed.serving_generation, parsed.serving_publication) == (
            primary["serving_generation"], primary["serving_publication"],
        )
