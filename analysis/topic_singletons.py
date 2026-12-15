"""Publish the R01b Catalog, Gold summary and evidence as one immutable snapshot."""

import fcntl
import os
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from analysis.event_catalog import stage_json
from analysis.events import digest, utc
from analysis.search_contract import fsync_directory
from analysis.source_rights import RightsStore
from analysis.source_scope import Eligibility, next_policy_boundary
from analysis.topic_inputs import TopicInput
from analysis.topic_serving_inputs import current_topic_input, display_allowed
from analysis.topic_serving_store import PublicationRef, read_object
from analysis.topics import load_space
from jobs.batch.topic_input import TopicInputs, member_eligibility, valid_real_embedding_key

VERSION = 2
ALGORITHM = "topic-singleton-v1"
KEY = ("source", "doc_id", "revision_id")
PRESENTATION = ("title", "canonical_url")


class SingletonSnapshotChanged(ValueError):
    """The active R01b publication differs from the requested snapshot."""


def evidence_key(row: dict) -> tuple[str, ...]:
    return tuple(row[field] for field in KEY)


def build_catalog(view: TopicInput, previous: Iterable[dict] = ()) -> dict:
    cutoff = utc(view.manifest["identity"]["silver_as_of"])
    prior = {item["topic_id"]: item for item in previous}
    topics, members = [], []
    for document in sorted(view.documents.values(), key=lambda doc: (doc.source, doc.doc_id)):
        topic_id = "topic-v2-" + digest([document.space.dataset, document.source, document.doc_id])
        ref = document.ref()
        earlier = prior.get(topic_id)
        discovered = earlier["first_discovered_at"] if earlier else cutoff
        updated = earlier["updated_at"] if earlier and earlier["representative"] == ref else cutoff
        vector = list(document.vector)
        if digest(vector) != document.vector_sha256:
            raise ValueError("Singleton vector differs from its exact Topic Input")
        topics.append({
            "topic_id": topic_id, "representative": ref, "anchor": ref,
            "anchor_vector": vector, "centroid": vector,
            "first_discovered_at": discovered, "updated_at": updated,
        })
        members.append({"topic_id": topic_id, "document": ref, "method": "singleton"})
    return {
        "schema_version": VERSION, "algorithm": ALGORITHM, "topic_input_generation": view.generation,
        "embedding_space": view.manifest["identity"]["space"], "topics": topics, "members": members,
    }


def project_gold(catalog: dict) -> dict:
    memberships = defaultdict(list)
    for member in catalog["members"]:
        memberships[member["topic_id"]].append(member["document"])
    return {
        "schema_version": VERSION, "topic_catalog_generation": digest(catalog),
        "topics": [
            {
                **{field: topic[field] for field in ("topic_id", "first_discovered_at", "updated_at", "representative")},
                "document_count": len(memberships[topic["topic_id"]]),
                "sources": sorted({doc["source"] for doc in memberships[topic["topic_id"]]}),
            }
            for topic in catalog["topics"]
        ],
    }


def check_rights_time(rights: Eligibility, at: datetime) -> None:
    boundary = next_policy_boundary(rights, at)
    if boundary is not None and datetime.now(UTC) >= boundary:
        raise PermissionError("Rights changed while checking the singleton publication")


class TopicSingletonStore:
    def __init__(self, root: Path, source: TopicInputs, silver: Path, *, verification_root: Path | None = None) -> None:
        self.source, self.silver = source, silver
        self.space = asdict(source.space)
        self.root = root / "v2" / source.space.dataset / digest(self.space)
        self.verification = verification_root if verification_root is not None else root.parent / "silver-verification"
        self.pointer = self.root / "current.json"
        self.publications = self.root / "publications"
        if self.root.resolve() != self.root:
            raise ValueError("Singleton publications require a canonical local path")

    @classmethod
    def from_profile(cls, path: Path, dataset: str, *, real_root: Path | None = None) -> "TopicSingletonStore":
        profile = read_object(path)
        input_root, silver, model = (Path(profile[field]) for field in ("input", "silver", "space"))
        rights = Path(profile["rights"]) if profile.get("rights") is not None else None
        verification = Path(profile["silver_verification"]) if profile.get("silver_verification") is not None else None
        root = input_root.parent / "revision"
        paths = tuple(item for item in (path, input_root, silver, model, rights, verification, root) if item is not None)
        if any(not item.is_absolute() or item.resolve() != item for item in paths):
            raise ValueError("Singleton profile requires absolute local paths")
        if real_root is not None and any(not item.is_relative_to(real_root) for item in paths):
            raise ValueError("Singleton real inputs must be inside the configured data volume")
        if any(root.is_relative_to(item) or item.is_relative_to(root) for item in paths[:-1]):
            raise ValueError("Singleton publication and input paths must be separate")
        space = load_space(model)
        if silver.parts[-2:] != ("v1", dataset) or space.dataset != dataset:
            raise ValueError("Singleton profile differs from the selected dataset")
        source = TopicInputs(input_root, RightsStore(rights) if rights is not None else None, space)
        return cls(root, source, silver, verification_root=verification)

    def current(self):
        return current_topic_input(self.source, self.silver, self.verification)

    def _read(self) -> tuple[PublicationRef, dict]:
        head = read_object(self.pointer)
        if (set(head) != {"schema_version", "generation", "publication"}
                or type(head["schema_version"]) is not int or head["schema_version"] != VERSION):
            raise ValueError("Invalid singleton pointer")
        reference = PublicationRef(head["generation"], head["publication"])
        if reference.publication is None or self.publications.resolve() != self.publications:
            raise ValueError("Invalid singleton publication path")
        item = read_object(self.publications / f"{reference.publication}.json")
        payload = item["payload"]
        catalog = payload["catalog"]
        if (item["publication"] != reference.publication or digest(payload) != reference.generation
                or catalog["schema_version"] != VERSION or catalog["algorithm"] != ALGORITHM
                or catalog["embedding_space"] != self.space):
            raise ValueError("Singleton publication does not match its manifest")
        return reference, item

    def eligible(self, members: list[dict], rights: Eligibility, at: datetime) -> dict:
        expected = {}
        dataset = self.source.space.dataset
        for row in members:
            if (row["dataset"] != dataset or row["source"] != self.source.source
                    or (dataset == "real" and not valid_real_embedding_key(row))
                    or member_eligibility(rights, row, at) is None):
                raise PermissionError("Singleton input is no longer eligible for analysis")
            key = evidence_key(row)
            if key in expected:
                raise ValueError("Duplicate singleton input revision")
            expected[key] = row
        return expected

    def _present(self, payload: dict, manifest: dict, members: list[dict], rights: Eligibility, at: datetime) -> dict:
        catalog, gold = payload["catalog"], payload["gold"]
        if (catalog["topic_input_generation"] != manifest["generation"]
                or payload["silver_snapshot"] != manifest["identity"]["silver_snapshot"]
                or payload["input_as_of"] != manifest["identity"]["silver_as_of"]):
            raise ValueError("Singleton publication does not bind the current Topic Input")
        expected = self.eligible(members, rights, at)
        if gold != project_gold(catalog):
            raise ValueError("Singleton Gold differs from the fixed Catalog")
        documents = {}
        for row in payload["documents"]:
            key = evidence_key(row)
            source = expected[key]
            if key in documents:
                raise ValueError("Duplicate singleton evidence")
            documents[key] = {
                **{field: source[field] for field in KEY},
                **{field: row[field] if display_allowed(rights, source, field, at) else None for field in PRESENTATION},
            }
        if documents.keys() != expected.keys():
            raise ValueError("Singleton evidence does not cover the fixed Topic Input")
        memberships = defaultdict(list)
        for link in catalog["members"]:
            ref = link["document"]
            key = evidence_key(ref)
            if any(ref[field] != expected[key][field] for field in ("embedding_key", "vector_sha256")):
                raise ValueError("Singleton membership disagrees with the exact input vector")
            memberships[link["topic_id"]].append(documents[key])
        topics = []
        for topic in gold["topics"]:
            representative = documents[evidence_key(topic["representative"])]
            topics.append({
                **{field: topic[field] for field in ("topic_id", "document_count", "sources", "first_discovered_at", "updated_at")},
                "representative": {field: representative[field] for field in KEY}, "representative_title": representative["title"],
                "documents": memberships[topic["topic_id"]],
            })
        return {
            "dataset": self.source.space.dataset, "topics": topics,
            "topic_catalog_generation": gold["topic_catalog_generation"], "topic_gold_generation": digest(gold),
            "topic_input_generation": manifest["generation"], "silver_snapshot": payload["silver_snapshot"],
            "analysis_as_of": payload["input_as_of"], "input_as_of": payload["input_as_of"],
        }

    def read_active(self, expected: PublicationRef | None = None) -> dict:
        reference, item = self._read()
        with self.current() as (manifest, members, _, rights):
            now = datetime.now(UTC)
            result = self._present(item["payload"], manifest, members, rights, now)
            check_rights_time(rights, now)
        if expected is not None and expected != reference:
            raise SingletonSnapshotChanged
        return {
            **result, "serving_generation": reference.generation, "serving_publication": reference.publication,
            "published_at": item["published_at"], "stale": False, "features": {},
        }

    def publish(self, view: TopicInput, evidence: dict) -> dict:
        self.publications.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.publications.resolve() != self.publications:
            raise ValueError("Singleton output requires a local publication directory")
        with (self.root / ".writer.lock").open("a") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            old, previous = self._read() if self.pointer.exists() or self.pointer.is_symlink() else (None, None)
            previous_topics = previous["payload"]["catalog"]["topics"] if previous else ()
            catalog = build_catalog(view, previous_topics)
            gold = project_gold(catalog)
            identity = view.manifest["identity"]
            payload = {
                "catalog": catalog, "gold": gold, "silver_snapshot": identity["silver_snapshot"],
                "input_as_of": identity["silver_as_of"],
                "documents": [
                    {**dict(zip(KEY, key, strict=True)), **{field: evidence.get(key, {}).get(field) for field in PRESENTATION}}
                    for key in sorted((doc.source, doc.doc_id, doc.revision_id) for doc in view.documents.values())
                ],
            }
            generation = digest(payload)
            reused = old is not None and generation == old.generation
            publication = old.publication if reused else f"{generation}-{uuid4().hex}"
            with self.current() as (manifest, members, _, rights):
                now = datetime.now(UTC)
                self._present(payload, manifest, members, rights, now)
                if any(row[field] is not None and not display_allowed(
                    rights, {**row, "dataset": self.source.space.dataset}, field, now,
                ) for row in payload["documents"] for field in PRESENTATION):
                    raise PermissionError("Singleton display rights changed before publication")
                if not reused:
                    record = {"publication": publication, "published_at": now.isoformat(), "payload": payload}
                    target = self.publications / f"{publication}.json"
                    with stage_json(target, record) as staged, stage_json(self.pointer, {
                        "schema_version": VERSION, "generation": generation, "publication": publication,
                    }) as staged_pointer:
                        check_rights_time(rights, now)
                        os.rename(staged, target)
                        fsync_directory(self.publications)
                        check_rights_time(rights, now)
                        os.replace(staged_pointer, self.pointer)
                        fsync_directory(self.root)
                else:
                    check_rights_time(rights, now)
            return {
                "generation": generation, "publication": publication, "topic_input_generation": view.generation,
                "topics": len(catalog["topics"]), "members": len(catalog["members"]), "reused": reused,
            }
