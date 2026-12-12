"""Le tre risposte HTTP: HealthEndpoints, il server dei worker e health_app per ASGI."""

from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.request
from typing import Any

import pytest

from remige import Application, Config, ConfigError, HealthProvider, ServiceProvider
from remige.asgi import Message, health_app
from remige.modules.health import Health, HealthEndpoints, HealthServer, Result, start_health_server


def va() -> Result:
    return Result.ok("risponde")


def rotto() -> Result:
    return Result.fail("giù")


class Controlli(ServiceProvider):
    """Un database (critico) che va e una cache (non critica) rotta."""

    def health(self, health: Health) -> None:
        health.check("database", va, critical=True)
        health.check("cache", rotto)


def crea_app(**impostazioni: str) -> Application:
    return Application(providers=[HealthProvider, Controlli], config=Config(impostazioni))


def endpoints(alive: bool = True, **impostazioni: str) -> HealthEndpoints:
    app = crea_app(**impostazioni)
    return HealthEndpoints(app.resolve(Health), app.config, lambda: alive)


def test_livez_readyz_healthz() -> None:
    risposte = endpoints()
    assert risposte.respond("/livez") == (200, {"status": "ok"})
    stato, corpo = risposte.respond("/health/readyz/")  # conta solo l'ultimo pezzo
    assert stato == 200 and corpo["checks"]["database"]["detail"] == "risponde"
    stato, corpo = risposte.respond("/qualsiasi/prefisso/healthz")
    assert stato == 503 and corpo["status"] == "fail"  # la cache è rotta
    assert set(corpo["checks"]) == {"database", "cache"}
    assert risposte.respond("/altro") == (
        404,
        {"status": "fail", "detail": "percorsi: /livez, /readyz, /healthz"},
    )


def test_readyz_guarda_solo_i_critici() -> None:
    stato, corpo = endpoints().respond("/readyz")
    assert stato == 200 and list(corpo["checks"]) == ["database"]


def test_un_worker_bloccato_o_in_chiusura() -> None:
    bloccato = endpoints(alive=False)
    assert bloccato.respond("/livez") == (503, {"status": "fail"})
    assert bloccato.respond("/readyz") == (503, {"status": "fail", "detail": "in chiusura"})
    in_chiusura = endpoints()
    in_chiusura.health.drain()
    assert in_chiusura.respond("/livez")[0] == 200  # vivo: sta solo finendo
    assert in_chiusura.respond("/readyz")[0] == 503


def test_i_dettagli_in_produzione_solo_con_il_token() -> None:
    produzione = endpoints(APP_ENV="production", HEALTH_TOKEN="segreto")
    assert produzione.respond("/healthz") == (503, {"status": "fail"})
    assert produzione.respond("/healthz", "Bearer sbagliato") == (503, {"status": "fail"})
    assert "checks" in produzione.respond("/healthz", "Bearer segreto")[1]
    assert not endpoints(APP_ENV="production").details("Bearer ")  # senza HEALTH_TOKEN: mai
    assert endpoints(APP_ENV="staging").details(None)


def chiedi(url: str, metodo: str = "GET", token: str | None = None) -> tuple[int, bytes]:
    richiesta = urllib.request.Request(url, method=metodo)
    if token:
        richiesta.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(richiesta, timeout=5) as risposta:  # noqa: S310 - localhost
            assert risposta.headers["Content-Type"] == "application/json"
            assert risposta.headers["Cache-Control"] == "no-store"
            return risposta.status, risposta.read()
    except urllib.error.HTTPError as errore:
        with errore:  # chiuderla: da Python 3.14 una risposta lasciata aperta dà un ResourceWarning
            return errore.code, errore.read()


def test_il_server_dei_worker() -> None:
    server = HealthServer(endpoints(), port=0, host="127.0.0.1").start()
    base = f"http://127.0.0.1:{server.port}"
    try:
        assert chiedi(f"{base}/livez") == (200, b'{"status": "ok"}')
        assert chiedi(f"{base}/livez", "HEAD") == (200, b"")
        assert chiedi(f"{base}/readyz?probe=1")[0] == 200
        stato, corpo = chiedi(f"{base}/healthz")
        assert stato == 503 and json.loads(corpo)["checks"]["cache"]["detail"] == "giù"
    finally:
        server.stop()


def test_start_health_server_e_senza_provider() -> None:
    app = crea_app(APP_ENV="production", HEALTH_TOKEN="t")
    server = start_health_server(app, 0, lambda: True)
    try:
        assert server.endpoints.health is app.resolve(Health)
        stato, corpo = chiedi(f"http://127.0.0.1:{server.port}/healthz", token="t")
        assert stato == 503 and b"checks" in corpo
    finally:
        server.stop()
    with pytest.raises(
        ConfigError, match="ma il modulo salute non è attivo.\nPer attivarlo aggiungi HealthProvider"
    ):
        start_health_server(Application(), 0, lambda: True)


# -- health_app (ASGI) ----------------------------------------------------------------------------


def chiama(app: Any, scope: dict[str, Any], ricevuti: list[Message] | None = None) -> list[Message]:
    inviati: list[Message] = []
    da_ricevere = list(ricevuti or [])

    async def receive() -> Message:
        return da_ricevere.pop(0)

    async def send(messaggio: Message) -> None:
        inviati.append(messaggio)

    asyncio.run(app(scope, receive, send))
    return inviati


def http(path: str, method: str = "GET", headers: list[tuple[bytes, bytes]] | None = None) -> dict[str, Any]:
    return {"type": "http", "method": method, "path": path, "headers": headers or []}


def risposta(messaggi: list[Message]) -> tuple[int, dict[str, Any] | bytes]:
    inizio, corpo = messaggi
    assert dict(inizio["headers"])[b"content-type"] == b"application/json"
    contenuto = corpo["body"]
    return inizio["status"], json.loads(contenuto) if contenuto else contenuto


def test_health_app() -> None:
    asgi = health_app(crea_app())
    assert risposta(chiama(asgi, http("/health/livez"))) == (200, {"status": "ok"})
    assert risposta(chiama(asgi, http("/health/readyz")))[0] == 200
    stato, corpo = risposta(chiama(asgi, http("/health/healthz")))
    assert stato == 503 and isinstance(corpo, dict) and corpo["checks"]["cache"]["status"] == "fail"
    assert risposta(chiama(asgi, http("/health/livez", "HEAD"))) == (200, b"")
    assert risposta(chiama(asgi, http("/health/healthz", "POST")))[0] == 405
    assert chiama(asgi, {"type": "websocket", "path": "/livez"}) == []


def test_health_app_con_il_token() -> None:
    asgi = health_app(crea_app(APP_ENV="production", HEALTH_TOKEN="segreto"))
    assert risposta(chiama(asgi, http("/healthz"))) == (503, {"status": "fail"})
    con_token = http("/healthz", headers=[(b"authorization", b"Bearer segreto")])
    _, corpo = risposta(chiama(asgi, con_token))
    assert isinstance(corpo, dict) and "checks" in corpo


def test_health_app_da_sola_gestisce_il_lifespan() -> None:
    app = crea_app()
    messaggi = chiama(
        health_app(app),
        {"type": "lifespan"},
        [{"type": "lifespan.startup"}, {"type": "lifespan.shutdown"}],
    )
    assert messaggi == [{"type": "lifespan.startup.complete"}, {"type": "lifespan.shutdown.complete"}]
    assert app.resolve(Health).draining


def test_health_app_senza_provider() -> None:
    with pytest.raises(
        ConfigError, match="ma il modulo salute non è attivo.\nPer attivarlo aggiungi HealthProvider"
    ):
        health_app(Application())
