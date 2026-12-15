"""Contracts and deterministic cosine assignment for a bounded Topic catalog."""

import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path

from ai.contract import DIMENSION, vector_norm
from analysis.events import EmbeddingSpace, cosine, digest, utc
from analysis.real_preview import topic_source, validate_topic_space

ALGORITHM = "topic-cosine-complete-link-v1"


@dataclass(frozen=True)
class TopicPolicy:
    version: str
    anchor_min: float
    centroid_min: float
    discovery_min: float
    min_independent: int
    duplicate_min: float
    max_memberships: int
    pending_days: int
    max_candidates: int
    max_pair_comparisons: int

    def __post_init__(self) -> None:
        if not isinstance(self.version, str) or not self.version.strip():
            raise ValueError("Expected a Topic policy version")
        for value in (self.anchor_min, self.centroid_min, self.discovery_min, self.duplicate_min):
            if type(value) not in (float, int) or not math.isfinite(value) or not 0 < value <= 1:
                raise ValueError("Expected bounded Topic cosine thresholds")
        for value in (self.min_independent, self.max_memberships, self.pending_days,
                      self.max_candidates, self.max_pair_comparisons):
            if type(value) is not int or value < 1:
                raise ValueError("Expected positive integer Topic budgets")
        if self.min_independent < 2 or self.max_candidates < self.min_independent:
            raise ValueError("Discovery needs a bounded cohort of independent documents")

    @property
    def key(self) -> str:
        return digest(asdict(self))


def load_policy(path: Path) -> TopicPolicy:
    return TopicPolicy(**json.loads(path.read_bytes()))


def load_space(path: Path) -> EmbeddingSpace:
    return EmbeddingSpace(**json.loads(path.read_bytes()))


def checked_vector(vector: object) -> tuple[float, ...]:
    if not math.isclose(vector_norm(vector), 1, rel_tol=0.0, abs_tol=1e-5):
        raise ValueError("Topic vector must be L2 normalized")
    return tuple(vector)


@dataclass(frozen=True)
class TopicDocument:
    space: EmbeddingSpace
    source: str
    doc_id: str
    revision_id: str
    source_record_id: str
    collection_id: str
    bronze_sha256: str
    observed_at: str
    embedding_key: str
    vector_sha256: str
    vector: tuple[float, ...]
    decisions: dict | None = None
    scope_generation: str | None = None

    @classmethod
    def from_input(cls, space: EmbeddingSpace, member: dict, vector: list[float]) -> "TopicDocument":
        validate_topic_space(space)
        if (space.dimension != DIMENSION or member["dataset"] != space.dataset
                or member["source"] != topic_source(space.dataset) or digest(vector) != member["vector_sha256"]):
            raise ValueError("Topic input differs from the pinned embedding space or vector digest")
        metadata = {key: value for key, value in member.items() if key not in ("dataset", "observed_at")}
        return cls(space, **metadata, observed_at=utc(member["observed_at"]), vector=checked_vector(vector))

    def ref(self) -> dict:
        return {"source": self.source, "doc_id": self.doc_id, "revision_id": self.revision_id,
                "vector_sha256": self.vector_sha256, "embedding_key": self.embedding_key}

    def order(self) -> tuple[str, ...]:
        return self.observed_at, self.source, self.doc_id, self.revision_id


def topic_id(anchor: TopicDocument) -> str:
    return "topic-" + digest([anchor.space.dataset, "topic-id-v1", anchor.doc_id, anchor.revision_id])


def supports(ref: dict | None, documents: dict[str, TopicDocument]) -> bool:
    if ref is None:
        return False
    document = documents.get(ref["doc_id"])
    return document is not None and document.ref() == ref


def assign(
    document: TopicDocument, topics: list[dict], space: EmbeddingSpace, policy: TopicPolicy,
) -> list[dict]:
    if document.space != space:
        raise ValueError("Cannot mix Topic embedding spaces")
    checked_vector(list(document.vector))
    eligible = []
    for topic in topics:
        if topic["status"] != "active":
            continue
        anchor = cosine(document.vector, tuple(topic["anchor_vector"]))
        centroid = cosine(document.vector, tuple(topic["centroid"]))
        if anchor >= policy.anchor_min and centroid >= policy.centroid_min:
            eligible.append({"topic_id": topic["topic_id"], "anchor_cosine": anchor,
                             "centroid_cosine": centroid, "score": min(anchor, centroid)})
    eligible.sort(key=lambda row: (-row["score"], -row["centroid_cosine"], row["topic_id"]))
    return [{**row, "role": "primary" if index == 0 else "secondary"}
            for index, row in enumerate(eligible[:policy.max_memberships])]
