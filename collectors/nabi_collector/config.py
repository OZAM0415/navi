import shlex
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path


PROJECT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DATA_DIR = PROJECT_DIR / ".data"
POLICY_NEWS_ENDPOINT = "NABI_POLICY_NEWS_END_POINT"
POLICY_NEWS_KEY = "NABI_POLICY_NEWS_SERVICE_KEY"


@dataclass(frozen=True)
class PolicyNewsSettings:
    endpoint: str
    service_key: str = field(repr=False)


def policy_news_settings(
    environ: Mapping[str, str], env_file: Path = PROJECT_DIR / ".env"
) -> PolicyNewsSettings:
    keys = {POLICY_NEWS_ENDPOINT, POLICY_NEWS_KEY}
    values = {key: environ[key].strip() for key in keys if key in environ}
    missing = keys - values.keys()
    if missing:
        try:
            lines = env_file.read_text(encoding="utf-8-sig").splitlines()
        except FileNotFoundError:
            lines = []
        for line in lines:
            key, separator, raw_value = line.partition("=")
            key = key.strip().removeprefix("export ").strip()
            if separator and key in missing:
                try:
                    (value,) = shlex.split(raw_value, comments=True)
                except ValueError:
                    raise ValueError(f"invalid value for {key}") from None
                values[key] = value.strip()
    if not all(values.get(key) for key in keys):
        raise ValueError("policy news endpoint and service key are required")
    return PolicyNewsSettings(values[POLICY_NEWS_ENDPOINT], values[POLICY_NEWS_KEY])


def data_directory(cli_value: str | None, environ: Mapping[str, str]) -> Path:
    value = cli_value if cli_value is not None else environ.get("NABI_DATA_DIR")
    if value is None:
        return DEFAULT_DATA_DIR
    if not value.strip():
        raise ValueError("data directory must not be empty")
    return Path(value).expanduser().resolve()
