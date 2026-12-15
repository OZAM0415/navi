"""Identity, validation and vector math for the internal embedding API."""
import hashlib
import json
import math
import re
from dataclasses import dataclass
from datetime import UTC, datetime

SCHEMA_VERSION = 1
DIMENSION = 1024
MAX_ITEMS = 32
MAX_BODY = 128 * 1024
MAX_TEXT = 8192
MAX_TOKENS = 512
MODEL_ID = "BAAI/bge-m3"
MODEL_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"
MOCK_MODEL_ID = "nabi/mock-embedding"
MOCK_REVISION = "mock-v1"
PREPROCESSING = "title-v1"
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_./:-]{0,127}")
SILVER_ID = re.compile(r"[0-9a-f]{64}")
REAL_PREVIEW_SOURCE = "policy-news"
REAL_QUERY_SOURCE = "query"
REAL_PROFILE_SOURCE = "bok-2020-product-profile"
REAL_CONTENT = {REAL_PREVIEW_SOURCE: "title", REAL_QUERY_SOURCE: "query", REAL_PROFILE_SOURCE: "description"}


class ContractError(ValueError):
    def __init__(self, status: int, code: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code


@dataclass(frozen=True)
class Model:
    model_id: str
    model_revision: str
    inference_mode: str

    def identity(self) -> dict:
        return {
            "schema_version": SCHEMA_VERSION, "model_id": self.model_id,
            "model_revision": self.model_revision, "preprocessing_version": PREPROCESSING,
        }


def model_for(mode: str) -> Model:
    if mode == "mock":
        return Model(MOCK_MODEL_ID, MOCK_REVISION, mode)
    if mode in {"cpu", "cuda"}:
        return Model(MODEL_ID, MODEL_REVISION, mode)
    raise ValueError("invalid_inference_mode")


@dataclass(frozen=True)
class Item:
    doc_id: str
    revision_id: str
    embedding_key: str
    text: str

    def link(self) -> dict:
        return {"doc_id": self.doc_id, "revision_id": self.revision_id, "embedding_key": self.embedding_key}


def embedding_key(model: Model, dataset: str, doc_id: str, revision_id: str) -> str:
    fields = [dataset, doc_id, revision_id, model.model_id, model.model_revision, PREPROCESSING]
    return hashlib.sha256(json.dumps(fields, separators=(",", ":")).encode()).hexdigest()


def validate_silver_ids(doc_id: str, revision_id: str) -> None:
    if not all(isinstance(value, str) and SILVER_ID.fullmatch(value) for value in (doc_id, revision_id)):
        raise ContractError(422, "invalid_document_id")


def make_item(model: Model, dataset: str, doc_id: str, revision_id: str, text: str) -> Item:
    if not all(isinstance(value, str) and IDENTIFIER.fullmatch(value) for value in (doc_id, revision_id)):
        raise ContractError(422, "invalid_document_id")
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
        raise ContractError(422, "invalid_text")
    try:
        text.encode("utf-8")
    except UnicodeError as error:
        raise ContractError(422, "invalid_text") from error
    return Item(doc_id, revision_id, embedding_key(model, dataset, doc_id, revision_id), text.strip())


def load_json(body: bytes) -> dict:
    def unique_fields(pairs: list[tuple[str, object]]) -> dict:
        result = dict(pairs)
        if len(pairs) != len(result):
            raise ValueError("duplicate_json_field")
        return result

    def reject_constant(_: str) -> None:
        raise ValueError("invalid_json_constant")

    try:
        value = json.loads(body.decode("utf-8"), object_pairs_hook=unique_fields, parse_constant=reject_constant)
    except (ValueError, RecursionError) as error:
        raise ContractError(400, "invalid_json") from error
    if not isinstance(value, dict):
        raise ContractError(422, "expected_object")
    return value


def parse_request(model: Model, body: bytes, *, real_preview: bool | str = False) -> tuple[str, list[Item]]:
    if len(body) > MAX_BODY:
        raise ContractError(413, "request_too_large")
    data = load_json(body)
    if type(data.get("schema_version")) is not int or data["schema_version"] != SCHEMA_VERSION:
        raise ContractError(422, "invalid_schema_version")
    dataset = data.get("dataset")
    source = REAL_PREVIEW_SOURCE if real_preview is True else real_preview
    if dataset != ("real" if source else "mock") or (source and model != model_for("cuda")):
        raise ContractError(403, "dataset_forbidden")
    fields = {*model.identity(), "dataset", "items"}
    if source:
        fields.add("source")
    if set(data) != fields:
        raise ContractError(422, "invalid_request_fields")
    if any(data[field] != value for field, value in model.identity().items()):
        raise ContractError(409, "model_configuration_mismatch")
    if source and (source not in REAL_CONTENT or data["source"] != source):
        raise ContractError(403, "source_forbidden")
    items = data["items"]
    max_items = 1 if source == REAL_QUERY_SOURCE else MAX_ITEMS
    if not isinstance(items, list) or not 1 <= len(items) <= max_items:
        raise ContractError(422, "invalid_batch_size")
    parsed, keys = [], set()
    content = REAL_CONTENT[source] if source else "text"
    for candidate in items:
        if not isinstance(candidate, dict) or set(candidate) != {"doc_id", "revision_id", "embedding_key", content}:
            raise ContractError(422, "invalid_item_fields")
        if source:
            validate_silver_ids(candidate["doc_id"], candidate["revision_id"])
        item = make_item(model, dataset, candidate["doc_id"], candidate["revision_id"], candidate[content])
        if candidate["embedding_key"] != item.embedding_key or item.embedding_key in keys:
            raise ContractError(422, "invalid_or_duplicate_embedding_key")
        parsed.append(item)
        keys.add(item.embedding_key)
    return dataset, parsed


def encode_request(model: Model, dataset: str, items: list[Item], *, real_source: str = REAL_PREVIEW_SOURCE) -> bytes:
    content = REAL_CONTENT[real_source] if dataset == "real" else "text"
    value = {**model.identity(), "dataset": dataset}
    if dataset == "real":
        value["source"] = real_source
    value["items"] = [{**item.link(), content: item.text} for item in items]
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def vector_norm(vector: object) -> float:
    if not isinstance(vector, list) or len(vector) != DIMENSION:
        raise ValueError("invalid_vector_dimension")
    if any(type(number) not in (int, float) for number in vector):
        raise ValueError("invalid_vector_type")
    try:
        norm = math.hypot(*vector)
    except OverflowError as error:
        raise ValueError("invalid_vector_norm") from error
    if not math.isfinite(norm) or norm <= 0:
        raise ValueError("invalid_vector_norm")
    return norm


def utc_now() -> str:
    return datetime.now(UTC).isoformat()
