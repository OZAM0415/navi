"""Reconcile the existing NABI real-data jobs using their artifact contracts."""

import fcntl
import json
import os
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener
from uuid import uuid4

from ai.contract import DIMENSION, model_for
from ai.consumer import DeliveryError, EMBEDDING_RECONCILIATION, EmbeddingClient, document_embedding_token, embedding_state_ref
from analysis.event_catalog import atomic_json
from analysis.events import digest, utc
from analysis.real_preview import validate_topic_space
from analysis.search_contract import HASH, checksum, fsync_directory
from analysis.source_rights import unique_fields
from analysis.topic_candidates import DEFAULT_THRESHOLD, TopicCandidateStore, checked_threshold
from analysis.topic_catalog import TopicCatalog
from analysis.topic_serving_store import check_files, pointer as serving_pointer, read_manifest
from analysis.topics import load_policy, load_space
from jobs.batch import topic_gold_publication as gold
from jobs.batch.topic_gold_inputs import Inputs, capture_profile, generation_identity, read_capture, scoring_settings, window_bounds
from jobs.batch.topic_input import TopicInputs, operation_input_evidence
from jobs.batch.topic_search_inputs import expected_population, verified_snapshot
from jobs.operations_runner import Job, Runner
from jobs.silver_snapshot import (
    PROCESSING_VERSION, batch_directories, checkpoint_rows, select_silver, source_logs, verified_silver_content,
)

EXPECTED = (OSError, ValueError, KeyError, TypeError, RuntimeError)
PROCESS_JOBS = ("silver", "embedding", "topic_input", "topic_candidates", "catalog", "industry_profiles", "gold_capture",
                "gold", "industry", "search_export", "serving")
RETRY_CODES = (1, 75)  # Internal batch failures are bounded, with no provider request replay.


@dataclass(frozen=True)
class Config:
    data_root: Path
    collections: Path
    silver: Path
    checkpoint: Path
    state_root: Path
    workspace: Path
    space: Path
    policy: Path
    scoring: Path
    spark_status_url: str
    ai_origin: str | None = None
    enable_document_embedding: bool = False
    search: bool = False
    corroboration: Path | None = None
    industry_workbook: Path | None = None
    industry_profiles: Path | None = None
    industry_settings: Path | None = None
    industry_profile_source: Path | None = None
    collection_approval: Path | None = None
    dataset: str = "real"
    candidate_similarity_threshold: float = DEFAULT_THRESHOLD

    @property
    def silver_real(self):
        return self.silver / "v1/real"

    @property
    def bronze(self):
        return self.collections / "bronze/v1"


def read(path: Path) -> dict:
    value = json.loads(path.read_bytes(), object_pairs_hook=unique_fields)
    if not isinstance(value, dict):
        raise ValueError("Expected a configuration or receipt object")
    return value


def load(path: Path) -> Config:
    raw = read(path)
    if type(raw.get("schema_version")) is not int or raw.pop("schema_version") != 1:
        raise ValueError("Unsupported operations configuration")
    raw.pop("rights", None)  # Input compatibility with deployments that published policy-bound Topic v1.
    path_fields = (
        "data_root", "collections", "silver", "checkpoint", "state_root", "workspace", "space", "policy",
        "scoring", "corroboration", "industry_workbook", "industry_profiles", "industry_settings",
        "industry_profile_source", "collection_approval",
    )
    for field in path_fields:
        if field in raw and raw[field] is not None:
            raw[field] = Path(raw[field])
            if not raw[field].is_absolute() or raw[field].resolve() != raw[field]:
                raise ValueError(f"Expected a canonical absolute path for {field}")
    config = Config(**raw)
    if config.dataset != "real" or any(
        type(getattr(config, flag)) is not bool for flag in ("enable_document_embedding", "search")
    ):
        raise ValueError("Operations requires the explicitly selected real profile")
    checked_threshold(config.candidate_similarity_threshold)
    for field in path_fields[1:]:
        value = getattr(config, field)
        if value and config.data_root not in value.parents and not (field == "collections" and value == config.data_root):
            raise ValueError(f"Path outside the configured data volume: {field}")
    output = (config.silver, config.checkpoint, config.state_root, config.workspace)
    for field in path_fields[1:]:
        value = getattr(config, field)
        if field == "collections":
            collection_paths = (value / "bronze", value / "state", value / "staging", value / "collection-runs")
            if any(path == other or path in other.parents or other in path.parents
                   for path in collection_paths for other in output):
                raise ValueError("Overlapping collection and analysis paths")
        elif value and any(value != other and (value in other.parents or other in value.parents) for other in output):
            raise ValueError(f"Overlapping mutable data path: {field}")
    if len(set(output)) != len(output):
        raise ValueError("Mutable data paths must be distinct")
    if config.industry_profiles and config.industry_profile_source:
        raise ValueError("Choose approved precomputed industry profiles or reviewed source text")
    if bool(config.industry_workbook) != bool(config.industry_settings) or bool(config.industry_workbook) != bool(
        config.industry_profiles or config.industry_profile_source
    ):
        raise ValueError("Industry requires a workbook, profiles and settings together")
    return config


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def local_status(url: str) -> dict:
    peer = urlsplit(url)
    if (peer.scheme not in ("https", "http") or not peer.hostname or peer.username or peer.password
            or peer.query or peer.fragment or peer.path not in ("/json/", "/ready")):
        raise ValueError("Invalid service readiness endpoint")
    with build_opener(ProxyHandler({}), NoRedirect()).open(url, timeout=3) as response:
        body = response.read(1_048_577)
    if len(body) > 1_048_576:
        raise ValueError("Readiness response too large")
    value = json.loads(body)
    if not isinstance(value, dict):
        raise ValueError("Expected readiness object")
    return value


def spark_probe(config):
    try:
        status = local_status(config.spark_status_url)
        if status.get("status") != "ALIVE" or not any(w.get("state") == "ALIVE" for w in status["workers"]):
            return "spark_unavailable"
        if status["activeapps"] or status.get("activedrivers"):
            return "spark_active_application"
    except (*EXPECTED, URLError):
        return "spark_unavailable"
    return None


def gpu_ready(config, token_name):
    documents = token_name == "NABI_AI_REAL_DOCUMENT_TOKEN"
    token = document_embedding_token() if documents else os.getenv(token_name)
    if not config.ai_origin or not token:
        return False
    try:
        model = model_for("cuda")
        expected = {**model.identity(), "status": "ready", "dimension": DIMENSION,
                    "inference_mode": "cuda"}
        status = local_status(config.ai_origin.rstrip("/") + "/ready")
        result = "ready" if all(status.get(key) == value for key, value in expected.items()) else "incompatible"
        if result == "ready" and documents:
            EmbeddingClient(config.ai_origin, token, timeout=3).verify_document_access(model)
    except DeliveryError as error:
        result = "unreachable" if error.retryable else "incompatible"
    except HTTPError as error:
        result = "not_ready"
        if error.fp is not None:
            error.close()
    except OSError:
        result = "unreachable"
    except (*EXPECTED, URLError):
        result = "incompatible"
    # The status reader uses the existing probe, including when the job has to wait.
    # Losing telemetry must preserve the processing decision.
    try:
        atomic_json(config.state_root / "v1" / config.dataset / "process/gpu-readiness.json", {
            "dataset": config.dataset, "observed_at": datetime.now(UTC).isoformat(), "result": result,
        })
    except OSError:
        pass
    return result == "ready"


def files_ref(paths):
    return [(str(path), path.stat().st_size, path.stat().st_mtime_ns) for path in sorted(paths)]


def run_job(runner, name, evidence, module, *args, verify=None, spark=None, probe_existing=False):
    reference = digest(evidence)
    command = (sys.executable, "-B", "-m", module, *(str(value) for value in args))

    def checked(value):
        try:
            return verify(value) if verify else value
        except EXPECTED:
            return None

    def ready():
        if not spark:
            return None
        reason = spark_probe(spark)
        return reason

    return runner.execute(Job(
        name, reference, command, verify=checked, retry_codes=RETRY_CODES, preflight=ready,
        probe_existing=probe_existing,
    ))


def result(row):
    return row.get("receipt") if row["status"] in ("succeeded", "skipped") else None


EMBEDDING_OUTCOMES = (
    "embedded", "already_final", "deferred", "retryable_error", "permanent_error",
)


def verify_embedding(directory: Path, result: dict | None) -> dict | None:
    if not result or type(result.get("queue_candidates")) is not int or type(result.get("legacy_queue_count")) is not int:
        return None
    fields = (*EMBEDDING_OUTCOMES, "already_embedded", "already_failed", "invalid_silver_item")
    counts = {field: result.get(field, 0) for field in fields}
    if (any(type(value) is not int or value < 0 for value in counts.values())
            or not 0 <= result["legacy_queue_count"] <= result["queue_candidates"]
            or sum(counts[field] for field in EMBEDDING_OUTCOMES) != result["queue_candidates"]
            or counts["already_embedded"] + counts["already_failed"] != counts["already_final"]):
        return None
    fingerprint = result.get("embedding_state_ref")
    if not isinstance(fingerprint, str) or not HASH.fullmatch(fingerprint) or fingerprint != embedding_state_ref(directory):
        return None
    allowed = (*fields, "queue_candidates", "legacy_queue_count", "embedding_state_ref")
    return {field: result[field] for field in allowed if field in result}


def _last_checkpoint_log(directory):
    return max(
        (int(path.name) for path in directory.iterdir()
         if path.is_file() and not path.is_symlink() and path.name.isascii() and path.name.isdecimal()),
        default=-1,
    )


def _has_bronze_commits(logs, through, expected_bronze):
    remaining = {path: mtime // 1_000_000 for path, _, mtime in expected_bronze}
    compact = max((index for index, path in logs.items() if path.name.endswith(".compact")), default=0)
    for index, path in sorted(logs.items()):
        if index < compact:
            continue
        for row in checkpoint_rows(path):
            uri = urlsplit(row["path"])
            filename = unquote(uri.path)
            if (uri.scheme == "file" and not uri.netloc and not uri.query and not uri.fragment
                    and type(row["batchId"]) is int and row["batchId"] <= through
                    and type(row["timestamp"]) is int and remaining.get(filename) == row["timestamp"]):
                del remaining[filename]
        if not remaining:
            return True
    return not remaining


def _silver_receipt(config, checkpoint, expected_bronze, previous):
    offset = _last_checkpoint_log(checkpoint / "offsets")
    if offset < 0 or offset != _last_checkpoint_log(checkpoint / "commits"):
        return None
    commit_path = checkpoint / "commits" / str(offset)
    offset_path = checkpoint / "offsets" / str(offset)
    committed, = checkpoint_rows(commit_path)
    if type(committed.get("nextBatchWatermarkMs")) is not int:
        return None
    _, source = checkpoint_rows(offset_path)
    source_offset = source["logOffset"]
    if type(source_offset) is not int or source_offset < 0:
        return None
    logs = source_logs(checkpoint / "sources/0", source_offset)
    if source_offset not in logs:
        return None
    metadata = read(checkpoint / "metadata")
    binding = read(config.silver_real / "_stream.json")
    if (not isinstance(metadata.get("id"), str) or not metadata["id"] or binding != {
        "spark_query_id": metadata["id"], "bronze_path": str(config.bronze),
        "dataset": config.dataset, "processing_version": PROCESSING_VERSION,
    } or (checkpoint / "_silver_target").read_text() != str(config.silver_real)):
        return None
    batches = batch_directories(config.silver_real)
    if len(batches) != offset + 1 or any(int(path.name) != index for index, path in enumerate(batches)):
        return None
    counts = {"input_count": 0, "document_revision_count": 0, "quarantine_count": 0}
    for index, batch in enumerate(batches):
        metrics_file = batch / "metrics.json"
        metrics = read(metrics_file)
        if (batch.is_symlink() or metrics_file.is_symlink()
                or type(metrics["batch_id"]) is not int or metrics["batch_id"] != index
                or metrics["dataset"] != config.dataset or metrics["processing_version"] != PROCESSING_VERSION):
            return None
        for field in counts:
            value = metrics.get(field, 0)
            if type(value) is not int or value < 0:
                return None
            counts[field] += value
    if (files_ref(config.bronze.glob("source=policy-news/ingest_date=*/*.jsonl")) != expected_bronze
            or any(Path(path).is_symlink() for path, _, _ in expected_bronze)):
        return None
    receipt = {
        "bronze_ref": digest(expected_bronze),
        "silver_ref": verified_silver_content(config.silver_real, batches, config.workspace / "silver-verification"),
        "checkpoint_ref": digest([metadata, checksum(commit_path), checksum(offset_path),
                                   files_ref([logs[source_offset]])]),
        "offset": offset, "batches": len(batches), **counts,
    }
    # Spark may compact old source entries. A previously verified receipt for precisely
    # these inputs, checkpoint and output retains its proof after log housekeeping.
    return receipt if previous == receipt or _has_bronze_commits(logs, source_offset, expected_bronze) else None


def verified_silver(config, expected_bronze, previous=None):
    checkpoint = config.checkpoint / "silver-v1/real"
    try:
        with ((config.silver_real / ".writer.lock").open("rb") as output_lock,
              (checkpoint / ".writer.lock").open("rb") as checkpoint_lock):
            fcntl.flock(output_lock.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
            fcntl.flock(checkpoint_lock.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
            return _silver_receipt(config, checkpoint, expected_bronze, previous)
    except EXPECTED:
        return None


def analysis_root(config) -> Path:
    directory = config.workspace / "source-scope-v1"
    if directory.resolve() != directory:
        raise ValueError("Expected a canonical source-scoped analysis directory")
    return directory


def model_inputs(config):
    space = load_space(config.space)
    validate_topic_space(space)
    if space.dataset != config.dataset:
        raise ValueError("Operations does not mix real and Mock inputs")
    scoring_settings(read(config.scoring), space.dataset)
    root = analysis_root(config)
    source = TopicInputs(root / "input", None, space)
    catalog = TopicCatalog(root / "catalog", space, load_policy(config.policy))
    return source, catalog


def serving_refs(directory, parent):
    state = serving_pointer(directory)
    if state is None or state["parent"] != parent:
        return None
    current = state["current"]
    folder, manifest = read_manifest(directory, current.generation, current.publication)
    check_files(folder, manifest, manifest["identity"]["tables"])
    return {"generation": current.generation, "publication": current.publication,
            "features": {name: item["state"] for name, item in manifest["identity"]["features"].items()}}


def current_exchange(snapshots: Path, scope, value: dict | None) -> dict | None:
    paths = sorted(snapshots.glob("*/snapshot.json"), reverse=True)
    if value and value.get("snapshot"):
        prior = Path(value["snapshot"])
        if prior.parent == snapshots:
            paths.insert(0, prior / "snapshot.json")
    if not paths:
        return None
    parent = scope.parent()
    _, members, catalog = scope.pinned(parent)
    expected = expected_population(scope, parent, members, catalog)
    for manifest in paths:
        try:
            verified_snapshot(manifest.parent, scope, parent, expected=expected)
            return {"snapshot": str(manifest.parent)}
        except EXPECTED:
            continue
    return None


def prepare_industry(config, runner, common, *, build_profiles=True):
    if config.industry_workbook is None:
        return None
    profiles = config.industry_profiles
    workbook, settings = config.industry_workbook, config.industry_settings
    if config.industry_profile_source:
        evidence = [checksum(config.industry_profile_source), checksum(workbook), checksum(config.space)]
        profiles = config.workspace / "product-vectors" / (digest(evidence) + ".json")
        if not profiles.is_file():
            if not build_profiles:
                return None
            if not gpu_ready(config, "NABI_AI_REAL_PROFILE_TOKEN"):
                runner.blocked("industry_profiles", digest(evidence), "profile_gpu_unavailable", retryable=True)
                return None
            job = run_job(
                runner, "industry_profiles", [*evidence, *common], "jobs.batch.topic_industry_embeddings",
                "--workbook", workbook, "--profiles", config.industry_profile_source, "--space", config.space,
                "--endpoint", config.ai_origin, "--output", profiles,
                verify=lambda _: {"sha256": checksum(profiles)} if profiles.is_file() else None,
            )
            if result(job) is None:
                return None
    args = ("--workbook", workbook, "--profiles", profiles, "--settings", settings, "--space", config.space)
    # Official table, model and profile evidence are checked by the capture command.
    captures = analysis_root(config) / "industry-captures"
    receipt = run_job(runner, "industry_capture", [checksum(profiles), checksum(settings), *common],
                      "jobs.batch.topic_industry_gold", "capture", *args,
                      "--capture-root", captures,
                      verify=lambda value: value if value and Path(value["capture"]).is_file() else None)
    info = result(receipt)
    return (args, captures, Path(info["capture"])) if info else None


def process(config: Config, runner: Runner, only: str | None) -> int:
    now = runner.clock()
    root = analysis_root(config)
    bronze = files_ref(config.bronze.glob("source=policy-news/ingest_date=*/*.jsonl"))
    verification_root = config.workspace / "silver-verification"
    if bronze and (only is None or only == "silver"):
        row = run_job(
            runner, "silver", bronze, "jobs.streaming.bronze_to_silver", "--bronze-root", config.bronze,
            "--silver-root", config.silver, "--checkpoint-root", config.checkpoint, "--dataset", "real", "--available-now",
            "--verification-root", verification_root,
            spark=config, verify=lambda value: verified_silver(config, bronze, value), probe_existing=True,
        )
        silver_receipt = result(row)
        if silver_receipt is None:
            try:
                verified_silver_content(config.silver_real, batch_directories(config.silver_real), verification_root)
            except ValueError:
                return runner.blocked("silver", digest(bronze), "silver_integrity_failed")["exit_code"]
            except OSError:
                pass
        if only or silver_receipt is None:
            return row["exit_code"]
    elif only == "silver":
        return runner.skipped("silver", digest(bronze), "no_bronze")["exit_code"]
    else:
        reference = digest(bronze)
        silver_receipt = verified_silver(config, bronze, runner.completed_receipt("silver", reference))
        if silver_receipt is None:
            return runner.blocked(only or "silver", reference, "silver_not_ready", retryable=True)["exit_code"]

    src, catalog = model_inputs(config)
    source_scope = src.scope
    common = [source_scope.generation, checksum(config.space)]
    silver = silver_receipt["silver_ref"]
    state = config.workspace / "embeddings"
    embedding_state = state / "v1/real/cuda"
    vector_paths = tuple(embedding_state.glob("*/*.json"))
    retry_windows = []
    for path in vector_paths:
        row = read(path)
        if row["status"] in {"retryable_error", "in_progress"} and row.get("next_attempt_at_epoch", 0) <= now.timestamp():
            retry_windows.append([path.stem, row.get("attempt", 0)])
    if (only is None or only == "embedding") and config.enable_document_embedding:
        embed_evidence = [EMBEDDING_RECONCILIATION, silver, common, sorted(retry_windows)]
        if gpu_ready(config, "NABI_AI_REAL_DOCUMENT_TOKEN"):
            row = run_job(
                runner, "embedding", embed_evidence, "jobs.embedding_pending",
                "--silver-root", config.silver, "--state-root", state, "--dataset", "real",
                "--inference-mode", "cuda", "--endpoint", config.ai_origin,
                spark=config, verify=lambda value: verify_embedding(embedding_state, value),
            )
            if only:
                return row["exit_code"]
        elif only:
            return runner.blocked("embedding", digest(embed_evidence), "document_gpu_unavailable", retryable=True)["exit_code"]
        else:
            runner.blocked("embedding", digest(embed_evidence), "document_gpu_unavailable", retryable=True)
    elif only == "embedding":
        return runner.blocked("embedding", digest(common), "document_embedding_disabled")["exit_code"]

    def verify_catalog(value):
        current = catalog.pointers().get("current")
        if value and current == value["generation"]:
            item = catalog.read(current)
            if item["input_generation"] == current_input and catalog.origins_current(
                item, source_scope, runner.clock(),
            ):
                return value
        return None

    scoped = ("--silver-root", config.silver, "--collection-root", config.collections, "--input-root", root / "input",
              "--catalog", root / "catalog", "--space", config.space, "--policy", config.policy)
    as_of = max(utc(read(path / "metrics.json")["processed_at"]) for path in batch_directories(config.silver_real))
    if only is None or only == "topic_input":
        evidence = operation_input_evidence(silver, source_scope, state, src.space, as_of, now)
        operation_ref = digest(evidence)
        _, snapshot_ref = select_silver(config.silver_real, as_of)

        def verify_input(value):
            current = src.read_current()
            if current is None or src._pointer().get("current") != current["generation"]:
                return None
            if value is not None and value.get("generation") != current["generation"]:
                return None
            identity = current["identity"]
            if (identity.get("operation_input_ref") != operation_ref or identity["silver_snapshot"] != snapshot_ref
                    or identity["rights_generation"] != source_scope.generation or identity["silver_as_of"] != as_of):
                return None
            return {"generation": current["generation"]}

        row = run_job(
            runner, "topic_input", evidence,
            "jobs.batch.topic_input", "--silver-root", config.silver, "--embedding-state", state,
            "--space", config.space, "--as-of", as_of, "--output", root / "input",
            "--operation-input-ref", operation_ref, "--silver-verification-root", verification_root,
            spark=config, verify=verify_input,
        )
        if only or not result(row):
            return row["exit_code"]
    current = src.read_current()
    if current is None:
        return runner.blocked(only or "topic_input", digest([silver, common]), "topic_input_not_ready",
                              retryable=True)["exit_code"]
    current_input = current["generation"]
    if only in (None, "topic_candidates"):
        threshold = checked_threshold(config.candidate_similarity_threshold)
        candidate_root = root / "candidates"
        candidates = TopicCandidateStore(candidate_root, src, config.silver_real, verification_root=verification_root)

        def verify_candidates(value):
            active = candidates.read_active()
            if (value and value["generation"] == active["generation"]
                    and active["topic_input_generation"] == current_input
                    and active["similarity_threshold"] == threshold):
                return {**value, "candidates": len(active["candidates"])}
            return None

        row = run_job(
            runner, "topic_candidates", [current_input, threshold, checksum(config.policy)],
            "jobs.batch.topic_candidates", "--silver", config.silver_real, "--input-root", root / "input",
            "--space", config.space, "--policy", config.policy, "--silver-verification-root", verification_root,
            "--input-generation", current_input, "--similarity-threshold", threshold, "--output", candidate_root,
            spark=config, verify=verify_candidates,
        )
        if result(row):
            publish(config.data_root / "topic-candidate-profile.json", {
                "input": root / "input", "silver": config.silver_real, "space": config.space,
                "silver_verification": verification_root,
            })
        if only:
            return row["exit_code"]

    corroboration = ("--corroboration", config.corroboration) if config.corroboration else ()
    if only is None or only == "catalog":
        row = run_job(
            runner, "catalog", [current_input, checksum(config.policy),
                                 checksum(config.corroboration) if config.corroboration else None],
            "jobs.batch.topic_catalog", "--input-root", root / "input", "--catalog", root / "catalog",
            "--space", config.space, "--policy", config.policy, "--unit", current_input,
            *corroboration, spark=config, verify=verify_catalog,
        )
        if only or not result(row):
            return row["exit_code"]
    current_catalog = catalog.pointers()["current"]
    industry = None
    if only in (None, "industry_profiles", "industry", "gold_capture", "gold", "serving"):
        try:
            industry = prepare_industry(config, runner, common, build_profiles=only in (None, "industry_profiles"))
        except EXPECTED:
            runner.blocked("industry_profiles", digest(common), "industry_inputs_unavailable")
    if only == "industry_profiles":
        return 0 if industry else 78

    search_capture = None
    if config.search:
        from jobs.batch.topic_search_inputs import profile_capture
        search_capture = profile_capture(root / "search-settings")

    profile_config = read(config.scoring)
    normalized = scoring_settings(profile_config, "real")
    settings_id = digest(capture_profile(profile_config, normalized))
    floor, cutoff = window_bounds(now, normalized)
    capture_key = digest([current_input, current_catalog, common, checksum(config.scoring), floor, cutoff,
                          checksum(industry[2]) if industry else None, str(search_capture)])
    captures = root / "gold-captures" / capture_key

    def matches_capture(fixed):
        return (fixed["topic_input_generation"] == current_input and fixed["topic_catalog_generation"] == current_catalog
                and fixed["rights_generation"] == source_scope.generation and digest(fixed["profile"]) == settings_id)

    def verify_capture(_):
        candidates = sorted(captures.glob("*.json"))
        for candidate in candidates:
            try:
                fixed = read_capture(candidate)
                if matches_capture(fixed):
                    return {"capture": str(candidate)}
            except EXPECTED:
                continue
        return None

    gold_profile = root / "gold/v1/real/active" / settings_id
    if only in (None, "gold_capture", "gold"):
        row = run_job(runner, "gold_capture", capture_key, "jobs.batch.topic_gold", "capture", *scoped,
                      "--profile", config.scoring, "--capture-root", captures, verify=verify_capture)
        if only == "gold_capture" or not result(row):
            return row["exit_code"]
        gold_capture = result(row)["capture"]
        identity = generation_identity(read_capture(Path(gold_capture)), "pit", True)
        generation = digest(identity)
    else:
        # A dependent manual job uses the same exact G01 as the completed scheduled job.
        # Optional facility readiness can have changed since that capture was published.
        try:
            generation = gold.pointer(gold_profile)[0]
            identity = gold.read_generation(gold_profile, generation)["identity"]
            fixed = identity["input_capture"]
            if not matches_capture(fixed) or identity != generation_identity(fixed, "pit", True):
                raise ValueError("Active Gold capture does not match the current core inputs")
        except EXPECTED:
            return runner.blocked(only, capture_key, "gold_capture_not_ready", retryable=True)["exit_code"]

    def verify_gold(_):
        if gold.pointer(gold_profile)[0] != generation:
            return None
        return {"generation": gold.read_generation(gold_profile, generation)["generation"]}

    if only in (None, "gold"):
        row = run_job(runner, "gold", generation, "jobs.batch.topic_gold", "run", *scoped, "--capture", gold_capture,
                      "--gold-root", root / "gold", "--mode", "pit", "--active", spark=config, verify=verify_gold)
        if only or not result(row):
            return row["exit_code"]
    scope = ("--silver", config.silver_real, "--collections", config.collections, "--input", root / "input",
             "--catalog", root / "catalog", "--space", config.space, "--policy", config.policy,
             "--topic-gold-profile", gold_profile, "--topic-gold-generation", generation, "--mode", "pit", "--active")
    profile = {"silver": config.silver_real, "collections": config.collections, "input": root / "input",
               "catalog": root / "catalog", "space": config.space, "policy": config.policy,
               "silver_verification": verification_root,
               "topic_gold_profile": gold_profile, "serving_root": root / "serving"}
    options = []
    if industry and only in (None, "industry", "serving"):
        from jobs.batch import topic_industry_publication as ipub
        args, industry_captures, capture_path = industry
        try:
            industry_identity = ipub.generation_identity_for(identity, generation, read(capture_path), True)
            iroot = root / "industry"
            idir = ipub.output_profile(iroot, industry_identity)
            iid = digest(industry_identity)
            if only == "serving":
                ready = ipub.read_generation(idir, iid)["identity"] == industry_identity
            else:
                row = run_job(
                    runner, "industry", iid, "jobs.batch.topic_industry_gold", "run", *args, *scoped[:-2],
                    "--policy", config.policy, "--topic-gold-profile", gold_profile, "--output-root", iroot,
                    "--topic-gold-generation", generation, "--mode", "pit", "--active", "--capture", capture_path,
                    spark=config, verify=lambda _: {"generation": ipub.read_manifest(idir, iid)["generation"]},
                )
                if only:
                    return row["exit_code"]
                ready = result(row) is not None
            if ready:
                profile.update(industry_profile=idir, industry_captures=industry_captures)
                options.extend(("--industry-profile", idir, "--industry-captures", industry_captures, "--industry-generation", iid))
        except EXPECTED:
            row = runner.blocked("industry", generation, "industry_not_ready", retryable=True)
            if only == "industry":
                return row["exit_code"]
    elif only == "industry":
        return runner.blocked("industry", generation, "industry_not_ready")["exit_code"]

    snapshots = root / "search-snapshots" / generation
    handoff_path = root / "search-handoff.json"
    if config.search:
        from jobs.batch.topic_search_inputs import Scope

        exchange_scope = Scope(Inputs(config.silver_real, config.collections, src, catalog), gold_profile, generation, "pit", True)
    if search_capture and only in (None, "search_export"):
        row = run_job(
            runner, "search_export", generation, "jobs.batch.topic_search_snapshot", "export", *scope,
            "--capture", search_capture, "--snapshot", snapshots / uuid4().hex, spark=config,
            verify=lambda value: current_exchange(snapshots, exchange_scope, value),
        )
        if exported := result(row):
            publish(handoff_path, {"generation": generation, "gold_profile": gold_profile, **exported})
        if only:
            return row["exit_code"]
    elif only == "search_export":
        return runner.blocked("search_export", generation, "search_disabled")["exit_code"]
    if config.search:
        try:
            indexed = read(root / "search-receipts" / (generation + ".json"))
            snapshot = Path(indexed["snapshot"])
            if (snapshot.parent == snapshots and snapshot.resolve() == snapshot and indexed["generation"] == generation
                    and read(handoff_path) == {"generation": generation, "gold_profile": str(gold_profile),
                                               "snapshot": str(snapshot)}):
                verified_snapshot(snapshot, exchange_scope, exchange_scope.parent())
                profile.update(search_root=root / "search", search_snapshots=[snapshot])
                options.extend(("--search-root", root / "search", "--search-snapshot", snapshot,
                                "--search-publication", indexed["publication"]))
        except EXPECTED:
            pass

    directory = root / "serving/v1/real/active" / identity["settings_id"]

    def verify_serving(value):
        current = serving_refs(directory, generation)
        if value and current and all(value.get(field) == current[field] for field in ("generation", "publication")):
            return current
        return None

    row = run_job(runner, "serving", [generation, list(map(str, options))], "jobs.batch.topic_serving", *scope,
                  "--serving-root", root / "serving", *options, spark=config,
                  verify=verify_serving)
    if result(row):
        publish(config.data_root / "topic-profile.json", profile)
    return row["exit_code"]


def publish(path, value):
    normalized = {key: [str(p) for p in val] if isinstance(val, list) else str(val) for key, val in value.items()}
    if path.is_file() and read(path) == normalized:
        return
    atomic_json(path, normalized)
    fsync_directory(path.parent)


def index(config: Config, runner: Runner) -> int:
    from analysis.topic_search_artifacts import manifest_for
    from analysis.topic_serving_inputs import verify_index_vectors
    from jobs.batch.topic_search import open_search
    from jobs.batch.topic_search_inputs import Scope

    root = analysis_root(config)
    path = root / "search-handoff.json"
    if not config.search or not path.is_file():
        return runner.blocked("search_index", digest([config.search]), "search_export_not_ready", retryable=True)["exit_code"]
    handoff = None
    try:
        handoff = read(path)
        generation = handoff["generation"]
        gold_profile = Path(handoff["gold_profile"])
        snapshot = Path(handoff["snapshot"])
        if (not HASH.fullmatch(generation) or snapshot.parent != root / "search-snapshots" / generation
                or snapshot.resolve() != snapshot or root not in gold_profile.parents or gold_profile.resolve() != gold_profile
                or gold.pointer(gold_profile)[0] != generation):
            raise ValueError("Search handoff does not bind the exact active Gold generation")
    except EXPECTED:
        return runner.blocked("search_index", digest(handoff), "search_export_stale", retryable=True)["exit_code"]
    evidence = [generation, str(snapshot)]
    try:
        src, catalog = model_inputs(config)
        scope = Scope(Inputs(config.silver_real, config.collections, src, catalog), gold_profile, generation, "pit", True)
        verified_snapshot(snapshot, scope, scope.parent())
    except EXPECTED:
        return runner.blocked("search_index", digest(evidence), "search_export_unverified", retryable=True)["exit_code"]

    def verify(value):
        if not isinstance(value, dict) or not isinstance(value.get("publication"), str):
            return None
        parent = scope.parent()
        source, proof = verified_snapshot(snapshot, scope, parent)
        found = open_search(scope, root / "search", publication=value["publication"])
        if not found or found.selection.manifest["snapshot_sha256"] != digest(source):
            return None
        folder, manifest = manifest_for(scope.output_profile(root / "search", parent), value["publication"])
        if manifest != found.selection.manifest:
            return None
        verify_index_vectors(folder, snapshot, source, proof, found.selection.indexes)
        return {"publication": value["publication"]}

    row = run_job(
        runner, "search_index", evidence, "jobs.batch.topic_search", "build", "--silver", config.silver_real,
        "--collections", config.collections, "--input", root / "input", "--catalog", root / "catalog",
        "--space", config.space, "--policy", config.policy, "--topic-gold-profile", gold_profile,
        "--topic-gold-generation", generation, "--mode", "pit", "--active", "--snapshot", snapshot, "--search-root", root / "search",
        verify=verify,
    )
    if info := result(row):
        publish(root / "search-receipts" / (generation + ".json"),
                {**info, "generation": generation, "snapshot": snapshot})
    return row["exit_code"]


def plan(config: Config, lane: str, runner: Runner, only: str | None) -> int:
    if lane == "collect":
        from jobs.operations_collection import collect
        if only not in (None, "collect"):
            raise ValueError("Unknown collection job")
        return collect(config, runner)
    if lane == "index":
        if only not in (None, "search_index"):
            raise ValueError("Unknown index job")
        return index(config, runner)
    if only is not None and only not in PROCESS_JOBS:
        raise ValueError("Unknown processing job")
    return process(config, runner, only)
