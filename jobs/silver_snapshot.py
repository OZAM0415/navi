"""Filesystem references shared by Spark jobs and local derived-data readers."""
import json
import os
from pathlib import Path

from analysis.events import digest, utc
from analysis.search_contract import checksum, fsync_directory
from analysis.source_rights import unique_fields

PROCESSING_VERSION = "bronze-to-silver-v1"
BATCH_TABLES = ("documents", "quarantine", "lineage", "embedding_pending")
ARTIFACTS = "artifacts.json"


def _regular(path: Path) -> Path:
    if path.is_symlink() or not path.is_file():
        raise ValueError("Expected a regular Silver artifact")
    return path


def _parquet_part(path: Path) -> None:
    with _regular(path).open("rb") as stream:
        if stream.read(4) != b"PAR1" or stream.seek(0, os.SEEK_END) < 12:
            raise ValueError("Invalid Silver Parquet header")
        size = stream.tell()
        stream.seek(-8, os.SEEK_END)
        length = int.from_bytes(stream.read(4), "little")
        if not 0 < length <= size - 12 or stream.read(4) != b"PAR1":
            raise ValueError("Invalid Silver Parquet footer")


def batch_inventory(batch: Path, *, sync: bool = False) -> dict[str, str]:
    """Hash every Silver table part, completion marker and metrics file."""
    if batch.is_symlink() or {path.name for path in batch.iterdir()} - {*BATCH_TABLES, "metrics.json", ARTIFACTS}:
        raise ValueError("Invalid Silver batch directory")
    artifacts = [_regular(batch / "metrics.json")]
    for name in BATCH_TABLES:
        folder = batch / name
        if folder.is_symlink():
            raise ValueError("Invalid Silver table directory")
        marker = _regular(folder / "_SUCCESS")
        parts = [path for path in folder.iterdir() if path.suffix == ".parquet"]
        if not parts or any(path != marker and path not in parts and not (
            path.name.startswith(".") and path.name.endswith(".crc") and not path.is_symlink() and path.is_file()
        ) for path in folder.iterdir()):
            raise ValueError("Incomplete Silver table")
        for path in parts:
            _parquet_part(path)
        artifacts.extend((marker, *parts))
    files = {}
    for path in artifacts:
        if sync:
            with path.open("rb") as stream:
                os.fsync(stream.fileno())
        files[path.relative_to(batch).as_posix()] = checksum(path)
    if sync:
        for table in BATCH_TABLES:
            fsync_directory(batch / table)
    return files


def batch_proof(binding: dict, batch_id: int, files: dict[str, str]) -> dict:
    return {"schema_version": 1, "binding_sha256": digest(binding), "batch_id": batch_id, "files": files}


def proof_path(batch: Path, binding: dict, verification_root: Path | None) -> Path:
    inline = batch / ARTIFACTS
    if inline.exists() or inline.is_symlink() or verification_root is None:
        return inline
    scope = verification_root / digest(binding)
    if verification_root.is_symlink() or scope.is_symlink():
        raise ValueError("Invalid Silver verification directory")
    return scope / (batch.name + ".json")


def check_batch_proof(batch: Path, binding: dict, verification_root: Path | None) -> str:
    proof = proof_path(batch, binding, verification_root)
    expected = batch_proof(binding, int(batch.name), batch_inventory(batch))
    if proof.is_symlink():
        raise ValueError("Invalid Silver batch verification file")
    recorded = json.loads(proof.read_bytes(), object_pairs_hook=unique_fields)
    if digest(recorded) != digest(expected):
        raise ValueError("Silver batch checksum or publication mismatch")
    return digest(expected)


def verified_silver_content(target: Path, batches: list[Path], verification_root: Path | None) -> str:
    binding = json.loads(_regular(target / "_stream.json").read_bytes(), object_pairs_hook=unique_fields)
    return digest([binding, [check_batch_proof(batch, binding, verification_root) for batch in batches]])


def checkpoint_rows(path: Path):
    with _regular(path).open() as stream:
        if stream.readline().rstrip("\n") != "v1":
            raise ValueError("Unsupported Spark checkpoint log version")
        for line in stream:
            record = json.loads(line, object_pairs_hook=unique_fields)
            if not isinstance(record, dict):
                raise ValueError("Expected Spark checkpoint log records")
            yield record


def source_logs(directory: Path, through: int) -> dict[int, Path]:
    sources = {}
    for path in directory.iterdir():
        name = path.name.removesuffix(".compact")
        if (not path.is_symlink() and path.is_file() and name.isascii() and name.isdecimal()
                and int(name) <= through and (path.name.endswith(".compact") or int(name) not in sources)):
            sources[int(name)] = path
    return sources


def batch_directories(target: Path) -> list[Path]:
    return sorted(
        path for path in (target / "batches").glob("*")
        if path.is_dir() and path.name.isascii() and path.name.isdecimal()
    )


def select_silver(target: Path, as_of: str) -> tuple[list[Path], str]:
    batches, fingerprints = [], []
    for batch in batch_directories(target):
        metrics = json.loads((batch / "metrics.json").read_bytes())
        if utc(metrics["processed_at"]) <= as_of:
            batches.append(batch)
            fingerprints.append((batch.name, digest(metrics)))
    if not batches:
        raise ValueError("No Silver batches eligible at analysis as_of")
    binding = json.loads((target / "_stream.json").read_bytes())
    return batches, digest({"root": str(target), "binding": binding, "batches": fingerprints})
