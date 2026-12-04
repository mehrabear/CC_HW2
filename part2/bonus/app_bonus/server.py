"""HTTP API for the Redis-backed lab queue with Prometheus metrics (/metrics)."""

from __future__ import annotations

import json
import os
import socket
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import redis
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

from app_bonus.redis_queue import RedisQueue

KNOWN_ROUTES = {"/health", "/join", "/next", "/metrics"}

HTTP_REQUESTS_TOTAL = Counter(
    "http_requests_total",
    "Total HTTP requests by method, route, and status code",
    ["method", "route", "status"],
)
HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "route"],
    buckets=(0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5),
)
HTTP_ERRORS_TOTAL = Counter(
    "http_errors_total",
    "Total HTTP error responses separated by route and error type",
    ["route", "error_type"],
)
DB_OPERATION_DURATION_SECONDS = Histogram(
    "db_operation_duration_seconds",
    "Redis database operation latency in seconds from the application perspective",
    ["operation"],
    buckets=(0.0005, 0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0),
)
LAB_QUEUE_LENGTH = Gauge(
    "lab_queue_length",
    "Current real length of the shared lab queue in Redis",
)


class BonusQueueHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 256

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_cls: type[BaseHTTPRequestHandler],
        queue: RedisQueue,
    ) -> None:
        self.queue = queue
        self.hostname = socket.gethostname()
        super().__init__(server_address, handler_cls)


class BonusQueueHandler(BaseHTTPRequestHandler):
    server: BonusQueueHTTPServer

    def _route_label(self) -> str:
        path_only = self.path.split("?", 1)[0]
        return path_only if path_only in KNOWN_ROUTES else "/unknown"

    def _send_bytes(self, status: int, content_type: str, payload: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _send_text(self, status: int, body: str) -> None:
        self._send_bytes(status, "text/plain; charset=utf-8", body.encode("utf-8"))

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        msg = format % args
        print(f"[{self.server.hostname}] {self.address_string()} - {msg}", flush=True)

    def _dispatch(self, method: str) -> None:
        route = self._route_label()
        start = time.perf_counter()
        status = 500
        try:
            if method == "GET" and route == "/health":
                status = 200
                self._send_text(200, "ok")
            elif method == "GET" and route == "/metrics":
                try:
                    t0 = time.perf_counter()
                    qlen = self.server.queue.length()
                    DB_OPERATION_DURATION_SECONDS.labels(operation="llen").observe(
                        time.perf_counter() - t0
                    )
                    LAB_QUEUE_LENGTH.set(qlen)
                except redis.RedisError:
                    HTTP_ERRORS_TOTAL.labels(route="/metrics", error_type="db_error").inc()
                status = 200
                self._send_bytes(200, CONTENT_TYPE_LATEST, generate_latest())
            elif method == "POST" and route == "/join":
                status = self._handle_join()
            elif method == "POST" and route == "/next":
                status = self._handle_next()
            else:
                status = 404
                HTTP_ERRORS_TOTAL.labels(route=route, error_type="not_found").inc()
                self._send_text(404, "not found")
        finally:
            elapsed = time.perf_counter() - start
            HTTP_REQUESTS_TOTAL.labels(method=method, route=route, status=str(status)).inc()
            HTTP_REQUEST_DURATION_SECONDS.labels(method=method, route=route).observe(elapsed)

    def do_GET(self) -> None:  # noqa: N802
        self._dispatch("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch("POST")

    def _handle_join(self) -> int:
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            HTTP_ERRORS_TOTAL.labels(route="/join", error_type="client_4xx").inc()
            self._send_text(400, "invalid request")
            return 400
        try:
            length = int(raw_length)
            raw_body = self.rfile.read(max(length, 0))
            data = json.loads(raw_body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
            HTTP_ERRORS_TOTAL.labels(route="/join", error_type="client_4xx").inc()
            self._send_text(400, "invalid json")
            return 400

        if not isinstance(data, dict) or not isinstance(data.get("name"), str):
            HTTP_ERRORS_TOTAL.labels(route="/join", error_type="client_4xx").inc()
            self._send_text(400, "invalid name")
            return 400

        t0 = time.perf_counter()
        try:
            ticket = self.server.queue.join(data["name"])
        except ValueError:
            HTTP_ERRORS_TOTAL.labels(route="/join", error_type="client_4xx").inc()
            self._send_text(400, "invalid name")
            return 400
        except redis.RedisError:
            DB_OPERATION_DURATION_SECONDS.labels(operation="rpush").observe(
                time.perf_counter() - t0
            )
            HTTP_ERRORS_TOTAL.labels(route="/join", error_type="db_error").inc()
            self._send_text(503, "database unavailable")
            return 503

        DB_OPERATION_DURATION_SECONDS.labels(operation="rpush").observe(
            time.perf_counter() - t0
        )
        LAB_QUEUE_LENGTH.set(ticket)
        self._send_text(200, str(ticket))
        return 200

    def _handle_next(self) -> int:
        t0 = time.perf_counter()
        try:
            person = self.server.queue.take()
        except LookupError:
            DB_OPERATION_DURATION_SECONDS.labels(operation="lpop").observe(
                time.perf_counter() - t0
            )
            HTTP_ERRORS_TOTAL.labels(route="/next", error_type="empty_404").inc()
            self._send_text(404, "empty")
            return 404
        except redis.RedisError:
            DB_OPERATION_DURATION_SECONDS.labels(operation="lpop").observe(
                time.perf_counter() - t0
            )
            HTTP_ERRORS_TOTAL.labels(route="/next", error_type="db_error").inc()
            self._send_text(503, "database unavailable")
            return 503

        DB_OPERATION_DURATION_SECONDS.labels(operation="lpop").observe(
            time.perf_counter() - t0
        )
        self._send_text(200, person)
        return 200


def main() -> None:
    port = int(os.environ.get("PORT", "8000"))
    redis_host = os.environ.get("REDIS_HOST", "db")
    redis_port = int(os.environ.get("REDIS_PORT", "6379"))
    redis_password = os.environ.get("REDIS_PASSWORD") or None

    client = redis.Redis(
        host=redis_host,
        port=redis_port,
        password=redis_password,
        decode_responses=True,
        socket_connect_timeout=2,
        socket_timeout=2,
    )
    queue = RedisQueue(client)
    httpd = BonusQueueHTTPServer(("0.0.0.0", port), BonusQueueHandler, queue)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
