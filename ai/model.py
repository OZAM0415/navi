"""Dense BGE-M3 inference. Torch and Transformers load only in real modes."""
import argparse
import hashlib
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from ai.contract import DIMENSION, MAX_TOKENS, MODEL_ID, MODEL_REVISION, Model

Encode = Callable[[list[str]], list[list[float] | None]]


class ModelUnavailable(RuntimeError):
    pass


class EncoderInitializationError(RuntimeError):
    def __init__(self, stage: str) -> None:
        super().__init__(stage)
        self.stage = stage


@contextmanager
def initializing(stage: str) -> Iterator[None]:
    try:
        yield
    except Exception as error:
        raise EncoderInitializationError(stage) from error


def mock_encode(texts: list[str]) -> list[list[float] | None]:
    vectors = []
    for text in texts:
        if len(text.split()) + 2 > MAX_TOKENS:
            vectors.append(None)
            continue
        digest = hashlib.shake_256(text.encode("utf-8")).digest(DIMENSION)
        vectors.append([float(value) - 127.5 for value in digest])
    return vectors


def load_encoder(config: Model) -> Encode:
    if config.inference_mode == "mock":
        return mock_encode

    with initializing("torch_import"):
        import torch
    with initializing("transformers_import"):
        from transformers import AutoModel, AutoTokenizer

    with initializing("device"):
        device = torch.device(config.inference_mode)
        if device.type == "cuda":
            if not torch.cuda.is_available():
                raise ModelUnavailable("cuda_unavailable")
            try:
                torch.zeros(1, device=device)
                torch.cuda.synchronize()
            except RuntimeError as error:
                raise ModelUnavailable("cuda_initialization_failed") from error

    options = {"revision": config.model_revision, "local_files_only": True, "trust_remote_code": False}
    with initializing("tokenizer"):
        tokenizer = AutoTokenizer.from_pretrained(config.model_id, use_fast=True, **options)
        tokenizer.padding_side = "right"
    with initializing("weights"):
        model = AutoModel.from_pretrained(
            config.model_id, use_safetensors=False, weights_only=True,
            dtype=torch.float16 if device.type == "cuda" else torch.float32, **options,
        ).to(device).eval()
        if model.config.hidden_size != DIMENSION:
            raise ModelUnavailable("model_dimension_mismatch")

    def encode(texts: list[str]) -> list[list[float] | None]:
        tokens = tokenizer(texts, padding=False, truncation=False, verbose=False)["input_ids"]
        valid = [index for index, ids in enumerate(tokens) if len(ids) <= MAX_TOKENS]
        vectors: list[list[float] | None] = [None] * len(texts)
        if valid:
            batch = tokenizer.pad({"input_ids": [tokens[index] for index in valid]}, return_tensors="pt").to(device)
            with torch.inference_mode():
                encoded = model(**batch).last_hidden_state[:, 0].float().cpu().tolist()
            for index, vector in zip(valid, encoded, strict=True):
                vectors[index] = vector
        return vectors

    # Complete one warm-up before publishing readiness.
    with initializing("warmup"):
        encode(["합성 모델 준비 확인"])
    return encode


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare only the pinned BGE-M3 dense-model files")
    parser.add_argument("--download", action="store_true", required=True)
    parser.parse_args()
    from huggingface_hub import snapshot_download

    snapshot_download(
        MODEL_ID, revision=MODEL_REVISION,
        allow_patterns=[
            "config.json", "pytorch_model.bin", "tokenizer.json", "tokenizer_config.json",
            "special_tokens_map.json", "sentencepiece.bpe.model",
        ],
    )


if __name__ == "__main__":
    main()
