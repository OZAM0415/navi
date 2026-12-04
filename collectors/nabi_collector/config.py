from collections.abc import Mapping
from pathlib import Path


DEFAULT_DATA_DIR = Path(__file__).resolve().parents[1] / ".data"


def data_directory(cli_value: str | None, environ: Mapping[str, str]) -> Path:
    value = cli_value if cli_value is not None else environ.get("NABI_DATA_DIR")
    if value is None:
        return DEFAULT_DATA_DIR
    if not value.strip():
        raise ValueError("data directory must not be empty")
    return Path(value).expanduser().resolve()
