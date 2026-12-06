"""Verify container user, writable transient caches and the optional offline CUDA runtime."""
import argparse
import getpass
import grp
import json
import os
import pwd
from pathlib import Path
from tempfile import TemporaryFile

from ai.contract import MODEL_ID, MODEL_REVISION


def check_account() -> dict:
    uid, gid = os.getuid(), os.getgid()
    account = pwd.getpwuid(uid)
    group = grp.getgrgid(gid)
    # Exercise the passwd lookup even when the container supplies a login-name variable.
    for key in ("LOGNAME", "USER", "LNAME", "USERNAME"):
        os.environ.pop(key, None)
    login = getpass.getuser()
    if (uid, gid, account.pw_gid, account.pw_name, group.gr_name, login) != (
        10001, 10001, 10001, "nabi-ai", "nabi-ai", "nabi-ai",
    ):
        raise SystemExit("Unexpected container account")
    home = Path(os.environ["HOME"])
    if str(home) != account.pw_dir or not home.is_dir():
        raise SystemExit("HOME does not match the container account")
    for name in ("XDG_CACHE_HOME", "TORCHINDUCTOR_CACHE_DIR", "TRITON_CACHE_DIR"):
        path = Path(os.environ[name]).resolve()
        if not path.is_relative_to("/tmp"):
            raise SystemExit(f"{name} must use the transient filesystem")
        path.mkdir(parents=True, exist_ok=True)
        with TemporaryFile(dir=path) as file:
            file.write(b"cache write check")
    return {"uid": uid, "gid": gid, "user": login, "home": str(home), "cache": "writable"}


def check_gpu() -> dict:
    import torch
    from torch._inductor.runtime.cache_dir_utils import default_cache_dir
    from transformers import AutoModel, AutoTokenizer

    if not Path(default_cache_dir()).name.endswith("_nabi-ai") or not callable(AutoModel.from_pretrained) or not callable(
        AutoTokenizer.from_pretrained
    ):
        raise SystemExit("Model runtime import probe failed")
    if torch.version.cuda != "12.8" or torch.__version__ != "2.11.0+cu128":
        raise SystemExit("Unexpected Torch/CUDA build")
    if not torch.cuda.is_available():
        raise SystemExit("CUDA is unavailable")
    device = torch.cuda.get_device_properties(0)
    if "RTX A5000" not in device.name or (device.major, device.minor) != (8, 6):
        raise SystemExit("Expected RTX A5000 with compute capability 8.6")
    tensor = torch.full((2, 2), 2.0, device="cuda")
    if (tensor @ tensor)[0, 0].item() != 8:
        raise SystemExit("CUDA matrix check failed")

    repo = "models--" + MODEL_ID.replace("/", "--")
    snapshot = Path(os.environ["HF_HOME"]) / "hub" / repo / "snapshots" / MODEL_REVISION
    for name in ("config.json", "pytorch_model.bin", "tokenizer.json"):
        with (snapshot / name).open("rb") as file:
            if not file.read(1):
                raise SystemExit(f"Cached model file is empty: {name}")
    return {"torch": torch.__version__, "cuda": torch.version.cuda, "gpu": device.name,
            "compute_capability": [device.major, device.minor], "vram_mib": device.total_memory // 2**20,
            "transformers_import": "ok", "model_revision": MODEL_REVISION, "snapshot": "readable"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gpu", action="store_true", help="check pinned model imports, CUDA and existing model files")
    args = parser.parse_args()
    account = check_account()
    from ai.service import create_app
    import fastapi
    import uvicorn

    if not callable(create_app):
        raise SystemExit("AI service import failed")
    runtime = check_gpu() if args.gpu else {}
    print(json.dumps({**account, "fastapi": fastapi.__version__, "uvicorn": uvicorn.__version__, **runtime}))


if __name__ == "__main__":
    main()
