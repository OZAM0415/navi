"""Run real Uvicorn on a private ephemeral port for local contract checks."""

import json
import socket
import time
from contextlib import contextmanager
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import uvicorn

from api.topic_routes import is_topic_path


@contextmanager
def running(app):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="warning"))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            until = time.monotonic() + 10
            while not server.started and thread.is_alive() and time.monotonic() < until:
                time.sleep(0.01)
            if not server.started:
                raise RuntimeError("Test server did not start")
            yield f"http://127.0.0.1:{sock.getsockname()[1]}"
        finally:
            server.should_exit = True
            thread.join(10)
            if thread.is_alive():
                raise RuntimeError("Test server did not stop")


def request(base, path, *, json_body=None, payload=None, method=None, headers=None):
    headers = dict(headers or {})
    if json_body is not None:
        payload = json.dumps(json_body).encode()
        headers["Content-Type"] = "application/json"
    try:
        response = urlopen(Request(base + path, data=payload, method=method, headers=headers), timeout=5)
    except HTTPError as response:
        with response:
            content = response.read()
            result = json.loads(content) if response.headers.get_content_type() == "application/json" else content
            return response.code, result, response.headers
    with response:
        content = response.read()
        result = json.loads(content) if response.headers.get_content_type() == "application/json" else content
        return response.status, result, response.headers


def await_ready_generation(base, generation, status="ready"):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        code, body, _ = request(base, "/ready")
        if code == 200 and body["data_state"] == status and body["active"]["serving_generation"] == generation:
            return body
        time.sleep(0.04)
    raise AssertionError("The requested Serving generation did not become ready")


def event_openapi(combined: dict) -> dict:
    """Validate and return the unchanged Event projection of the Backend schema."""
    baseline = Path(__file__).resolve().parents[2] / "contracts/api/openapi.v1.json"
    expected = json.loads(baseline.read_bytes())
    projected = {
        **combined,
        "paths": {key: value for key, value in combined["paths"].items()
                  if key != "/api/v1/operations/status" and not is_topic_path(key)},
        "components": {
            **combined["components"],
            "schemas": {key: combined["components"]["schemas"][key] for key in expected["components"]["schemas"]},
        },
    }
    assert projected == expected
    return projected
