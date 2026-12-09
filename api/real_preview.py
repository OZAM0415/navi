"""Dedicated loopback-only launcher for the real Topic preview."""

import os
from pathlib import Path

import uvicorn
from fastapi import FastAPI

from analysis.topic_serving_store import INVALID
from api.app import Settings, create_app
from api.topic_profile import RealTopicRepository

HOST = "127.0.0.1"
PORT = 18696


def create_real_preview_app(root: Path) -> FastAPI:
    if not root.is_absolute() or root.resolve() != root or not root.is_dir():
        raise ValueError("NABI_REAL_PREVIEW_ROOT must be an absolute, isolated directory without symlinks")
    return create_app(Settings(root), topic_repository=RealTopicRepository(root), topic_preview=True)


def main() -> None:
    root = os.getenv("NABI_REAL_PREVIEW_ROOT")
    if not root:
        raise SystemExit("NABI_REAL_PREVIEW_ROOT is required for the real Topic preview")
    try:
        app = create_real_preview_app(Path(root))
    except (*INVALID, RuntimeError):
        raise SystemExit("NABI_REAL_PREVIEW_ROOT must be an absolute, isolated directory without symlinks") from None
    uvicorn.run(app, host=HOST, port=PORT, proxy_headers=False, access_log=False)


if __name__ == "__main__":
    main()
