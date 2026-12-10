"""Publish and read a bounded, exploratory grouping of one active Topic Input."""

import fcntl
import math
import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from itertools import combinations
from pathlib import Path

from analysis.event_catalog import stage_json
from analysis.events import complete_link_groups, cosine, digest
from analysis.search_contract import fsync_directory
from analysis.source_rights import RightsSnapshot
from analysis.topic_inputs import TopicInput
from analysis.topic_serving_inputs import display_allowed, document_key
from analysis.topic_serving_store import hash_id, local, read_object
from analysis.topics import TopicPolicy
from jobs.batch.topic_gold_inputs import validate_silver_dataset
from jobs.batch.topic_input import TopicInputs, decisions, valid_real_embedding_key
from jobs.silver_snapshot import batch_directories, select_silver, verified_silver_content

ALGORITHM = "topic-candidate-complete-link-v1"
DEFAULT_THRESHOLD = 0.60
PRESENTATION_FIELDS = ("title", "canonical_url")
EVIDENCE_FIELDS = ("source", "doc_id", "revision_id")
REFERENCE_FIELDS = {*EVIDENCE_FIELDS, "embedding_key", "vector_sha256"}


def checked_threshold(value: object) -> float:
    if type(value) not in (int, float) or not 0 < value <= 1:
        raise ValueError("Topic Candidate similarity threshold must be in (0, 1]")
    return float(value)


def candidate_id(space: dict, documents: list[dict]) -> str:
    return digest([ALGORITHM, space, [{field: row[field] for field in REFERENCE_FIELDS} for row in documents]])


def evidence_allowed(rights: RightsSnapshot, member: dict, now: datetime) -> bool:
    return rights.decide(*document_key(member), "display_evidence", EVIDENCE_FIELDS, at=now).status == "allowed"


def discover_candidates(view: TopicInput, threshold: float, policy: TopicPolicy) -> list[dict]:
    """Use every current Input member within the existing bounded comparison budget."""
    threshold = checked_threshold(threshold)
    documents = sorted(view.documents.values(), key=lambda document: document.order())
    count = len(documents)
    if count > policy.max_candidates or count * (count - 1) // 2 > policy.max_pair_comparisons:
        raise ValueError("Topic Candidate discovery exceeds the comparison budget")
    groups = complete_link_groups(documents, lambda left, right: cosine(left.vector, right.vector) >= threshold)
    result = []
    for group in groups:
        if len(group) < 2:
            continue
        similarities = [cosine(left.vector, right.vector) for left, right in combinations(group, 2)]
        references = [{**document.ref(), **dict.fromkeys(PRESENTATION_FIELDS)} for document in group]
        result.append({"candidate_id": candidate_id(asdict(group[0].space), references), "documents": references,
                       "min_similarity": min(similarities), "max_similarity": max(similarities)})
    return sorted(result, key=lambda item: item["candidate_id"])


class TopicCandidateStore:
    def __init__(self, root: Path, source: TopicInputs, silver: Path) -> None:
        self.space = asdict(source.space)
        self.root = root / "v1" / source.space.dataset / digest(self.space)
        self.source, self.silver = source, silver
        self.silver_verification = root.parent / "silver-verification"
        self.pointer = self.root / "current.json"
        self.generations = self.root / "generations"

    @contextmanager
    def current(self) -> Iterator[tuple[dict, list[dict], list[Path], RightsSnapshot]]:
        """Follow the Silver → Topic Input → rights order without taking a writer lock."""
        with (
            local(self.silver / ".writer.lock").open("rb") as silver_lock,
            local(self.source.root / ".writer.lock").open("rb") as input_lock,
        ):
            for lock in (silver_lock, input_lock):
                fcntl.flock(lock.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
            with self.source.rights.locked(read_only=True, blocking=False):
                validate_silver_dataset(self.silver, self.source.space.dataset)
                generation = self.source._pointer().get("current")
                manifest, members = self.source._read(generation)
                identity = manifest["identity"]
                cutoff = identity["silver_as_of"]
                if datetime.fromisoformat(cutoff) > datetime.now(UTC):
                    raise ValueError("Topic Candidate input uses a future Silver cutoff")
                batches, reference = select_silver(self.silver, cutoff)
                if reference != identity["silver_snapshot"] or batches != batch_directories(self.silver):
                    raise ValueError("Topic Candidate input does not cover the current Silver head")
                if self.source.space.dataset == "real":
                    verified_silver_content(self.silver, batches, self.silver_verification)
                yield manifest, members, batches, self.source.rights.load()

    def _active_generation(self) -> str:
        pointer = read_object(self.pointer)
        if (set(pointer) != {"schema_version", "current"} or type(pointer["schema_version"]) is not int
                or pointer["schema_version"] != 1 or not hash_id(pointer["current"])):
            raise ValueError("Invalid Topic Candidate pointer")
        return pointer["current"]

    def _read(self, generation: str) -> dict:
        payload = read_object(self.generations / f"{generation}.json")
        if (set(payload) != {"schema_version", "algorithm", "embedding_space", "topic_input_generation",
                             "similarity_threshold", "candidates"}
                or type(payload["schema_version"]) is not int or payload["schema_version"] != 1
                or payload["algorithm"] != ALGORITHM or payload["embedding_space"] != self.space
                or not hash_id(payload["topic_input_generation"]) or digest(payload) != generation):
            raise ValueError("Invalid Topic Candidate generation")
        return payload

    def _validate(self, payload: dict, manifest: dict, members: list[dict], rights: RightsSnapshot,
                  *, publishing: bool = False) -> list[dict]:
        if payload["topic_input_generation"] != manifest["generation"]:
            raise ValueError("Topic Candidate does not bind the current Topic Input")
        threshold = checked_threshold(payload["similarity_threshold"])
        groups = payload["candidates"]
        if not isinstance(groups, list):
            raise ValueError("Invalid Topic Candidate groups")
        now = datetime.now(UTC)
        boundaries = (datetime.fromisoformat(rule[field]) for rule in rights.policies
                      if rule["dataset"] == self.space["dataset"] and rule["source"] == self.source.source
                      for field in ("effective_from", "expires_at") if rule[field] is not None)
        next_boundary = min((instant for instant in boundaries if instant > now), default=None)
        expected = {}
        for member in members:
            if (member["dataset"] != self.space["dataset"] or member["source"] != self.source.source
                    or (self.space["dataset"] == "real" and not valid_real_embedding_key(member))
                    or decisions(rights, member, now) is None):
                raise PermissionError("Topic Candidate input is no longer eligible for analysis")
            if member["doc_id"] in expected:
                raise ValueError("Duplicate current document in Topic input")
            expected[member["doc_id"]] = member
        output, seen = [], set()
        for group in groups:
            if not isinstance(group, dict) or set(group) != {"candidate_id", "min_similarity", "max_similarity",
                                                             "documents"}:
                raise ValueError("Invalid Topic Candidate group")
            low, high, documents = group["min_similarity"], group["max_similarity"], group["documents"]
            if (not isinstance(documents, list) or len(documents) < 2
                    or any(type(value) not in (float, int) or not math.isfinite(value) for value in (low, high))
                    or not threshold <= low <= high <= 1):
                raise ValueError("Invalid Topic Candidate group size or similarities")
            public = []
            for document in documents:
                if (not isinstance(document, dict) or set(document) != REFERENCE_FIELDS | set(PRESENTATION_FIELDS)
                        or type(document["doc_id"]) is not str or document["doc_id"] in seen):
                    raise ValueError("Invalid Topic Candidate member")
                doc_id = document["doc_id"]
                member = expected.get(doc_id)
                if member is None or any(document[field] != member[field] for field in REFERENCE_FIELDS):
                    raise ValueError("Topic Candidate member differs from the fixed Topic Input")
                seen.add(doc_id)
                allowed_identity = evidence_allowed(rights, member, now)
                presentation = {}
                for field in PRESENTATION_FIELDS:
                    value = document[field]
                    if value is not None and type(value) is not str:
                        raise ValueError("Invalid Topic Candidate presentation field")
                    allowed = display_allowed(rights, member, field, now)
                    if publishing and value is not None and not allowed:
                        raise PermissionError("Topic Candidate evidence rights changed during publication")
                    presentation[field] = value if allowed else None
                if allowed_identity or any(value is not None for value in presentation.values()):
                    identity = {key: document[key] if allowed_identity else None for key in EVIDENCE_FIELDS}
                    public.append({**identity, **presentation})
            if group["candidate_id"] != candidate_id(self.space, documents):
                raise ValueError("Invalid Topic Candidate identity")
            output.append({**group, "documents": public, "document_count": len(documents)})
        if [row["candidate_id"] for row in output] != sorted(row["candidate_id"] for row in output):
            raise ValueError("Invalid Topic Candidate group order")
        if next_boundary is not None and datetime.now(UTC) >= next_boundary:
            raise PermissionError("Rights changed during Topic Candidate validation")
        return output

    def read_active(self) -> dict:
        generation = self._active_generation()
        payload = self._read(generation)
        with self.current() as (manifest, members, _, rights):
            groups = self._validate(payload, manifest, members, rights)
            return {"dataset": self.space["dataset"], "generation": generation,
                    "topic_input_generation": payload["topic_input_generation"],
                    "similarity_threshold": payload["similarity_threshold"], "candidates": groups}

    def publish(self, input_generation: str, threshold: float, groups: list[dict]) -> dict:
        payload = {"schema_version": 1, "algorithm": ALGORITHM, "embedding_space": self.space,
                   "topic_input_generation": input_generation, "similarity_threshold": checked_threshold(threshold),
                   "candidates": groups}
        generation = digest(payload)
        pointer = {"schema_version": 1, "current": generation}
        self.generations.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (self.root / ".writer.lock").open("a") as writer:
            fcntl.flock(writer.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            previous = self._active_generation() if self.pointer.exists() or self.pointer.is_symlink() else None
            target = self.generations / f"{generation}.json"
            with stage_json(target, payload) as staged, stage_json(self.pointer, pointer) as staged_pointer:
                with self.current() as (manifest, members, _, rights):
                    self._validate(payload, manifest, members, rights, publishing=True)
                    if target.exists() or target.is_symlink():
                        self._read(generation)
                    else:
                        os.replace(staged, target)
                    fsync_directory(self.generations)
                    # Recheck rights at the completion boundary after synchronizing the artifact.
                    self._validate(payload, manifest, members, rights, publishing=True)
                    if previous != generation:
                        os.replace(staged_pointer, self.pointer)
                        fsync_directory(self.root)
        return {"generation": generation, "topic_input_generation": input_generation,
                "similarity_threshold": payload["similarity_threshold"], "candidates": len(groups),
                "reused": previous == generation}
