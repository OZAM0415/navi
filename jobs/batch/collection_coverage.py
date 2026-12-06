"""Publish synthetic window coverage from Collector attempt and Bronze evidence."""

import argparse
import json
from dataclasses import asdict
from datetime import UTC, date, datetime
from pathlib import Path

from analysis.event_catalog import atomic_json
from analysis.events import digest
from collectors.nabi_collector.collection_runs import Window, file_sha256, read_marker
from collectors.nabi_collector.storage import CollectionStorage

COMPLETE = frozenset({"source_empty", "filtered_empty", "complete"})


def classify(
    data_root: Path, start: dict, response: dict | None, end: dict | None,
) -> tuple[str, int | None]:
    if end and end["outcome"] == "failed":
        return "failed", None
    if end and end["outcome"] == "partial":
        return "partial", None
    if not response or not end:
        return "unknown", None

    declared, returned, eligible, unique = (response[key] for key in (
        "declared_count", "returned_count", "eligible_count", "unique_count",
    ))
    if (type(declared) is int and type(returned) is int and declared != returned):
        return "partial", None
    if response.get("range_matches") is False:
        return "partial", None
    if (response.get("range_matches") is not True or not response["completeness_ref"] or any(type(value) is not int for value in
            (declared, returned, eligible, unique)) or not 0 <= unique <= eligible <= returned == declared):
        return "unknown", None

    outcome = end["outcome"]
    if eligible == 0 and outcome == "empty" and end["published_count"] == 0:
        return ("source_empty" if returned == 0 else "filtered_empty"), 0
    if outcome not in ("published", "recovered") or unique == 0 or not response["bronze_sha256"]:
        return "unknown", None

    storage = CollectionStorage(data_root, start["window"]["source"], start["collection_id"])
    try:
        completion = storage.read_completion()
        if completion is None:
            return "unknown", None
        ingest_date = date.fromisoformat(response["ingest_date"])
        valid = (ingest_date == completion.ingest_date and completion.record_count == eligible
                 and end["published_count"] == eligible
                 and file_sha256(storage.bronze_path(ingest_date)) == response["bronze_sha256"])
    except (OSError, ValueError, TypeError, KeyError):
        return "partial", None
    return ("complete", unique) if valid else ("partial", None)


def measure(data_root: Path, window: Window, *, at: datetime | None = None) -> dict:
    scope = asdict(window)
    attempts = []
    root = data_root / "collection-runs" / "v1" / window.dataset / window.source
    for path in sorted(root.glob("*/*/started.json")):
        ref = f"{path.parent.parent.name}/{path.parent.name}"
        try:
            start = read_marker(path)
        except (OSError, ValueError):
            attempts.append(("", ref, "unknown", None, None))
            continue
        if not start or start.get("window") != scope:
            continue
        try:
            if (start["schema_version"] != 1 or start["attempt_id"] != path.parent.name
                    or start["collection_id"] != path.parent.parent.name):
                raise ValueError("Invalid attempt identity")
            response = read_marker(path.with_name("response.json"))
            end = read_marker(path.with_name("finished.json"))
            status, count = classify(data_root, start, response, end)
        except (OSError, ValueError, TypeError, KeyError):
            status, count, response = "unknown", None, None
        fingerprint = digest({key: response.get(key) for key in (
            "declared_count", "returned_count", "eligible_count", "unique_count", "response_sha256",
        )}) if response and status in COMPLETE else None
        started_at = start.get("started_at")
        attempts.append((started_at if isinstance(started_at, str) else "", ref, status, count, fingerprint))

    complete = [entry for entry in attempts if entry[2] in COMPLETE]
    if complete and len({entry[2:] for entry in complete}) == 1:
        _, _, status, count, _ = max(complete)
    elif complete:
        status, count = "unknown", None
    elif attempts:
        _, _, status, count, _ = max(attempts)
    else:
        status, count = "not_collected", None
    measured_at = at if at is not None else datetime.now(UTC)
    if status in COMPLETE and measured_at < datetime.fromisoformat(window.window_end):
        status, count = "unknown", None
    return {"schema_version": 1, **scope, "status": status, "complete": status in COMPLETE,
            "observed_count": count, "attempt_refs": sorted(entry[1] for entry in attempts)}


def publish(output: Path, result: dict) -> Path:
    if result.get("dataset") != "mock":
        raise ValueError("Coverage publication is enabled only for synthetic input")
    identity = digest(result)
    path = output / "v1" / "mock" / f"{identity}.json"
    if not path.exists():
        atomic_json(path, {**result, "coverage_generation": identity})
    elif json.loads(path.read_bytes()) != {**result, "coverage_generation": identity}:
        raise ValueError("Coverage generation does not match content")
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("data-root", "window", "output"):
        parser.add_argument(f"--{arg}", type=Path, required=True)
    args = parser.parse_args()
    data_root, output = args.data_root.resolve(), args.output.resolve()
    if output.is_relative_to(data_root) or data_root.is_relative_to(output):
        parser.error("Use a separate Coverage output root")
    result = measure(data_root, Window(**json.loads(args.window.read_bytes())))
    print(publish(output, result))


if __name__ == "__main__":
    main()
