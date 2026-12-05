"""Loopback stand-in for the embedding HTTP dependency."""
import asyncio
import json
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread

from ai.contract import ContractError, model_for
from ai.service import EmbeddingService

TOKEN = "synthetic-ai-test-token"
PATH = "/internal/v1/embeddings"


@contextmanager
def peer(*, first_failure: int | None = None, first_delay: float = 0, model_revision: str | None = None,
         first_gate: Event | None = None):
    service = EmbeddingService(model_for("mock"), TOKEN)
    asyncio.run(service.start())
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            if self.path != PATH:
                self.send_error(404)
                return
            try:
                service.authorize(self.headers.get("Authorization", ""))
                body = self.rfile.read(int(self.headers["Content-Length"]))
                calls.append(json.loads(body))
                if len(calls) == 1:
                    if first_failure:
                        raise ContractError(first_failure, "synthetic_upstream_failure")
                    if first_delay:
                        time.sleep(first_delay)
                    if first_gate is not None and not first_gate.wait(5):
                        raise ContractError(503, "synthetic_gate_timeout")
                data = asyncio.run(service.embed(body))
                if model_revision is not None:
                    data["model_revision"] = model_revision
                status = 200
            except ContractError as error:
                data, status = {"error_code": error.code}, error.status
            payload = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            if status == 429:
                self.send_header("Retry-After", "9")
            self.end_headers()
            try:
                self.wfile.write(payload)
            except (BrokenPipeError, ConnectionResetError):
                pass  # A test client can deliberately abandon the response.

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", calls
        finally:
            server.shutdown()
            thread.join()
