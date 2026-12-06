"""Publish a complete set of Gold Parquet datasets behind one atomic manifest."""
import fcntl
import json
import os
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Callable

from analysis.event_catalog import atomic_json
from analysis.events import digest

TABLES = ("events", "event_windows", "event_window_sources")
IDENTIFIER = re.compile(r"[a-f0-9]{64}")


def read_generation(root: Path, generation: str, *, tables: tuple[str, ...] = TABLES) -> dict:
    if not isinstance(generation, str) or not IDENTIFIER.fullmatch(generation):
        raise ValueError("Invalid Gold generation ID")
    directory = root / "generations" / generation
    manifest = json.loads((directory / "generation.json").read_bytes())
    if (manifest["generation"] != generation or digest(manifest["identity"]) != generation
            or manifest["schema_version"] != 1 or manifest["tables"] != list(tables)
            or any(not (directory / name / "_SUCCESS").is_file() for name in tables)):
        raise ValueError("Incomplete or invalid Gold generation")
    return manifest


def read_current(root: Path, *, tables: tuple[str, ...] = TABLES) -> dict | None:
    pointer = root / "current.json"
    if not pointer.is_file():
        return None
    info = json.loads(pointer.read_bytes())
    for generation in (info["current"], info.get("previous")):
        try:
            return read_generation(root, generation, tables=tables)
        except (ValueError, FileNotFoundError, KeyError, TypeError):
            continue
    raise RuntimeError("No readable committed Gold generation")


def publish(root: Path, identity: dict, write: Callable[[Path, str], None], *, tables: tuple[str, ...] = TABLES) -> dict:
    generation = digest(identity)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    generations = root / "generations"
    generations.mkdir(mode=0o700, exist_ok=True)
    with (root / ".writer.lock").open("a") as owner:
        fcntl.flock(owner.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        current = read_current(root, tables=tables)
        final = generations / generation
        reused = final.is_dir()
        if reused:
            manifest = read_generation(root, generation, tables=tables)
        else:
            pending = root / ".staging"
            pending.mkdir(mode=0o700, exist_ok=True)
            stage = Path(tempfile.mkdtemp(prefix=f"{generation[:12]}-", dir=pending))
            write(stage, generation)
            if any(not (stage / name / "_SUCCESS").is_file() for name in tables):
                raise RuntimeError("Every Gold table must complete before publication")
            manifest = {
                "schema_version": 1, "generation": generation, "identity": identity, "tables": list(tables),
                "published_at": datetime.now(UTC).isoformat(timespec="microseconds"),
            }
            atomic_json(stage / "generation.json", manifest)
            os.rename(stage, final)

        should_update = current is None or (
            (identity["analysis_as_of"], manifest["published_at"])
            > (current["identity"]["analysis_as_of"], current["published_at"])
        )
        if should_update:
            previous = current["generation"] if current is not None else None
            atomic_json(root / "current.json", {"current": generation, "previous": previous})
        return {"generation": generation, "reused": reused, "promoted": should_update, "gold_path": str(root)}
