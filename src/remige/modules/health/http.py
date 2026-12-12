"""Le tre risposte HTTP dei controlli di salute, e un piccolo server per i worker.

========  =========================================================  ===============
Percorso  Cosa risponde                                              Per Kubernetes
========  =========================================================  ===============
/livez    200 se il processo è vivo; non guarda database né altro    livenessProbe
/readyz   200 se i controlli **critici** passano, altrimenti 503      readinessProbe
/healthz  il report completo in JSON; 503 se qualcosa è fallito      monitoraggio
========  =========================================================  ===============

:class:`HealthEndpoints` decide la risposta; la usano sia ``health_app`` (in ``remige.asgi``,
dentro la tua app web) sia :class:`HealthServer` (``queue:work`` e ``schedule:work`` con
``--health-port``, che non hanno un server web).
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

ENDPOINTS = ("livez", "readyz", "healthz")


class HealthEndpoints:
    """Sceglie la risposta per ``/livez``, ``/readyz`` e ``/healthz``.

    Args:
        health: i controlli.
        config: per ``APP_ENV`` e ``HEALTH_TOKEN``. In produzione i dettagli di ``/healthz``
            (nomi dei servizi, errori) si vedono solo con ``Authorization: Bearer <HEALTH_TOKEN>``;
            fuori dalla produzione sempre.
        alive: dice se il processo è vivo (per i worker: il ciclo gira ancora). Default: sempre.
    """

    def __init__(self, health: Health, config: Config, alive: Callable[[], bool] = lambda: True) -> None:
        self.health = health
        self.config = config
        self.alive = alive

    def respond(self, path: str, authorization: str | None = None) -> tuple[int, dict[str, Any]]:
        """Lo stato HTTP e il corpo JSON per ``path``. Conta solo l'ultimo pezzo del percorso."""
        endpoint = path.rstrip("/").rsplit("/", 1)[-1]
        if endpoint == "livez":
            return (200, {"status": "ok"}) if self.alive() else (503, {"status": FAIL})
        if endpoint == "readyz":
            if self.health.draining or not self.alive():
                return 503, {"status": FAIL, "detail": "in chiusura"}
            report = self.health.run(critical_only=True)
            return (200 if report.ready else 503), report.to_dict(self.details(authorization))
        if endpoint == "healthz":
            report = self.health.run()
            return (503 if report.status == FAIL else 200), report.to_dict(self.details(authorization))
        return 404, {"status": FAIL, "detail": "percorsi: /livez, /readyz, /healthz"}

    def details(self, authorization: str | None) -> bool:
        """Se mostrare i dettagli: fuori dalla produzione sì; in produzione solo con il token giusto."""
        if self.config.get_str("APP_ENV", "local").lower() != "production":
            return True
        token = self.config.get("HEALTH_TOKEN")
        if not token or not authorization:
            return False
        return hmac.compare_digest(authorization.encode(), f"Bearer {token}".encode())


def body(content: dict[str, Any]) -> bytes:
    """Il corpo JSON di una risposta."""
    return json.dumps(content, ensure_ascii=False).encode()


class HealthServer:
    """Un server HTTP minimo, in un thread, con le tre risposte: per i processi senza un'app web.

    ``remige queue:work --health-port 8081`` lo accende accanto al worker, così Kubernetes può
    chiedere ``/livez`` anche al pod dei worker.
    """

    def __init__(self, endpoints: HealthEndpoints, port: int, host: str = "0.0.0.0") -> None:  # noqa: S104
        self.endpoints = endpoints
        handler = _handler(endpoints)
        self.server = ThreadingHTTPServer((host, port), handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, name="remige-health", daemon=True)

    @property
    def port(self) -> int:
        """La porta su cui ascolta (utile con ``port=0``, che ne sceglie una libera)."""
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
        def do_GET(self) -> None:  # noqa: N802 - il nome lo decide http.server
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
            pass  # una sonda ogni 10 secondi riempirebbe il log

    return Handler
