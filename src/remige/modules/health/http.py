"""The three HTTP responses of the health checks, and a small server for the workers.

========  =========================================================  ===============
Path      What it answers                                            For Kubernetes
========  =========================================================  ===============
/livez    200 if the process is alive; doesn't look at the database  livenessProbe
/readyz   200 if the **critical** checks pass, otherwise 503         readinessProbe
/healthz  the full report in JSON; 503 if something failed           monitoring
========  =========================================================  ===============

:class:`HealthEndpoints` decides the response; both ``health_app`` (in ``remige.asgi``, inside
your web app) and :class:`HealthServer` (``queue:work`` and ``schedule:work`` with
``--health-port``, which have no web server) use it.
"""

from __future__ import annotations

import hmac
import json
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from ...config import Config
from .health import FAIL, Health

#: the paths it answers; a 404 lists them.
ENDPOINTS = ("livez", "readyz", "healthz")


class HealthEndpoints:
    """Chooses the response for ``/livez``, ``/readyz`` and ``/healthz``.

    Args:
        health: the checks.
        config: for ``APP_ENV`` and ``HEALTH_TOKEN``. In production the details of ``/healthz``
            (names of the services, errors) show only with ``Authorization: Bearer <HEALTH_TOKEN>``;
            outside production always.
        alive: tells if the process is alive (for the workers: the loop still runs). Default: always.
    """

    def __init__(self, health: Health, config: Config, alive: Callable[[], bool] = lambda: True) -> None:
        self.health = health
        self.config = config
        self.alive = alive

    def respond(self, path: str, authorization: str | None = None) -> tuple[int, dict[str, Any]]:
        """The HTTP status and the JSON body for ``path``. Only the last part of the path counts."""
        endpoint = path.rstrip("/").rsplit("/", 1)[-1]
        if endpoint == "livez":
            return (200, {"status": "ok"}) if self.alive() else (503, {"status": FAIL})
        if endpoint == "readyz":
            if self.health.draining or not self.alive():
                return 503, {"status": FAIL, "detail": "shutting down"}
            report = self.health.run(critical_only=True)
            return (200 if report.ready else 503), report.to_dict(self.details(authorization))
        if endpoint == "healthz":
            report = self.health.run()
            return (503 if report.status == FAIL else 200), report.to_dict(self.details(authorization))
        return 404, {"status": FAIL, "detail": "paths: " + ", ".join(f"/{name}" for name in ENDPOINTS)}

    def details(self, authorization: str | None) -> bool:
        """Whether to show the details: outside production yes; in production only with the right token."""
        if self.config.get_str("APP_ENV", "local").lower() != "production":
            return True
        token = self.config.get("HEALTH_TOKEN")
        if not token or not authorization:
            return False
        return hmac.compare_digest(authorization.encode(), f"Bearer {token}".encode())


def body(content: dict[str, Any]) -> bytes:
    """The JSON body of a response."""
    return json.dumps(content, ensure_ascii=False).encode()


class HealthServer:
    """A minimal HTTP server, in a thread, with the three responses: for processes without a web app.

    ``remige queue:work --health-port 8081`` starts it next to the worker, so Kubernetes can ask
    ``/livez`` of the workers' pod too.
    """

    def __init__(self, endpoints: HealthEndpoints, port: int, host: str = "0.0.0.0") -> None:  # noqa: S104
        self.endpoints = endpoints
        handler = _handler(endpoints)
        self.server = ThreadingHTTPServer((host, port), handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, name="remige-health", daemon=True)

    @property
    def port(self) -> int:
        """The port it listens on (useful with ``port=0``, which picks a free one)."""
        return int(self.server.server_address[1])

    def start(self) -> HealthServer:
        self.thread.start()
        return self

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()


def _handler(endpoints: HealthEndpoints) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - http.server decides the name
            self._answer(send_body=True)

        def do_HEAD(self) -> None:  # noqa: N802
            self._answer(send_body=False)

        def _answer(self, send_body: bool) -> None:
            status, content = endpoints.respond(self.path.split("?", 1)[0], self.headers.get("Authorization"))
            data = body(content)
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if send_body:
                self.wfile.write(data)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            pass  # a probe every 10 seconds would fill the log

    return Handler
