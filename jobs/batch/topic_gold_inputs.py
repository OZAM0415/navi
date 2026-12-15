"""Pin Topic Gold inputs and reconcile coverage against Silver evidence."""
import fcntl
import json
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from analysis.event_catalog import atomic_json
from analysis.events import EmbeddingSpace, digest, utc
from analysis.real_preview import topic_source, validate_topic_space
from analysis.search_contract import HASH, checksum, fsync_directory
from analysis.source_rights import nonempty
from analysis.source_scope import Eligibility, SourceScope, capture_eligibility, captured_eligibility, next_policy_boundary, permits
from analysis.topic_catalog import TopicCatalog
from collectors.nabi_collector.collection_runs import Window
from collectors.nabi_collector.storage import CollectionStorage
from jobs.batch.collection_coverage import COMPLETE, classify
from jobs.batch.scoring import COMPONENTS, SCORING_VERSION, Settings
from jobs.batch.topic_gold_publication import private_directory
from jobs.batch.topic_input import TopicInputs, matches_eligibility, member_eligibility
from jobs.silver_snapshot import batch_directories, select_silver


def instant(value: str) -> datetime:
    return datetime.fromisoformat(utc(value))


def json_file(path: Path) -> dict:
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    return data


def capture_window(root: Path, window: Window, at: datetime) -> dict:
    """Select only attempts whose evidence is available at the observation boundary."""
    scope = asdict(window)
    attempts = []
    folder = root / "collection-runs" / "v1" / window.dataset / window.source
    for path in sorted(folder.glob("*/*/started.json")):
        collection, attempt = path.parent.parent.name, path.parent.name
        ref = f"{collection}/{attempt}"
        evidence = {"ref": ref, "status": "unknown", "started_at": None, "files": {}}
        count = fingerprint = None
        try:
            start = json_file(path)
            if start.get("window") != scope:
                continue
            started = instant(start["started_at"])
            if started > at:
                continue
            evidence.update(started_at=started.isoformat(), start_sha256=digest(start))
            if start["schema_version"] != 1 or (start["collection_id"], start["attempt_id"]) != (collection, attempt):
                raise ValueError("Unexpected collection attempt identity")
            end = json_file(path.with_name("finished.json"))
            finished = instant(end["finished_at"])
            if started <= finished <= at:
                response = json_file(path.with_name("response.json"))
                status, count = classify(root, start, response, end)
                evidence.update(status=status, finished_at=finished.isoformat(),
                                response_sha256=digest(response), end_sha256=digest(end))
                if status in COMPLETE:
                    fingerprint = digest([status, *(response.get(key) for key in (
                        "declared_count", "returned_count", "eligible_count", "unique_count",
                    )), response.get("response_sha256") or response.get("bronze_sha256")])
                    if status == "complete":
                        storage = CollectionStorage(root, window.source, collection)
                        path = storage.bronze_path(datetime.fromisoformat(response["ingest_date"]).date())
                        evidence["files"] = {str(path.relative_to(root)): response["bronze_sha256"]}
        except (OSError, ValueError, KeyError, TypeError):
            evidence["status"] = "unknown"
        attempts.append((evidence, count, fingerprint))
    complete = [item for item in attempts if item[0]["status"] in COMPLETE]
    selected = None
    if complete and len({item[2] for item in complete}) == 1:
        if instant(window.window_end) <= at:
            selected = max(complete, key=lambda item: (item[0]["started_at"], item[0]["ref"]))
        status = selected[0]["status"] if selected else "unknown"
    elif complete:
        status = "unknown"
    elif attempts:
        status = max(attempts, key=lambda item: (item[0]["started_at"] or "", item[0]["ref"]))[0]["status"]
    else:
        status = "not_collected"
    result = {"schema_version": 1, **scope, "status": status, "observed_count": selected[1] if selected else None,
              "attempts": [item[0] for item in attempts], "files": selected[0]["files"] if selected else {}}
    return {**result, "coverage_generation": digest(result)}



def capture_collection_scope(root: Path, profile: dict, settings: Settings, at: datetime) -> list[dict]:
    collections = []
    for source, configuration in profile["collections"].items():
        folder = root / "collection-runs" / "v1" / "mock" / source
        for path in sorted(folder.glob("*/*/started.json")):
            try:
                start = json_file(path)
                window = start["window"]
                if (window["dataset"] != "mock" or window["source"] != source
                        or window["time_basis"] != settings.time_basis
                        or window["collection_scope"] != configuration["scope"] or window["mode"] != configuration["mode"]
                        or instant(start["started_at"]) > at):
                    continue
                collection, attempt = path.parent.parent.name, path.parent.name
                if (start["schema_version"] == 1 and (start["collection_id"], start["attempt_id"]) == (collection, attempt)):
                    collections.append({"source": source, "collection_id": collection, "attempt_id": attempt,
                                        "start_sha256": digest(start)})
            except (OSError, ValueError, KeyError, TypeError):
                continue
    return collections

class PitEvidenceUnavailable(ValueError):
    """The requested historical analysis has no timely input capture."""


def cutoff_for_capture(capture: dict, mode: str, active: bool) -> datetime:
    known, horizon = (instant(capture[key]) for key in ("input_as_of", "analysis_as_of"))
    if active and (mode != "pit" or capture.get("active") is not True or known != horizon):
        raise ValueError("Only a live input capture can write the active Topic Gold profile")
    if mode == "pit" and known > horizon:
        raise PitEvidenceUnavailable("PIT evidence unavailable at the requested analysis time")
    if mode == "backfill" and known < horizon:
        raise ValueError("Backfill horizon exceeds the pinned input availability time")
    if mode not in {"pit", "backfill"}:
        raise ValueError("Unknown Topic Gold analysis mode")
    return horizon


def scoring_settings(profile: dict, dataset: str = "mock") -> Settings:
    settings = Settings(**{"time_basis": "published_at", **profile["scoring"]})
    if settings.weights != dict(zip(COMPONENTS, (0.4, 0.25, 0.15, 0.1, 0.1), strict=True)):
        raise ValueError("Topic Gold v1 requires the existing trend-v1 weights")
    if set(settings.sources) != {topic_source(dataset)} or set(profile["collections"]) != set(settings.sources):
        raise ValueError("Topic Gold sources must match the selected dataset")
    if dataset == "real" and settings.time_basis != "collected_at":
        raise ValueError("Policy news preview supports only observed collection time")
    used = set()
    for institution, references in profile.get("publishers", {}).items():
        if not nonempty(institution) or not references or set(references) - set(settings.sources):
            raise ValueError("Invalid publisher cohort")
        for source, names in references.items():
            if not isinstance(names, list) or not names:
                raise ValueError("Publisher identity needs explicit source values")
            for name in names:
                if not nonempty(name) or (source, name) in used:
                    raise ValueError("Conflicting publisher identity")
                used.add((source, name))
    return settings


def window_bounds(horizon: datetime, settings: Settings) -> tuple[int, int]:
    size = settings.window_seconds
    cutoff = (int(horizon.timestamp()) - settings.allowed_lateness_seconds) // size * size
    floor = cutoff - (settings.report_windows + max(settings.baseline_windows, settings.persistence_windows - 1)) * size
    return floor, cutoff


@dataclass(frozen=True)
class Inputs:
    silver: Path
    collections: Path
    source: TopicInputs
    catalog: TopicCatalog

    @contextmanager
    def stable_heads(self, *, read_only: bool = False):
        """Coordinate with the existing sequential writers at capture and commit boundaries."""
        with ExitStack() as locks:
            for path in (self.silver / ".writer.lock", self.catalog.root / ".batch.lock",
                         self.source.root / ".writer.lock"):
                handle = locks.enter_context(path.open("rb"))
                fcntl.flock(handle.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
            locks.enter_context(self.source.policy_lock(read_only=read_only))
            yield

    def current_input(self, now: datetime, *, verify_policy_generation: bool = True) -> tuple[dict, list[dict], list[Path]]:
        validate_silver_dataset(self.silver, self.source.space.dataset)
        generation = self.source._pointer().get("current")
        manifest, members = self.source._read(generation)
        identity = manifest["identity"]
        if instant(identity["silver_as_of"]) > now:
            raise ValueError("Current Topic Input uses a future Silver cutoff")
        batches, reference = select_silver(self.silver, identity["silver_as_of"])
        if reference != identity["silver_snapshot"] or batches != batch_directories(self.silver):
            raise ValueError("Current Topic Input does not cover the fixed Silver head")
        if verify_policy_generation or self.source.rights is None:
            self.source._check_rights(identity["rights_generation"], members)
        return manifest, members, batches


def validate_silver_dataset(root: Path, dataset: str) -> None:
    if dataset == "real" and json_file(root / "_stream.json").get("dataset") != dataset:
        raise ValueError("Real Topic preview requires a real Silver stream binding")


def collection_paths(root: Path, dataset: str | None) -> tuple[Path, ...]:
    if dataset == "real":
        return tuple(root / name for name in ("bronze", "state", "staging", "collection-runs"))
    return (root,)


def silver_files(root: Path, batches: list[Path]) -> dict[str, str]:
    files = [root / "_stream.json"]
    for batch in batches:
        files.append(batch / "metrics.json")
        for name in ("documents", "lineage", "quarantine"):
            folder = batch / name
            files.append(folder / "_SUCCESS")
            parts = sorted(folder.glob("*.parquet"))
            if not parts:
                raise ValueError("Missing Silver Parquet table")
            files.extend(parts)
    return {str(path.relative_to(root)): checksum(path) for path in files}


def capture_profile(profile: dict, settings: Settings) -> dict:
    return {
        "scoring": asdict(settings), "collections": profile["collections"],
        "publishers": {key: {source: sorted(labels) for source, labels in mappings.items()}
                       for key, mappings in profile.get("publishers", {}).items()},
    }


def capture_inputs(inputs: Inputs, profile: dict, root: Path, analysis_as_of: str | None = None) -> Path:
    dataset = inputs.source.space.dataset
    if inputs.catalog.space != inputs.source.space:
        raise ValueError("Topic Gold requires matching Topic Input and Catalog spaces")
    settings = scoring_settings(profile, dataset)
    profile = capture_profile(profile, settings)
    start = datetime.now(UTC)
    horizon = instant(analysis_as_of) if analysis_as_of is not None else start
    if horizon > start:
        raise ValueError("Cannot capture a future Topic Gold analysis horizon")
    floor, cutoff = window_bounds(horizon, settings)
    with inputs.stable_heads():
        manifest, _, batches = inputs.current_input(start)
        catalog_generation = inputs.catalog.pointers().get("current")
        catalog = inputs.catalog.read(catalog_generation)
        rights = inputs.source.eligibility()
        if (catalog["input_generation"] != manifest["generation"]
                or catalog["rights_generation"] != rights.generation
                or catalog["silver_as_of"] != manifest["identity"]["silver_as_of"]):
            raise ValueError("Topic Catalog and Topic Input do not reference the same generation")
        if dataset == "real" and not inputs.catalog.origins_current(catalog, rights, datetime.now(UTC)):
            raise PermissionError("Topic Catalog no longer meets current origin rights")
    files = silver_files(inputs.silver, batches)
    collected = []
    scope_collections = []
    if dataset == "mock":
        scope_collections = capture_collection_scope(inputs.collections, profile, settings, start)
        for source, collection in sorted(profile["collections"].items()):
            for epoch in range(floor, cutoff, settings.window_seconds):
                start_at = datetime.fromtimestamp(epoch, UTC).isoformat()
                end_at = datetime.fromtimestamp(epoch + settings.window_seconds, UTC).isoformat()
                window = Window(dataset, source, collection["scope"], settings.time_basis, start_at, end_at,
                                collection["mode"])
                collected.append(capture_window(inputs.collections, window, start))
    with inputs.stable_heads():
        verified, _, latest_batches = inputs.current_input(datetime.now(UTC))
        if (verified != manifest or latest_batches != batches or inputs.catalog.pointers().get("current") != catalog_generation
                or inputs.source.eligibility().generation != rights.generation):
            raise ValueError("Topic Gold inputs changed during capture")
        known = datetime.now(UTC)
        if dataset == "real" and not inputs.catalog.origins_current(catalog, rights, known):
            raise PermissionError("Topic Catalog no longer meets current origin rights")
    # If capture straddled a window boundary, the newly closed window stays unknown until the next capture.
    record = {
        "schema_version": 1, "dataset": dataset, "active": analysis_as_of is None,
        "analysis_as_of": utc((known if analysis_as_of is None else horizon).isoformat()),
        "input_as_of": utc(known.isoformat()), "profile": profile,
        "silver_as_of": manifest["identity"]["silver_as_of"],
        "silver_snapshot": manifest["identity"]["silver_snapshot"], "silver_batches": [p.name for p in batches],
        "silver_files": files, "topic_input_generation": manifest["generation"],
        "topic_catalog_generation": catalog_generation,
        "rights_generation": rights.generation, **capture_eligibility(rights),
        "coverage": collected, "coverage_snapshot": digest(collected), "scope_collections": scope_collections,
        "embedding_space": asdict(inputs.source.space), "topic_policy_key": inputs.catalog.policy.key,
    }
    private_directory(root)
    key = digest(record)
    path = root / f"{key}.json"
    if path.exists():
        if read_capture(path) != json.loads(json.dumps(record)):
            raise ValueError("Capture identity conflict")
    else:
        atomic_json(path, record)
        fsync_directory(root)
    return path


def read_capture(path: Path) -> dict:
    value = json_file(path)
    if (path.is_symlink() or digest(value) != path.stem or value.get("schema_version") != 1
            or value.get("dataset") not in {"mock", "real"} or digest(value["coverage"]) != value["coverage_snapshot"]
            or captured_eligibility(value).generation != value["rights_generation"]):
        raise ValueError("Invalid Topic Gold input capture")
    return value


def pinned_inputs(inputs: Inputs, snapshot: dict) -> tuple[list[Path], list[dict], dict]:
    validate_silver_dataset(inputs.silver, snapshot["dataset"])
    batches = [inputs.silver / "batches" / name for name in snapshot["silver_batches"]
               if isinstance(name, str) and name.isascii() and name.isdecimal()]
    if len(batches) != len(snapshot["silver_batches"]) or silver_files(inputs.silver, batches) != snapshot["silver_files"]:
        raise ValueError("Pinned Silver file checksum mismatch")
    manifest, members = inputs.source._read(snapshot["topic_input_generation"])
    catalog = inputs.catalog.read(snapshot["topic_catalog_generation"])
    identity = manifest["identity"]
    if (snapshot["dataset"] != inputs.source.space.dataset
            or identity["silver_snapshot"] != snapshot["silver_snapshot"] or identity["silver_as_of"] != snapshot["silver_as_of"]
            or catalog["input_generation"] != manifest["generation"] or catalog["silver_as_of"] != identity["silver_as_of"]
            or catalog["rights_generation"] != snapshot["rights_generation"]
            or identity["rights_generation"] != snapshot["rights_generation"]
            or asdict(inputs.source.space) != snapshot["embedding_space"]
            or inputs.catalog.policy.key != snapshot["topic_policy_key"]):
        raise ValueError("Topic Gold input generations do not agree")
    if "source_scope" in snapshot:
        scope = captured_eligibility(snapshot)
        if scope.generation != snapshot["rights_generation"] or any(
            not matches_eligibility(scope, row, instant(snapshot["input_as_of"])) for row in members
        ):
            raise ValueError("Pinned Topic Input differs from the G01 source scope")
    if not all(HASH.fullmatch(row["coverage_generation"]) and
               digest({k: v for k, v in row.items() if k != "coverage_generation"}) == row["coverage_generation"]
               for row in snapshot["coverage"]):
        raise ValueError("Coverage snapshot has invalid content")
    return batches, members, catalog


def permitted(rights: Eligibility, row: dict, field: str, at: datetime, dataset: str = "mock") -> bool:
    return permits(rights, dataset, row["source"], row["doc_id"], row["revision_id"], "analyze", (field,), at=at)


def member_ref(row: dict) -> tuple[str, ...]:
    return tuple(row[key] for key in ("source", "doc_id", "revision_id", "embedding_key", "vector_sha256"))


@contextmanager
def _locked_current_rights(
    inputs: Inputs, identity: dict, *, exact_head: bool = False, serving_read: bool = False,
) -> Iterator[tuple[bool, Eligibility, Callable[[], None]]]:
    snapshot = identity["input_capture"]
    with inputs.stable_heads(read_only=True) if serving_read else inputs.stable_heads():
        now = datetime.now(UTC)
        manifest, current, _ = (inputs.current_input(now, verify_policy_generation=False)
                                 if serving_read else inputs.current_input(now))
        rights = inputs.source.eligibility()
        _, pinned = inputs.source._read(snapshot["topic_input_generation"])
        if serving_read:
            now = datetime.now(UTC)
        historical = captured_eligibility(snapshot)
        if isinstance(historical, SourceScope) or isinstance(rights, SourceScope):
            if historical != rights:
                raise ValueError("Topic Gold source scope differs from the current dataset")
        dataset = snapshot.get("dataset", "mock")
        scope = scoring_settings(snapshot["profile"], dataset).time_basis
        refs = {member_ref(row) for row in current}
        captured = instant(snapshot["input_as_of"])
        for row in pinned:
            if isinstance(rights, SourceScope):
                if member_ref(row) not in refs or not matches_eligibility(rights, row, now):
                    raise ValueError("Topic Gold contribution differs from the scoped current revision")
                continue
            # Catalog counts also include members without permission for the selected time field.
            if member_ref(row) not in refs or (serving_read and member_eligibility(rights, row, now) is None):
                raise PermissionError("Topic Gold catalog contribution no longer meets current rights or revision")
            if permitted(historical, row, scope, captured, dataset) and (
                not permitted(rights, row, scope, now, dataset) or (permitted(historical, row, "publisher", captured, dataset)
                    and not permitted(rights, row, "publisher", now, dataset))
            ):
                raise PermissionError("Topic Gold contribution no longer meets current field rights")
        if dataset == "real":
            catalog = inputs.catalog.read(snapshot["topic_catalog_generation"])
            if not inputs.catalog.origins_current(catalog, rights, now):
                raise PermissionError("Topic Gold contribution no longer meets current origin rights")
        stale = (manifest["generation"] != snapshot["topic_input_generation"]
                 or inputs.catalog.pointers().get("current") != snapshot["topic_catalog_generation"])
        if exact_head and stale:
            raise ValueError("Topic Gold active inputs changed before publication")

        boundary = next_policy_boundary(rights, now) if serving_read else None

        def check_time() -> None:
            if boundary is not None and datetime.now(UTC) >= boundary:
                raise PermissionError("A rights boundary was crossed during Serving validation")

        yield stale, rights, check_time


@contextmanager
def current_rights(
    inputs: Inputs, identity: dict, *, exact_head: bool = False, serving_read: bool = False,
) -> Iterator[bool]:
    with _locked_current_rights(inputs, identity, exact_head=exact_head, serving_read=serving_read) as checked:
        stale, _, check_time = checked
        yield stale
        if serving_read:
            check_time()


@contextmanager
def serving_rights(inputs: Inputs, identity: dict, *, exact_head: bool) -> Iterator[
    tuple[Eligibility, Callable[[], None]]
]:
    """Keep the Serving snapshot locked while the caller checks its time boundary."""
    with _locked_current_rights(inputs, identity, exact_head=exact_head, serving_read=True) as checked:
        _, rights, check_time = checked
        yield rights, check_time


def generation_identity(snapshot: dict, mode: str, active: bool) -> dict:
    horizon = cutoff_for_capture(snapshot, mode, active)
    dataset = snapshot["dataset"]
    if dataset == "real":
        space = EmbeddingSpace(**snapshot["embedding_space"])
        if space.dataset != dataset or snapshot["coverage"] or snapshot["scope_collections"]:
            raise ValueError("Real preview must use pinned observational Silver without complete coverage")
        validate_topic_space(space)
        scoring_settings(snapshot["profile"], dataset)
    return {
        "dataset": dataset, "contract_version": 1, "analysis_version": "topic-gold-v1", "analysis_mode": mode,
        "settings_id": digest(snapshot["profile"]), "analysis_as_of": horizon.isoformat(),
        "input_as_of": snapshot["input_as_of"], "input_capture_sha256": digest(snapshot),
        "scoring_version": SCORING_VERSION, "input_capture": snapshot,
    }
