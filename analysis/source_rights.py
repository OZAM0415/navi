"""Evaluate versioned source permissions and synchronize their local publication."""

import fcntl
import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from analysis.event_catalog import atomic_json
from analysis.events import digest, utc

PURPOSES = frozenset({
    "collect", "persist_metadata", "embed", "persist_vector", "analyze", "index_search", "display_evidence",
})
REQUIRED = {"dataset", "source", "policy_id", "evidence_ref", "effective_from", "expires_at", "permissions"}


def nonempty(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip()) and value == value.strip()


def unique_fields(pairs: list[tuple[str, object]]) -> dict:
    row = dict(pairs)
    if len(row) != len(pairs):
        raise ValueError("Repeated field in rights policy")
    return row


@dataclass(frozen=True)
class Decision:
    status: str
    reason: str
    decision_id: str
    policy_ids: tuple[str, ...]
    evidence_refs: tuple[str, ...]


@dataclass(frozen=True)
class RightsSnapshot:
    generation: str
    policies: tuple[dict, ...]

    @classmethod
    def parse(cls, raw: dict) -> "RightsSnapshot":
        if (not isinstance(raw, dict) or set(raw) != {"schema_version", "policies"}
                or type(raw["schema_version"]) is not int or raw["schema_version"] != 1
                or not isinstance(raw["policies"], list)):
            raise ValueError("Expected source rights v1")
        policies = []
        for row in raw["policies"]:
            if (not isinstance(row, dict) or not REQUIRED <= row.keys()
                    or set(row) - (REQUIRED | {"doc_id", "revision_id", "revoked"})):
                raise ValueError("Invalid rights policy fields")
            if row["dataset"] not in ("mock", "real") or not all(
                nonempty(row[key]) for key in ("source", "policy_id", "evidence_ref", "effective_from")
            ):
                raise ValueError("Invalid rights policy identity")
            if (("doc_id" in row) != ("revision_id" in row)
                    or any(not nonempty(row[key]) for key in ("doc_id", "revision_id") if key in row)
                    or type(row.get("revoked", False)) is not bool):
                raise ValueError("Invalid rights exception")
            if row["expires_at"] is not None and not nonempty(row["expires_at"]):
                raise ValueError("Invalid rights expiry")
            start = utc(row["effective_from"])
            end = None if row["expires_at"] is None else utc(row["expires_at"])
            if end is not None and end <= start:
                raise ValueError("Empty rights validity interval")
            if not isinstance(row["permissions"], dict) or set(row["permissions"]) - PURPOSES:
                raise ValueError("Invalid rights purposes")
            permissions = {}
            for purpose, fields in row["permissions"].items():
                if fields is not None and (not isinstance(fields, list) or not all(map(nonempty, fields))):
                    raise ValueError("Invalid permitted fields")
                permissions[purpose] = None if fields is None else sorted(set(fields))
            policies.append({**row, "effective_from": start, "expires_at": end, "permissions": permissions})
        policies.sort(key=lambda row: row["policy_id"])
        if len({row["policy_id"] for row in policies}) != len(policies):
            raise ValueError("Repeated rights policy ID")
        return cls(digest({"schema_version": 1, "policies": policies}), tuple(policies))

    def decide(
        self, dataset: str, source: str, doc_id: str | None, revision_id: str | None,
        purpose: str, fields: tuple[str, ...], *, at: datetime,
    ) -> Decision:
        if (purpose not in PURPOSES or not all(map(nonempty, fields)) or at.tzinfo is None
                or (doc_id is None) != (revision_id is None)):
            raise ValueError("Invalid rights request")
        now = at.astimezone(UTC).isoformat(timespec="microseconds")
        relevant = [
            row for row in self.policies
            if row["dataset"] == dataset and row["source"] == source
            and ("doc_id" not in row or (row["doc_id"], row["revision_id"]) == (doc_id, revision_id))
            and row["effective_from"] <= now
        ]
        revoked = [row for row in relevant if row.get("revoked", False)]
        current = [row for row in relevant if row["expires_at"] is None or now < row["expires_at"]]
        sources = [row for row in current if "doc_id" not in row]
        exceptions = [row for row in current if "doc_id" in row]
        historical_exceptions = [row for row in relevant if "doc_id" in row]
        governing = revoked or current or relevant
        if revoked:
            status, reason = "denied", "revoked"
        elif len(sources) > 1 or len(exceptions) > 1:
            status, reason = "denied", "conflicting_policy"
        elif (historical_exceptions and not exceptions) or (not sources and relevant):
            status, reason = "unverified", "expired_policy"
        elif not sources or any(purpose not in row["permissions"] for row in current):
            status, reason = "unverified", "purpose_unverified"
        elif any(row["permissions"][purpose] is None for row in current):
            status, reason = "denied", "purpose_denied"
        elif any(not set(fields).issubset(row["permissions"][purpose]) for row in current):
            status, reason = "denied", "fields_denied"
        else:
            status, reason = "allowed", "explicit_allow"
        ids = tuple(row["policy_id"] for row in governing)
        refs = tuple(row["evidence_ref"] for row in governing)
        key = digest([self.generation, dataset, source, doc_id, revision_id, purpose, sorted(set(fields)),
                      status, reason, ids, refs])
        return Decision(status, reason, key, ids, refs)


class RightsStore:
    def __init__(self, path: Path) -> None:
        self.path = path.resolve()

    def load(self) -> RightsSnapshot:
        return RightsSnapshot.parse(json.loads(self.path.read_bytes(), object_pairs_hook=unique_fields))

    @contextmanager
    def locked(
        self, *, exclusive: bool = False, read_only: bool = False, blocking: bool = True,
    ) -> Iterator[None]:
        lock_path = self.path.with_name(f".{self.path.name}.lock")
        if read_only and exclusive:
            raise ValueError("Read-only rights locks must be shared")
        with lock_path.open("rb" if read_only else "a") as lock:
            operation = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
            fcntl.flock(lock.fileno(), operation if blocking else operation | fcntl.LOCK_NB)
            yield

    def replace(self, value: dict) -> RightsSnapshot:
        snapshot = RightsSnapshot.parse(value)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.locked(exclusive=True):
            atomic_json(self.path, {"schema_version": 1, "policies": snapshot.policies})
        return snapshot
