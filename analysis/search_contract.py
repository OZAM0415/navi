"""Generation references shared by the Spark exporter and FAISS reader."""

import hashlib
import json
import os
import re
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

HASH = re.compile(r"[0-9a-f]{64}")
READER_FILE_MODE = 0o640
READER_DIRECTORY_MODE = 0o750


@dataclass(frozen=True)
class References:
    silver_snapshot: str
    gold_generation: str
    catalog_generation: str

    def __post_init__(self) -> None:
        if not all(isinstance(value, str) and HASH.fullmatch(value) for value in vars(self).values()):
            raise ValueError("Expected committed Silver, Gold and catalog references")


def read_topic_pointer(path: Path) -> dict:
    """Read the Topic Input and Catalog writer's shared current/previous envelope."""
    from analysis.source_rights import unique_fields

    try:
        value = json.loads(path.read_bytes(), object_pairs_hook=unique_fields)
    except FileNotFoundError:
        return {}  # A writer can bootstrap without a pointer.
    if not isinstance(value, dict) or not {"current", "previous", "previous_safe"} <= value.keys():
        raise ValueError("Invalid Topic generation pointer fields")
    current, previous = value["current"], value["previous"]
    if (not isinstance(current, str) or not HASH.fullmatch(current)
            or (previous is not None and (not isinstance(previous, str) or not HASH.fullmatch(previous)))
            or type(value["previous_safe"]) is not bool):
        raise ValueError("Invalid Topic generation pointer reference")
    return value


def checksum(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def reader_directory(path: Path) -> None:
    try:
        path.mkdir(mode=READER_DIRECTORY_MODE, parents=True)
    except FileExistsError:
        if path.is_symlink() or not path.is_dir():
            raise ValueError("Expected a local publication directory") from None
    else:
        # A restrictive umask must not prevent readers from opening a new publication.
        path.chmod(READER_DIRECTORY_MODE)


def private_publication_stage(root: Path) -> Path:
    staging = root / ".staging"
    staging.mkdir(mode=0o700, exist_ok=True)
    if staging.is_symlink() or staging.stat().st_mode & 0o077:
        raise PermissionError("Publication staging must be private to the writer")
    return Path(tempfile.mkdtemp(dir=staging))


def allow_generation_reads(stage: Path, files: Iterable[str]) -> None:
    for name in files:
        (stage / name).chmod(READER_FILE_MODE)
    stage.chmod(READER_DIRECTORY_MODE)


def fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
