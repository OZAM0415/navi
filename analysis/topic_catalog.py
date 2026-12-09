"""Hash-addressed Topic Catalog v1 and rights-aware reading."""

import fcntl
import json
from collections import defaultdict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from analysis.event_catalog import atomic_json
from analysis.events import EmbeddingSpace, digest
from analysis.real_preview import validate_topic_space
from analysis.search_contract import HASH, fsync_directory, read_topic_pointer
from analysis.source_rights import RightsSnapshot
from analysis.topic_inputs import TopicInput
from analysis.topics import ALGORITHM, TopicPolicy, supports


ORIGIN_FIELDS = ("origin_ref", "canonical_url")


def origin_access(rights: RightsSnapshot, document: dict, fields: tuple[str, ...], at: datetime) -> bool:
    return rights.decide("real", document["source"], document["doc_id"], document["revision_id"],
                         "analyze", fields, at=at).status == "allowed"


def valid_discovery_evidence(
    topic: dict, members: list[dict], allowed: Callable[[dict, tuple[str, ...]], bool], minimum: int,
) -> bool:
    proof = topic.get("discovery_evidence")
    if not isinstance(proof, list):
        return False
    by_id = {row["document"]["doc_id"]: row for row in members}
    origins = set()
    seen = set()
    for reference in proof:
        if not isinstance(reference, dict) or set(reference) != {"document", "fields"}:
            return False
        document, fields = reference["document"], reference["fields"]
        if (not isinstance(document, dict) or not isinstance(document.get("doc_id"), str)
                or not isinstance(fields, list) or not fields or any(field not in ORIGIN_FIELDS for field in fields)
                or len(fields) != len(set(fields))):
            return False
        key = document["doc_id"]
        member = by_id.get(key)
        if key in seen or member is None or member["document"] != document or not allowed(document, tuple(fields)):
            return False
        seen.add(key)
        group = member.get("independent_group")
        if "origin_ref" in fields and isinstance(group, str) and HASH.fullmatch(group):
            origins.add(group)
    return len(origins) >= minimum


class TopicCatalog:
    def __init__(self, root: Path, space: EmbeddingSpace, policy: TopicPolicy) -> None:
        validate_topic_space(space)
        self.space, self.policy = space, policy
        self.root = root / "v1" / space.dataset / digest([asdict(space), policy.key])
        self.pointer = self.root / "current.json"

    def path(self, generation: str) -> Path:
        if not isinstance(generation, str) or not HASH.fullmatch(generation):
            raise ValueError("Invalid Topic catalog generation")
        return self.root / "generations" / f"{generation}.json"

    def pointers(self) -> dict:
        return read_topic_pointer(self.pointer)

    def read(self, generation: str) -> dict:
        data = json.loads(self.path(generation).read_bytes())
        if (digest(data) != generation or data["schema_version"] != 1 or data["algorithm_version"] != ALGORITHM
                or data["policy_key"] != self.policy.key or data["space"] != asdict(self.space)):
            raise ValueError("Topic catalog generation is invalid")
        return data

    def origins_current(self, data: dict, rights: RightsSnapshot, now: datetime) -> bool:
        if self.space.dataset != "real":
            return True
        members = defaultdict(list)
        for member in data["members"]:
            members[member["topic_id"]].append(member)

        def allowed(document, fields):
            return origin_access(rights, document, fields, now)

        return all(valid_discovery_evidence(topic, members[topic["topic_id"]], allowed, self.policy.min_independent)
                   for topic in data["topics"] if topic["status"] == "active")

    def visible(self, data: dict, view: TopicInput, rights: RightsSnapshot) -> bool:
        if (data["rights_generation"] != view.rights_generation or rights.generation != view.rights_generation
                or any(doc.space != self.space for doc in view.documents.values())):
            return False
        now = datetime.now(UTC)
        if not self.origins_current(data, rights, now):
            return False
        if any(not supports(row["document"], view.documents) for row in (*data["members"], *data["pending"])):
            return False
        for topic in data["topics"]:
            if topic["status"] == "active" and not supports(topic["anchor"], view.documents):
                return False
            if topic["representative_title"] is not None:
                ref = topic["representative"]
                if not supports(ref, view.documents):
                    return False
                if rights.decide(self.space.dataset, ref["source"], ref["doc_id"], ref["revision_id"], "display_evidence",
                                 ("title",), at=now).status != "allowed":
                    return False
        return True

    def read_current(self, view: TopicInput, rights: RightsSnapshot) -> tuple[str | None, dict | None]:
        pointers = self.pointers()
        for key in ("current", "previous"):
            if key == "previous" and pointers.get("previous_safe") is not True:
                break
            generation = pointers.get(key)
            if generation is None:
                continue
            try:
                data = self.read(generation)
                if self.visible(data, view, rights):
                    return generation, data
            except (OSError, ValueError, TypeError, KeyError):
                continue
        return None, None

    @contextmanager
    def batch_writer(self) -> Iterator[None]:
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.root.stat().st_mode & 0o077:
            raise PermissionError("Topic catalog directory must be private")
        with (self.root / ".batch.lock").open("a") as owner:
            fcntl.flock(owner.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield

    def publish_locked(self, data: dict, previous: str | None, previous_safe: bool) -> str:
        """Publish under the caller's Batch lock and the authoritative input/rights locks."""
        if self.pointers().get("current") != previous:
            raise ValueError("Topic catalog head changed before publication")
        envelope = {**data, "schema_version": 1, "algorithm_version": ALGORITHM,
                    "space": asdict(self.space), "policy_version": self.policy.version,
                    "policy_key": self.policy.key, "parent": previous}
        generation = digest(envelope)
        path = self.path(generation)
        if path.exists():
            self.read(generation)
        else:
            atomic_json(path, envelope)
            fsync_directory(path.parent)
        atomic_json(self.pointer, {"current": generation, "previous": previous, "previous_safe": previous_safe})
        fsync_directory(self.root)
        return generation
