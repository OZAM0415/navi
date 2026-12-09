"""Backend query embedding and Event search using the internal AI contract."""

from uuid import uuid4

from ai.consumer import DeliveryError, EmbeddingClient
from ai.contract import DIMENSION, ContractError, make_item, model_for
from analysis.events import EmbeddingSpace
from analysis.search_store import Snapshot
from analysis.vector_search import KINDS, Hit


class SemanticUnavailable(RuntimeError):
    """The caller can return 503 for semantic search independently of other routes."""


def embed_query(space: EmbeddingSpace, client: EmbeddingClient, text: str) -> list[float]:
    if space.inference_mode == "fixture" or space.dimension != DIMENSION:
        raise SemanticUnavailable("semantic_search_space_unavailable")
    model = model_for(space.inference_mode)
    if any(model.identity()[key] != getattr(space, key) for key in ("model_id", "model_revision", "preprocessing_version")):
        raise SemanticUnavailable("semantic_search_space_unavailable")
    item = make_item(model, space.dataset, f"search-{uuid4().hex}", "v1", text)
    try:
        result = client.send(model, space.dataset, [item])[item.embedding_key]
    except DeliveryError as error:
        raise SemanticUnavailable("semantic_embedding_unavailable") from error
    if result["status"] != "embedded":
        if result.get("error_code") == "input_too_long":
            raise ContractError(422, "input_too_long")
        raise SemanticUnavailable("semantic_embedding_unavailable")
    return result["vector"]


def search_text(
    snapshot: Snapshot, client: EmbeddingClient, kind: str, text: str, k: int, *,
    sources: frozenset[str] | None = None, event_id: str | None = None, allowed_keys: frozenset[str] | None = None,
) -> list[Hit]:
    if kind not in KINDS or type(k) is not int or k < 1:
        raise ValueError("Invalid search kind or top-k")
    vector = embed_query(snapshot.space, client, text)
    table = snapshot.documents if kind == "documents" else snapshot.events
    return table.search(vector, k, sources=sources, event_id=event_id, allowed_keys=allowed_keys)
