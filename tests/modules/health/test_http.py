"""The three HTTP responses: HealthEndpoints, the workers' server and health_app for ASGI."""

from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.request
from typing import Any

import pytest

from remige import Application, Config, ConfigError, HealthProvider, ServiceProvider
from remige.asgi import _Message, health_app
from remige.modules.health import Health, Result, _start_health_server
from remige.modules.health.http import HealthEndpoints, HealthServer


def works() -> Result:
    return Result.ok("answers")


def broken() -> Result:
    return Result.fail("down")


class Checks(ServiceProvider):
    """A database (critical) that works and a broken cache (not critical)."""

    def health(self, health: Health) -> None:
        health.check("database", works, critical=True)
        health.check("cache", broken)


def make_app(**settings: str) -> Application:
    return Application(providers=[HealthProvider, Checks], config=Config(settings))


def endpoints(alive: bool = True, **settings: str) -> HealthEndpoints:
    app = make_app(**settings)
    return HealthEndpoints(app.resolve(Health), app.config, lambda: alive)


def test_livez_readyz_healthz() -> None:
    responses = endpoints()
    assert responses.respond("/livez") == (200, {"status": "ok"})
    status, body = responses.respond("/health/readyz/")  # only the last part counts
    assert status == 200 and body["checks"]["database"]["detail"] == "answers"
    status, body = responses.respond("/any/prefix/healthz")
    assert status == 503 and body["status"] == "fail"  # the cache is broken
    assert set(body["checks"]) == {"database", "cache"}
    assert responses.respond("/other") == (
        404,
        {"status": "fail", "detail": "paths: /livez, /readyz, /healthz"},
    )


def test_readyz_looks_only_at_the_critical_ones() -> None:
    status, body = endpoints().respond("/readyz")
    assert status == 200 and list(body["checks"]) == ["database"]


def test_a_stuck_or_shutting_down_worker() -> None:
    stuck = endpoints(alive=False)
    assert stuck.respond("/livez") == (503, {"status": "fail"})
    assert stuck.respond("/readyz") == (503, {"status": "fail", "detail": "shutting down"})
    shutting_down = endpoints()
    shutting_down.health.drain()
    assert shutting_down.respond("/livez")[0] == 200  # alive: it's just finishing
    assert shutting_down.respond("/readyz")[0] == 503


def test_the_details_in_production_only_with_the_token() -> None:
    production = endpoints(APP_ENV="production", HEALTH_TOKEN="secret")
    assert production.respond("/healthz") == (503, {"status": "fail"})
    assert production.respond("/healthz", "Bearer wrong") == (503, {"status": "fail"})
    assert "checks" in production.respond("/healthz", "Bearer secret")[1]
    assert not endpoints(APP_ENV="production").details("Bearer ")  # without HEALTH_TOKEN: never
    assert endpoints(APP_ENV="staging").details(None)


def ask(url: str, method: str = "GET", token: str | None = None) -> tuple[int, bytes]:
    request = urllib.request.Request(url, method=method)
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310 - localhost
            assert response.headers["Content-Type"] == "application/json"
            assert response.headers["Cache-Control"] == "no-store"
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        with error:  # close it: since Python 3.14 a response left open gives a ResourceWarning
            return error.code, error.read()


def test_the_workers_server() -> None:
    server = HealthServer(endpoints(), port=0, host="127.0.0.1").start()
    base = f"http://127.0.0.1:{server.port}"
    try:
        assert ask(f"{base}/livez") == (200, b'{"status": "ok"}')
        assert ask(f"{base}/livez", "HEAD") == (200, b"")
        assert ask(f"{base}/readyz?probe=1")[0] == 200
        status, body = ask(f"{base}/healthz")
        assert status == 503 and json.loads(body)["checks"]["cache"]["detail"] == "down"
    finally:
        server.stop()


def test_start_health_server_and_without_provider() -> None:
    app = make_app(APP_ENV="production", HEALTH_TOKEN="t")
    server = _start_health_server(app, 0, lambda: True)
    try:
        assert server.endpoints.health is app.resolve(Health)
        status, body = ask(f"http://127.0.0.1:{server.port}/healthz", token="t")
        assert status == 503 and b"checks" in body
    finally:
        server.stop()
    with pytest.raises(
        ConfigError, match="but the health module is not active.\nTo turn it on, add HealthProvider"
    ):
        _start_health_server(Application(), 0, lambda: True)


# -- health_app (ASGI) ----------------------------------------------------------------------------


def call(app: Any, scope: dict[str, Any], received: list[_Message] | None = None) -> list[_Message]:
    sent: list[_Message] = []
    to_receive = list(received or [])

    async def receive() -> _Message:
        return to_receive.pop(0)

    async def send(message: _Message) -> None:
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    return sent


def http(path: str, method: str = "GET", headers: list[tuple[bytes, bytes]] | None = None) -> dict[str, Any]:
    return {"type": "http", "method": method, "path": path, "headers": headers or []}


def response(messages: list[_Message]) -> tuple[int, dict[str, Any] | bytes]:
    start, body = messages
    assert dict(start["headers"])[b"content-type"] == b"application/json"
    content = body["body"]
    return start["status"], json.loads(content) if content else content


def test_health_app() -> None:
    asgi = health_app(make_app())
    assert response(call(asgi, http("/health/livez"))) == (200, {"status": "ok"})
    assert response(call(asgi, http("/health/readyz")))[0] == 200
    status, body = response(call(asgi, http("/health/healthz")))
    assert status == 503 and isinstance(body, dict) and body["checks"]["cache"]["status"] == "fail"
    assert response(call(asgi, http("/health/livez", "HEAD"))) == (200, b"")
    assert response(call(asgi, http("/health/healthz", "POST")))[0] == 405
    assert call(asgi, {"type": "websocket", "path": "/livez"}) == []


def test_health_app_with_the_token() -> None:
    asgi = health_app(make_app(APP_ENV="production", HEALTH_TOKEN="secret"))
    assert response(call(asgi, http("/healthz"))) == (503, {"status": "fail"})
    with_token = http("/healthz", headers=[(b"authorization", b"Bearer secret")])
    _, body = response(call(asgi, with_token))
    assert isinstance(body, dict) and "checks" in body


def test_health_app_handles_the_lifespan_on_its_own() -> None:
    app = make_app()
    messages = call(
        health_app(app),
        {"type": "lifespan"},
        [{"type": "lifespan.startup"}, {"type": "lifespan.shutdown"}],
    )
    assert messages == [{"type": "lifespan.startup.complete"}, {"type": "lifespan.shutdown.complete"}]
    assert app.resolve(Health).draining


def test_health_app_without_provider() -> None:
    with pytest.raises(
        ConfigError, match="but the health module is not active.\nTo turn it on, add HealthProvider"
    ):
        health_app(Application())
