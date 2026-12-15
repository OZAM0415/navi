"""Configured source selection and read compatibility for historical policy captures."""

from dataclasses import dataclass
from datetime import datetime

from analysis.events import digest
from analysis.real_preview import topic_source
from analysis.source_rights import RightsSnapshot


@dataclass(frozen=True)
class SourceScope:
    dataset: str
    source: str

    def __post_init__(self) -> None:
        if self.source != topic_source(self.dataset):
            raise ValueError("Source does not match the selected Topic dataset")

    @property
    def generation(self) -> str:
        return digest(self.record())

    def record(self) -> dict:
        return {"scope_version": 1, "dataset": self.dataset, "source": self.source}

    def contains(self, dataset: str, source: str) -> bool:
        return (self.dataset, self.source) == (dataset, source)

    @classmethod
    def parse(cls, record: dict) -> "SourceScope":
        if (not isinstance(record, dict) or set(record) != {"scope_version", "dataset", "source"}
                or type(record["scope_version"]) is not int or record["scope_version"] != 1):
            raise ValueError("Invalid Topic source scope")
        return cls(record["dataset"], record["source"])


type Eligibility = SourceScope | RightsSnapshot


def capture_eligibility(snapshot: Eligibility) -> dict:
    if isinstance(snapshot, SourceScope):
        return {"source_scope": snapshot.record()}
    return {"rights": {"schema_version": 1, "policies": snapshot.policies}}


def captured_eligibility(capture: dict) -> Eligibility:
    if "source_scope" in capture:
        if "rights" in capture:
            raise ValueError("Conflicting Topic eligibility captures")
        scope = SourceScope.parse(capture["source_scope"])
        if scope.dataset != capture["dataset"]:
            raise ValueError("Captured source scope differs from the Topic dataset")
        return scope
    return RightsSnapshot.parse(capture["rights"])


def permits(snapshot: Eligibility, dataset: str, source: str, doc_id: str | None, revision_id: str | None,
            purpose: str, fields: tuple[str, ...], *, at: datetime) -> bool:
    if isinstance(snapshot, SourceScope):
        return snapshot.contains(dataset, source)
    return snapshot.decide(dataset, source, doc_id, revision_id, purpose, fields, at=at).status == "allowed"


def next_policy_boundary(snapshot: Eligibility, now: datetime, *, dataset: str | None = None,
                         source: str | None = None) -> datetime | None:
    if isinstance(snapshot, SourceScope):
        return None
    times = (datetime.fromisoformat(row[field]) for row in snapshot.policies
             if (dataset is None or row["dataset"] == dataset) and (source is None or row["source"] == source)
             for field in ("effective_from", "expires_at") if row[field] is not None)
    return min((at for at in times if at > now), default=None)
