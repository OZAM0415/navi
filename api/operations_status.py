"""Small, read-only observations for the configured real operations profile."""

import math
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime, ConfigDict

from analysis.topic_serving_inputs import checked_head
from analysis.topic_serving_store import INVALID, as_of, hash_id, object_json, pointer, read_manifest
from api.repository import ReadState
from api.schemas import Record
from api.topic_profile import TopicProfile

PATH = "/api/v1/operations/status"
UNREADABLE = (*INVALID, RuntimeError)
MAX_RECORD_BYTES = 64 * 1024
State = Literal["healthy", "running", "pending", "disabled", "blocked", "failed", "unknown"]
Evidence = Literal["response", "configuration", "ledger", "publication", "probe", "none"]
Result = Literal["succeeded", "running", "skipped", "blocked", "failed", "interrupted"]
JOB_LANES = {
    "collect": "collect", "silver": "process", "embedding": "process", "topic_input": "process",
    "topic_candidates": "process", "catalog": "process", "industry_profiles": "process",
    "gold_capture": "process", "gold": "process", "industry": "process", "search_export": "process",
    "search_index": "index", "serving": "process",
}
RESULT_STATES = {
    "succeeded": "healthy", "running": "running", "skipped": "pending", "blocked": "blocked",
    "failed": "failed", "interrupted": "pending",
}
DISABLED_REASONS = {"collection_disabled", "document_embedding_disabled", "industry_disabled", "search_disabled"}
WAIT_REASONS = {
    "no_bronze", "silver_not_ready", "spark_active_application", "backoff", "shutdown", "launch_gate_busy",
    "topic_input_not_ready", "gold_capture_not_ready", "industry_not_ready", "search_export_not_ready",
}
PUBLIC_REASONS = DISABLED_REASONS | WAIT_REASONS | {
    "verified_completion", "verified_existing_artifact", "recovered_artifact", "document_gpu_unavailable",
    "profile_gpu_unavailable", "spark_unavailable", "industry_inputs_unavailable", "collection_approval_unavailable",
    "collection_budget_reached",
    "collection_response_unverified", "previous_collection_unresolved", "collection_reservation_unverified",
    "collection_bronze_unverified", "collection_completion_unavailable", "collection_completion_unverified",
    "silver_integrity_failed", "search_export_stale", "search_export_unverified", "output_unverified",
    "attempts_exhausted", "terminal_failure", "ambiguous_attempt", "timeout", "shutdown_timeout", "signal",
}
GPU_RESULTS = {
    "ready": ("healthy", None), "not_ready": ("pending", "gpu_not_ready"),
    "unreachable": ("failed", "gpu_unreachable"), "incompatible": ("blocked", "gpu_model_unverified"),
}


class ComponentStatus(Record):
    model_config = ConfigDict(extra="forbid")
    name: str
    state: State = "unknown"
    evidence: Evidence = "none"
    reason: str | None = None
    observed_at: AwareDatetime | None = None
    counts: dict[str, int] = {}
    generation: str | None = None
    publication: str | None = None
    analysis_as_of: AwareDatetime | None = None
    published_at: AwareDatetime | None = None
    schedule: str | None = None


class JobStatus(Record):
    model_config = ConfigDict(extra="forbid")
    name: str
    state: State = "unknown"
    result: Result | None = None
    reason: str | None = None
    started_at: AwareDatetime | None = None
    finished_at: AwareDatetime | None = None
    last_success_at: AwareDatetime | None = None
    elapsed_seconds: float | None = None


class OperationsStatus(Record):
    model_config = ConfigDict(extra="forbid")
    dataset: Literal["real"] = "real"
    checked_at: AwareDatetime
    components: list[ComponentStatus]
    jobs: list[JobStatus]


def instant(value: object) -> datetime | None:
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        result = datetime.fromisoformat(value)
        return result.astimezone(UTC) if result.tzinfo is not None else None
    except (ValueError, OverflowError):
        return None


def json_file(path: Path, *, under: Path | None = None) -> dict:
    if (not path.is_absolute() or path.resolve() != path
            or under is not None and under not in path.parents or not path.is_file()):
        raise FileNotFoundError
    with path.open("rb") as stream:
        raw = stream.read(MAX_RECORD_BYTES + 1)
    if len(raw) > MAX_RECORD_BYTES:
        raise ValueError("Operations record exceeds its size limit")
    return object_json(raw)


def read_config(config: Path | None, root: Path) -> tuple[dict, Path | None]:
    if config is not None:
        try:
            value = json_file(config)
            if (type(value.get("schema_version")) is not int or value["schema_version"] != 1
                    or value.get("dataset", "real") != "real" or value.get("data_root") != str(root)):
                raise ValueError
            state_root = Path(value["state_root"])
            if (not root.is_absolute() or root.resolve() != root or root not in state_root.parents
                    or state_root.resolve() != state_root):
                raise ValueError
            return value, state_root
        except UNREADABLE:
            pass
    return {}, None


def job_file(path: Path, root: Path, lane: str, name: str) -> dict:
    try:
        row = json_file(path, under=root)
        timestamp = row.get("started_at") if row.get("status") == "running" else row.get("finished_at")
        if ((row.get("dataset"), row.get("lane"), row.get("job")) == ("real", lane, name)
                and row.get("status") in RESULT_STATES and instant(timestamp) is not None):
            return row
    except UNREADABLE:
        pass
    return {}


def public_counts(record: dict, *fields: str) -> dict[str, int]:
    values = record.get("metrics")
    if not isinstance(values, dict):
        return {}
    return {field: values[field] for field in fields
            if type(values.get(field)) is int and 0 <= values[field] <= 2**53 - 1}


def receipt(record: dict) -> dict:
    value = record.get("receipt")
    return value if isinstance(value, dict) else {}


def seconds(value: object) -> float | None:
    return float(value) if type(value) in (float, int) and 0 <= value <= 2**53 - 1 and math.isfinite(value) else None


@dataclass(frozen=True)
class JobObservation:
    status: JobStatus
    success: dict

    def component(self, name: str, **fields) -> ComponentStatus:
        evidence = "ledger" if self.status.result else "configuration" if self.status.state == "disabled" else "none"
        return ComponentStatus(name=name, state=self.status.state, reason=self.status.reason,
                               observed_at=self.status.finished_at or self.status.started_at, evidence=evidence, **fields)

    def generation(self) -> str | None:
        value = receipt(self.success).get("generation")
        return value if hash_id(value) else None


def observe_job(root: Path | None, name: str, lane: str, disabled: str | None) -> JobObservation:
    latest, success = {}, {}
    if root is not None:
        directory = root / "v1/real" / lane / name
        latest = job_file(directory / "latest.json", root, lane, name)
        success = job_file(directory / "last-success.json", root, lane, name)
        if success.get("status") != "succeeded" or instant(success.get("finished_at")) is None:
            success = {}
    result, reason = latest.get("status"), latest.get("reason")
    if not isinstance(reason, str) or reason not in PUBLIC_REASONS:
        reason = {"blocked": "operation_blocked", "failed": "operation_failed"}.get(result)
    state = RESULT_STATES.get(result, "unknown")
    if disabled or reason in DISABLED_REASONS:
        state, reason = "disabled", disabled or reason
    elif result == "skipped" and reason == "verified_completion":
        state = "healthy"
    elif reason in WAIT_REASONS:
        state = "pending"
    return JobObservation(JobStatus(
        name=name, state=state, result=result, reason=reason,
        started_at=instant(latest.get("started_at")), finished_at=instant(latest.get("finished_at")),
        last_success_at=instant(success.get("finished_at")), elapsed_seconds=seconds(latest.get("elapsed_seconds")),
    ), success)


def gpu_status(root: Path | None) -> ComponentStatus:
    if root is not None:
        try:
            record = json_file(root / "v1/real/process/gpu-readiness.json", under=root)
            if record.get("dataset") == "real" and (observed := instant(record.get("observed_at"))):
                state, reason = GPU_RESULTS[record["result"]]
                return ComponentStatus(name="gpu", state=state, evidence="probe", reason=reason, observed_at=observed)
        except UNREADABLE:
            pass
    return ComponentStatus(name="gpu", reason="gpu_unobserved")


def topic_publication(root: Path) -> tuple[ComponentStatus, dict]:
    name = "topic_serving"
    try:
        raw = json_file(root / "topic-profile.json", under=root)
        profile = TopicProfile.model_validate(raw)
        if (any(root not in path.parents or path.resolve() != path for path in profile.paths(collection_at=root))
                or profile.silver.parts[-2:] != ("v1", "real")
                or profile.topic_gold_profile.parts[-4:-1] != ("v1", "real", "active")
                or not hash_id(profile.topic_gold_profile.name)):
            raise ValueError
        directory = profile.serving_root / "v1/real/active" / profile.topic_gold_profile.name
        if directory.resolve() != directory:
            raise ValueError
        gold = checked_head(profile.topic_gold_profile)
        selected = pointer(directory)
        if gold is None or selected is None or gold != selected["parent"]:
            return ComponentStatus(name=name, state="pending", reason="topic_not_published"), {}
        ref = selected["current"]
        _, manifest = read_manifest(directory, ref.generation, ref.publication)
        identity = manifest["identity"]
        parent = identity["parent"]
        if (parent["topic_gold_generation"] != gold or parent["dataset"] != "real"
                or as_of(parent) != as_of(selected)):
            raise ValueError
        return ComponentStatus(
            name=name, state="healthy", evidence="publication", generation=ref.generation,
            publication=ref.publication, analysis_as_of=instant(parent["analysis_as_of"]),
            published_at=instant(manifest["published_at"]),
            counts={key: identity["tables"][key]["count"] for key in ("topics", "documents")},
        ), identity["features"]
    except FileNotFoundError:
        return ComponentStatus(name=name, state="pending", reason="topic_not_published"), {}
    except UNREADABLE:
        return ComponentStatus(name=name, state="unknown", reason="topic_publication_unverified"), {}


def feature_status(name: str, feature: dict, disabled: str | None, job: JobObservation) -> ComponentStatus:
    if disabled:
        return ComponentStatus(name=name, state="disabled", evidence="configuration", reason=disabled)
    if feature.get("state") == "ready":
        ref = feature["reference"]
        generation, publication = ref.get("generation"), ref.get("publication")
        if hash_id(generation) and (name != "faiss" or isinstance(publication, str) and re.fullmatch(
            rf"{generation}-(?:[0-9a-f]{{32}}|[a-z0-9_]{{8}})", publication,
        )):
            return ComponentStatus(name=name, state="healthy", evidence="publication", generation=generation,
                                   publication=publication if name == "faiss" else None)
        return ComponentStatus(name=name, state="unknown", reason="feature_unverified")
    if feature.get("state") in {"corrupt", "stale_parent", "unavailable"}:
        return ComponentStatus(name=name, state="blocked", evidence="publication", reason="feature_unverified")
    return ComponentStatus(name=name, state="pending", reason="feature_not_published",
                           observed_at=job.status.last_success_at)


def event_status(state: ReadState) -> ComponentStatus:
    if state.view is None and state.loading_failed:
        return ComponentStatus(name="event_serving", state="failed", evidence="response",
                               reason="event_publication_unverified")
    if state.view is None or state.view.generation.dataset != "real":
        return ComponentStatus(name="event_serving", state="pending", reason="event_not_published")
    generation = state.view.generation
    return ComponentStatus(
        name="event_serving", state="healthy", evidence="response",
        reason="event_previous_publication" if state.previous else None, generation=generation.serving_generation,
        analysis_as_of=generation.analysis_as_of, counts={"events": len(state.view.events)},
    )


def operations_status(root: Path, config_path: Path | None, schedule: str | None, event: ReadState,
                      *, query_configured: bool) -> OperationsStatus:
    now = datetime.now(UTC)
    config, state_root = read_config(config_path, root)
    industry_disabled = "industry_disabled" if config and config.get("industry_workbook") is None else None
    search_disabled = "search_disabled" if config and config.get("search", False) is False else None
    disabled = {
        "collect": "collection_disabled" if config and config.get("collection_approval") is None else None,
        "embedding": "document_embedding_disabled"
        if config and config.get("enable_document_embedding", False) is False else None,
        "industry": industry_disabled, "industry_profiles": industry_disabled,
        "search_index": search_disabled, "search_export": search_disabled,
    }
    jobs = {name: observe_job(state_root, name, lane, disabled.get(name)) for name, lane in JOB_LANES.items()}
    silver = public_counts(jobs["silver"].success, "input_count", "document_revision_count", "quarantine_count")
    if len(silver) == 3 and (duplicates := silver["input_count"] - silver["document_revision_count"]
                             - silver["quarantine_count"]) >= 0:
        silver["duplicate_count"] = duplicates
    bronze = public_counts(jobs["collect"].success, "documents")
    if "input_count" in silver:
        bronze["input_count"] = silver["input_count"]
    completion = receipt(jobs["collect"].success).get("status")
    candidate = receipt(jobs["topic_candidates"].success)
    candidate_counts = public_counts(jobs["topic_candidates"].success, "candidates")
    if not candidate_counts:
        candidate_counts = public_counts({"metrics": candidate}, "candidates")
    topic, features = topic_publication(root)
    industry = feature_status("industry_gold", features.get("industry", {}), industry_disabled, jobs["industry"])
    faiss = feature_status("faiss", features.get("search", {}), search_disabled, jobs["search_index"])
    topic_search = faiss.model_copy(update={"name": "topic_search"}) if query_configured else ComponentStatus(
        name="topic_search", state="disabled", evidence="configuration", reason="query_not_configured",
    )
    embedding = jobs["embedding"].component("embedding", counts=public_counts(
        jobs["embedding"].success, "queue_candidates", "legacy_queue_count", "embedded", "already_embedded",
        "already_failed", "already_final", "deferred", "retryable_error", "permanent_error",
        "invalid_silver_item",
    ))
    if embedding.state == "healthy" and (queued := embedding.counts.get("queue_candidates", 0)) > 0:
        if embedding.counts.get("deferred", 0) + embedding.counts.get("retryable_error", 0) == queued:
            embedding = embedding.model_copy(update={"state": "pending", "reason": "embedding_retry_pending"})
        elif embedding.counts.get("already_failed", 0) + embedding.counts.get("permanent_error", 0) == queued:
            embedding = embedding.model_copy(update={"state": "failed", "reason": "embedding_items_failed"})
    stages = [
        ComponentStatus(name="backend", state="healthy", evidence="response", observed_at=now),
        jobs["collect"].component("collector", schedule=schedule if schedule and re.fullmatch(
            r"[0-9A-Za-z*/?,-]+(?: +[0-9A-Za-z*/?,-]+){4}", schedule,
        ) else None),
        ComponentStatus(name="bronze", state="healthy" if bronze else "unknown", evidence="ledger" if bronze else "none",
                        reason=completion if isinstance(completion, str) and completion in {
                            "published", "source_empty", "filtered_empty",
                        } else None, counts=bronze),
        jobs["silver"].component("silver", counts=silver),
        gpu_status(state_root),
        embedding,
        jobs["topic_input"].component("topic_input", generation=jobs["topic_input"].generation(),
                                      counts=public_counts(jobs["topic_input"].success, "documents")),
        jobs["topic_candidates"].component("topic_candidates", generation=jobs["topic_candidates"].generation(),
                                           counts=candidate_counts),
        jobs["catalog"].component("catalog", generation=jobs["catalog"].generation(),
                                  counts=public_counts(jobs["catalog"].success, "topics", "pending")),
        jobs["gold"].component("topic_gold", generation=jobs["gold"].generation()),
        industry, faiss, topic, event_status(event), topic_search,
    ]
    return OperationsStatus(checked_at=now, components=stages, jobs=[job.status for job in jobs.values()])
