"""Exact CPU search over one frozen embedding space and evidence mapping."""

import hashlib
import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Generic, Protocol, TypeVar

import faiss
import numpy as np
from numpy.typing import ArrayLike, NDArray

from ai.contract import DIMENSION
from analysis.events import EmbeddingSpace

KINDS = ("documents", "events")


@dataclass(frozen=True)
class Evidence:
    key: str
    doc_id: str
    revision_id: str
    source: str
    source_record_id: str
    collection_id: str
    bronze_sha256: str
    event_id: str | None = None
    canonical_url: str | None = None

    def __post_init__(self) -> None:
        for name, value in vars(self).items():
            if name in ("event_id", "canonical_url") and value is None:
                continue
            if not isinstance(value, str) or not value.strip():
                raise ValueError("Missing search evidence identifier")


@dataclass(frozen=True)
class Record:
    space: EmbeddingSpace
    evidence: Evidence
    vector: ArrayLike
    rights: str


class SearchKey(Protocol):
    @property
    def key(self) -> str | tuple[str, ...]: ...


EvidenceT = TypeVar("EvidenceT", bound=SearchKey)


@dataclass(frozen=True)
class Hit(Generic[EvidenceT]):
    score: float
    evidence: EvidenceT


def unit_float32(value: ArrayLike) -> NDArray[np.float32]:
    vector = np.asarray(value)
    if vector.shape != (DIMENSION,) or vector.dtype.kind not in "fiu":
        raise ValueError("Expected a numeric 1024-dimensional vector")
    with np.errstate(over="ignore", invalid="ignore"):
        result = vector.astype(np.float32)
    if not np.isfinite(result).all():
        raise ValueError("Vector must contain only finite float32 values")
    norm = float(np.linalg.norm(result.astype(np.float64)))
    if not math.isclose(norm, 1.0, rel_tol=0.0, abs_tol=1e-5):
        raise ValueError("Vector must be L2-normalized and nonzero")
    result /= norm
    result[result == 0] = 0  # Canonicalize negative zero for exact deduplication.
    return result


def vector_signature(vector: NDArray[np.float32]) -> bytes:
    return hashlib.sha256(vector.astype("<f4", copy=False).tobytes()).digest()


@dataclass(frozen=True)
class ExactIndex:
    index: faiss.IndexFlatIP
    evidence: tuple[tuple[Evidence, ...], ...]

    def search(
        self, vector: ArrayLike, k: int, *, sources: frozenset[str] | None = None, event_id: str | None = None,
        allowed_keys: frozenset[str] | None = None,
    ) -> list[Hit[Evidence]]:
        def eligible(row: Evidence) -> bool:
            return ((sources is None or row.source in sources)
                    and (event_id is None or row.event_id == event_id)
                    and (allowed_keys is None or row.key in allowed_keys))

        filtered = sources is not None or event_id is not None or allowed_keys is not None
        return search_exact(self.index, self.evidence, vector, k, eligible if filtered else None)


def search_exact(
    index: faiss.IndexFlatIP, evidence: tuple[tuple[EvidenceT, ...], ...], vector: ArrayLike, k: int,
    predicate: Callable[[EvidenceT], bool] | None = None, *,
    selected: dict[int, tuple[EvidenceT, ...]] | None = None,
) -> list[Hit[EvidenceT]]:
    if type(k) is not int or k < 1:
        raise ValueError("k must be positive")
    query = unit_float32(vector).reshape(1, DIMENSION)
    if predicate is not None:
        filtered = {
            position: tuple(row for row in group if predicate(row))
            for position, group in enumerate(evidence)
        }
        selected = {position: rows for position, rows in filtered.items() if rows}
    groups = evidence if selected is None else selected
    count = len(groups)
    params = None
    if selected:
        ids = np.fromiter(selected, dtype=np.int64, count=count)
        params = faiss.SearchParameters(sel=faiss.IDSelectorBatch(ids))
    if not count:
        return []

    scores, ids = index.search(query, min(k + 1, count), params=params)
    similarities, labels = scores[0], ids[0]
    if count > k and similarities[k - 1] == similarities[k]:
        # FAISS's range comparison is strict. The previous float32 includes the entire tie.
        floor = np.nextafter(similarities[k - 1], np.float32(-np.inf))
        _, similarities, labels = index.range_search(query, float(floor), params=params)
    ranked = sorted(
        ((float(score), row) for score, label in zip(similarities, labels, strict=True) for row in groups[int(label)]),
        key=lambda pair: (-pair[0], pair[1].key),
    )
    return [Hit(max(-1.0, min(score, 1.0)), row) for score, row in ranked[:k]]


def build_index(space: EmbeddingSpace, kind: str, rows: Iterable[Record]) -> ExactIndex:
    if space.dimension != DIMENSION or kind not in KINDS:
        raise ValueError("Invalid search space or index kind")
    def accepted():
        for row in rows:
            if row.rights != "eligible":
                continue
            if row.space != space:
                raise ValueError("Cannot mix embedding spaces in a search index")
            metadata = row.evidence
            expected = metadata.doc_id if kind == "documents" else metadata.event_id
            if expected != metadata.key:
                raise ValueError("Evidence key does not match index kind")
            yield metadata, row.vector

    return ExactIndex(*pack_index(accepted()))


def pack_index(
    rows: Iterable[tuple[EvidenceT, ArrayLike]],
) -> tuple[faiss.IndexFlatIP, tuple[tuple[EvidenceT, ...], ...]]:
    vectors, evidence, keys = [], [], {}
    positions: dict[bytes, int] = {}
    for metadata, value in sorted(rows, key=lambda row: row[0].key):
        vector = unit_float32(value)
        signature = vector_signature(vector)
        if metadata.key in keys:
            if keys[metadata.key] != (metadata, signature):
                raise ValueError("Conflicting evidence or revisions for the same search key")
            continue
        keys[metadata.key] = (metadata, signature)
        position = positions.get(signature)
        if position is None:
            positions[signature] = len(vectors)
            vectors.append(vector)
            evidence.append([metadata])
        else:
            evidence[position].append(metadata)
    index = faiss.IndexFlatIP(DIMENSION)
    if vectors:
        index.add(np.stack(vectors))
    return index, tuple(tuple(group) for group in evidence)
