"""HTTP API for the lab queue.

Bodies are plain text, not JSON:
  GET  /health                  200  ok
  POST /join   {"name": "..."}  200  ticket number, or 400 if the name is rejected
  POST /next                    200  name, or 404 empty

Listen on PORT (default 8000). The queue file is DATA_DIR/queue.txt
(DATA_DIR defaults to /data). main() binds 0.0.0.0 so the published
port is reachable. serve() uses the host it is given.
"""

from __future__ import annotations

import json
import os
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from app.queue import join, take


class QueueHTTPServer(ThreadingHTTPServer):
    """Multi-threaded HTTP server carrying the queue file path."""

    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 256

    def __init__(
        self,
        server_address: tuple[str, int],
        request_handler_class: type[BaseHTTPRequestHandler],
        queue_path: Path,
    ) -> None:
        self.queue_path = queue_path
        self.hostname = socket.gethostname()
        super().__init__(server_address, request_handler_class)


class QueueRequestHandler(BaseHTTPRequestHandler):
    """Plain-text HTTP handler backed by app.queue."""

    server: QueueHTTPServer

    def _send_text(self, status: int, body: str) -> None:
        payload = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        msg = format % args
        print(f"[{self.server.hostname}] {self.address_string()} - {msg}", flush=True)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            self._send_text(200, "ok")
            return
        self._send_text(404, "not found")

    def do_POST(self) -> None:  # noqa: N802
        if self.path == "/join":
            self._handle_join()
            return
        if self.path == "/next":
            self._handle_next()
            return
        self._send_text(404, "not found")

    def _handle_join(self) -> None:
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            self._send_text(400, "invalid request")
            return
        try:
            length = int(raw_length)
        except ValueError:
            self._send_text(400, "invalid content length")
            return

        raw_body = self.rfile.read(max(length, 0))
        try:
            data = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_text(400, "invalid json")
            return

        if not isinstance(data, dict) or not isinstance(data.get("name"), str):
            self._send_text(400, "invalid name")
            return

        try:
            ticket = join(self.server.queue_path, data["name"])
        except ValueError:
            self._send_text(400, "invalid name")
            return

        self._send_text(200, str(ticket))

    def _handle_next(self) -> None:
        try:
            person = take(self.server.queue_path)
        except LookupError:
            self._send_text(404, "empty")
            return
        self._send_text(200, person)


def serve(host: str, port: int, data_dir: str) -> None:
    """Listen until the process is stopped. Use join and take from app.queue."""
    queue_path = Path(data_dir) / "queue.txt"
    httpd = QueueHTTPServer((host, port), QueueRequestHandler, queue_path)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


def main() -> None:
    port = int(os.environ.get("PORT", "8000"))
    data_dir = os.environ.get("DATA_DIR", "/data")
    serve("0.0.0.0", port, data_dir)


if __name__ == "__main__":
    main()
