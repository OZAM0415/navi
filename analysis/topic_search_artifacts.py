"""Spark-free and FAISS-free verification of Topic search publication files."""
import json
import re
from pathlib import Path

from analysis.events import digest, utc
from analysis.search_contract import HASH, checksum
from analysis.source_rights import unique_fields

PUBLICATION = re.compile(r"([0-9a-f]{64})-([a-z0-9_]{8})")
PAYLOADS = {"topics.faiss", "documents.faiss", "topics.jsonl", "documents.jsonl",
            "topic_documents.jsonl", "capture.json"}


def local(path: Path, *, directory: bool = False) -> Path:
    if path.is_symlink() or not (path.is_dir() if directory else path.is_file()):
        raise ValueError("Expected a local regular Topic search artifact")
    return path


def json_read(path: Path) -> dict:
    value = json.loads(local(path).read_bytes(), object_pairs_hook=unique_fields)
    if not isinstance(value, dict):
        raise ValueError("Expected a Topic search JSON object")
    return value


def directory(root: Path) -> Path:
    path = local(local(root, directory=True) / "publications", directory=True)
    if any(folder.stat().st_mode & 0o077 for folder in (root, path)):
        raise PermissionError("Topic search directories must be private")
    return path


def manifest_for(root: Path, name: str) -> tuple[Path, dict]:
    match = PUBLICATION.fullmatch(name) if isinstance(name, str) else None
    if not match:
        raise ValueError("Invalid Topic search publication ID")
    folder = local(directory(root) / name, directory=True)
    return folder, read_manifest(folder, name)


def read_manifest(folder: Path, name: str) -> dict:
    manifest = json_read(folder / "manifest.json")
    files = manifest["files"]
    if (not isinstance(files, dict) or set(files) != PAYLOADS
            or any(not isinstance(value, str) or not HASH.fullmatch(value) for value in files.values())
            or type(manifest.get("schema_version")) is not int or manifest["schema_version"] != 1
            or name != manifest["publication"] or
            manifest["generation"] != name.split("-")[0] or digest(manifest["identity"]) != manifest["generation"]
            or not HASH.fullmatch(manifest["snapshot_sha256"])
            or {path.name for path in folder.iterdir()} != PAYLOADS | {"manifest.json"}):
        raise ValueError("Topic search Manifest identity mismatch")
    utc(manifest["published_at"])
    return manifest


def check_payloads(folder: Path, manifest: dict) -> None:
    for name, expected in manifest["files"].items():
        if checksum(local(folder / name)) != expected:
            raise ValueError("Topic search file checksum mismatch")


def pointer(root: Path) -> tuple[str, ...]:
    path = root / "current.json"
    if not path.exists() and not path.is_symlink():
        return ()
    state = json_read(path)
    previous = state.get("previous")
    names = (state["current"],) if previous is None else (state["current"], previous)
    if not all(isinstance(name, str) and PUBLICATION.fullmatch(name) for name in names):
        raise ValueError("Invalid Topic search pointer")
    return names
