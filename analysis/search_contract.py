"""Generation references shared by the Spark exporter and FAISS reader."""

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path

HASH = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class References:
    silver_snapshot: str
    gold_generation: str
    catalog_generation: str

    def __post_init__(self) -> None:
        if not all(isinstance(value, str) and HASH.fullmatch(value) for value in vars(self).values()):
            raise ValueError("Expected committed Silver, Gold and catalog references")


def checksum(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
