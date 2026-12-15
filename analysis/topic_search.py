"""Topic-specific keys, bridge and exact search over one frozen embedding space."""
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

import faiss
from numpy.typing import ArrayLike

from ai.contract import DIMENSION
from analysis.events import EmbeddingSpace
from analysis.search_contract import HASH
from analysis.source_rights import nonempty
from analysis.vector_search import Hit, pack_index, search_exact

RevisionKey = tuple[str, str, str, str]
Link = tuple[str, str, str, str, str]
DocumentGroups = dict[int, tuple["DocumentRef", ...]]


@dataclass(frozen=True)
class TopicRef:
    topic_id: str

    def __post_init__(self) -> None:
        if not nonempty(self.topic_id):
            raise ValueError("Missing search Topic identity")

    @property
    def key(self) -> str:
        return self.topic_id


@dataclass(frozen=True)
class DocumentRef:
    dataset: str
    source: str
    doc_id: str
    revision_id: str
    embedding_key: str
    vector_sha256: str

    def __post_init__(self) -> None:
        if (not all(map(nonempty, vars(self).values()))
                or not all(HASH.fullmatch(value) for value in (self.embedding_key, self.vector_sha256))):
            raise ValueError("Invalid search document or embedding identity")

    @property
    def key(self) -> tuple[str, str, str]:
        return self.dataset, self.source, self.doc_id

    @property
    def revision_key(self) -> RevisionKey:
        return *self.key, self.revision_id


@dataclass(frozen=True)
class TopicIndexes:
    space: EmbeddingSpace
    topic_index: faiss.IndexFlatIP
    topics: tuple[tuple[TopicRef, ...], ...]
    document_index: faiss.IndexFlatIP
    documents: tuple[tuple[DocumentRef, ...], ...]
    links: tuple[Link, ...]
    _by_topic: dict[str, DocumentGroups] = field(init=False, repr=False, compare=False)
    _by_source: dict[str, DocumentGroups] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        topic_keys = [row.key for group in self.topics for row in group]
        document_keys = [row.key for group in self.documents for row in group]
        revisions = {row.revision_key for group in self.documents for row in group}
        if (self.space.dimension != DIMENSION or not all(
                type(index) is faiss.IndexFlatIP and index.ntotal == len(groups)
                and index.d == DIMENSION and index.metric_type == faiss.METRIC_INNER_PRODUCT and all(groups)
                for index, groups in ((self.topic_index, self.topics), (self.document_index, self.documents)))
                or len(topic_keys) != len(set(topic_keys)) or len(document_keys) != len(set(document_keys))
                or any(row[0] != self.space.dataset for row in document_keys)):
            raise ValueError("Invalid Topic search index or logical keys")
        topic_ids = set(topic_keys)
        if (len(self.links) != len(set(self.links))
                or any(len(link) != 5 or link[0] not in topic_ids or link[1:] not in revisions for link in self.links)):
            raise ValueError("Invalid Topic search Bridge endpoint or duplicate")

        positions = {row.revision_key: (i, row) for i, group in enumerate(self.documents) for row in group}
        topic_groups = defaultdict(lambda: defaultdict(list))
        source_groups = defaultdict(lambda: defaultdict(list))
        for topic, *revision in self.links:
            position, row = positions[tuple(revision)]
            topic_groups[topic][position].append(row)
        for position, row in positions.values():
            source_groups[row.source][position].append(row)

        for field_name, groups in (("_by_topic", topic_groups), ("_by_source", source_groups)):
            object.__setattr__(self, field_name, {
                key: {position: tuple(rows) for position, rows in matches.items()}
                for key, matches in groups.items()
            })

    def document_filter(self, sources: frozenset[str] | None, topic_id: str | None) -> DocumentGroups | None:
        if topic_id is not None:
            groups = self._by_topic.get(topic_id, {})
            if sources is None:
                return groups
            filtered = {position: tuple(row for row in rows if row.source in sources)
                        for position, rows in groups.items()}
            return {position: rows for position, rows in filtered.items() if rows}
        if sources is None or self._by_source.keys() <= sources:
            return None
        if len(sources) == 1:
            return self._by_source.get(next(iter(sources)), {})
        combined = defaultdict(list)
        for source in sorted(sources):
            for position, rows in self._by_source.get(source, {}).items():
                combined[position].extend(rows)
        return {position: tuple(rows) for position, rows in combined.items()}

    def search(
        self, space: EmbeddingSpace, target: str, vector: ArrayLike, k: int, *,
        sources: frozenset[str] | None = None, topic_id: str | None = None,
    ) -> list[Hit[TopicRef]] | list[Hit[DocumentRef]]:
        if space != self.space:
            raise ValueError("Query embedding space differs from the search index")
        if target == "topics":
            if sources is not None or topic_id is not None:
                raise ValueError("Topic search has no document filters")
            return search_exact(self.topic_index, self.topics, vector, k)
        if target != "documents":
            raise ValueError("Expected topics or documents")
        selected = self.document_filter(sources, topic_id)
        return search_exact(self.document_index, self.documents, vector, k, selected=selected)

    def counts(self) -> dict[str, int]:
        return {"topics": sum(map(len, self.topics)), "documents": sum(map(len, self.documents)),
                "topic_documents": len(self.links), "topic_vectors": self.topic_index.ntotal,
                "document_vectors": self.document_index.ntotal}


def build_indexes(
    space: EmbeddingSpace, topics: Iterable[tuple[TopicRef, ArrayLike]],
    documents: Iterable[tuple[DocumentRef, ArrayLike]], links: Iterable[Link],
) -> TopicIndexes:
    return TopicIndexes(space, *pack_index(topics), *pack_index(documents), tuple(sorted(links)))
