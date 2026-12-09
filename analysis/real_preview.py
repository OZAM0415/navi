"""Dataset and embedding-space boundaries shared by the Topic preview."""

from ai.contract import DIMENSION, MODEL_ID, MODEL_REVISION, PREPROCESSING, REAL_PREVIEW_SOURCE
from analysis.events import EmbeddingSpace


def topic_source(dataset: str) -> str:
    if dataset == "mock":
        return "mock"
    if dataset == "real":
        return REAL_PREVIEW_SOURCE
    raise ValueError("Unknown Topic dataset")


def validate_topic_space(space: EmbeddingSpace) -> None:
    if space.dataset == "real" and space != EmbeddingSpace(
        "real", MODEL_ID, MODEL_REVISION, PREPROCESSING, "cuda", DIMENSION,
    ):
        raise ValueError("Real Topic preview requires the pinned BGE-M3 CUDA space")
