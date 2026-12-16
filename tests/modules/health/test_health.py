"""Health, Result e Report: registrare i controlli, eseguirli insieme, tempi massimi ed errori."""

from __future__ import annotations

import threading
import time

import pytest

from remige import Application, Config, ConfigError, HealthProvider, ServiceProvider
from remige.modules.health import FAIL, OK, WARN, CheckResult, Health, Report, Result


class Saluti:
    """Un servizio qualsiasi, da chiedere nei controlli."""

    nome = "Ada"


class ControlloConServizio:
    def __init__(self, saluti: Saluti) -> None:
        self.saluti = saluti

    def check(self) -> Result:
        return Result.ok(f"c'è {self.saluti.nome}")


class ControlloAsync:
    async def check(self, saluti: Saluti) -> Result:
        return Result.warn(f"async, {saluti.nome}")


def controllo_funzione(saluti: Saluti) -> Result:
    return Result.ok(saluti.nome)


def nessun_esito() -> None:
    return None


def esito_sbagliato() -> str:
    return "tutto bene"


def esplode() -> Result:
    raise ConnectionError("connessione rifiutata\nseconda riga")


def esplode_muto() -> Result:
    raise TimeoutError


def health(timeout: float = 5.0) -> Health:
    app = Application()
    app.singleton(Saluti)
    return Health(app, timeout=timeout)


def esiti(report: Report) -> dict[str, tuple[str, str]]:
    return {check.name: (check.status, check.detail) for check in report.checks}


def test_result() -> None:
    assert Result.ok() == Result(OK, "")
    assert Result.warn("piano") == Result(WARN, "piano")
    assert Result.fail("giù") == Result(FAIL, "giù")


def test_classi_funzioni_async_ed_errori() -> None:
    controlli = health()
    controlli.check("classe", ControlloConServizio)
    controlli.check("async", ControlloAsync)
    controlli.check("funzione", controllo_funzione, critical=True)
    controlli.check("niente", nessun_esito)
    controlli.check("sbagliato", esito_sbagliato)
    controlli.check("eccezione", esplode)
    controlli.check("muto", esplode_muto)
    assert esiti(controlli.run()) == {
        "classe": (OK, "c'è Ada"),
        "async": (WARN, "async, Ada"),
        "funzione": (OK, "Ada"),
        "niente": (OK, ""),  # None vale ok
        "sbagliato": (FAIL, "il controllo ha restituito 'tutto bene': deve restituire un Result"),
        "eccezione": (FAIL, "ConnectionError: connessione rifiutata"),
        "muto": (FAIL, "TimeoutError"),
    }


def test_registrare_male() -> None:
    controlli = health().check("uno", nessun_esito)
    with pytest.raises(ValueError, match="Il controllo 'uno' c'è già"):
        controlli.check("uno", nessun_esito)
    with pytest.raises(TypeError, match="Saluti deve avere un metodo check"):
        controlli.check("due", Saluti)
    with pytest.raises(TypeError, match="vuole una classe con check\\(\\) o una funzione"):
        controlli.check("tre", "non chiamabile")  # type: ignore[arg-type]


def test_tutti_insieme_con_un_tempo_massimo() -> None:
    via = threading.Event()

    def lento() -> Result:
        via.wait(5)
        return Result.ok()

    def un_po_lento() -> Result:
        time.sleep(0.05)
        return Result.ok()

    controlli = health(timeout=0.2)
    controlli.check("bloccato", lento)
    for numero in range(5):
        controlli.check(f"lento-{numero}", un_po_lento)
    inizio = time.monotonic()
    report = controlli.run()
    via.set()
    assert time.monotonic() - inizio < 0.6  # insieme: non 0.2 + 5 x 0.05
    bloccato = report.checks[0]
    assert (bloccato.status, bloccato.detail) == (FAIL, "nessuna risposta in 0.2 s")
    assert bloccato.duration_ms >= 200
    assert all(check.status == OK for check in report.checks[1:])


def test_il_tempo_massimo_di_un_controllo() -> None:
    via = threading.Event()
    controlli = health(timeout=5).check("pigro", lambda: via.wait(5), timeout=0.05)
    assert controlli.checks["pigro"].timeout == 0.05
    assert esiti(controlli.run()) == {"pigro": (FAIL, "nessuna risposta in 0.05 s")}
    via.set()


def test_only_e_solo_i_critici() -> None:
    controlli = health()
    controlli.check("database", nessun_esito, critical=True)
    controlli.check("cache", nessun_esito)
    controlli.check("coda", nessun_esito)
    assert [c.name for c in controlli.run(["coda", "database"]).checks] == ["database", "coda"]
    assert [c.name for c in controlli.run(critical_only=True).checks] == ["database"]
    with pytest.raises(ValueError, match="Controlli sconosciuti: disco. Ci sono: database, cache, coda."):
        controlli.run(["disco"])
    with pytest.raises(ValueError, match="Ci sono: nessuno."):
        health().run(["disco"])


def test_il_report() -> None:
    def report(*stati: tuple[str, bool]) -> Report:
        return Report(
            [CheckResult(f"c{n}", stato, "", 1, critico) for n, (stato, critico) in enumerate(stati)]
        )

    assert (report().status, report().ready) == (OK, True)
    assert (report((OK, True), (WARN, False)).status, report((WARN, True)).ready) == (WARN, True)
    non_critico = report((OK, True), (FAIL, False), (WARN, False))
    assert (non_critico.status, non_critico.ready) == (FAIL, True)
    assert non_critico.named(FAIL) == ["c1"] and non_critico.named(WARN) == ["c2"]
    assert (report((FAIL, True)).status, report((FAIL, True)).ready) == (FAIL, False)
    assert non_critico.to_dict(details=False) == {"status": FAIL}
    assert non_critico.to_dict()["checks"]["c1"] == {
        "status": FAIL,
        "detail": "",
        "duration_ms": 1,
        "critical": False,
    }


def test_drain() -> None:
    controlli = health()
    assert not controlli.draining
    controlli.drain()
    assert controlli.draining


class ControlliMiei(ServiceProvider):
    def register(self) -> None:
        self.app.singleton(Saluti)

    def health(self, health: Health) -> None:
        health.check("saluti", ControlloConServizio, critical=True, timeout=1)


def test_il_provider_raccoglie_i_controlli_dei_provider() -> None:
    app = Application(providers=[HealthProvider, ControlliMiei], config=Config({"HEALTH_TIMEOUT": "2.5"}))
    controlli = app.resolve(Health)
    assert app.resolve(Health) is controlli
    assert controlli.timeout == 2.5
    assert list(controlli.checks) == ["saluti"]  # nessun modulo di Remige: nessun controllo suo
    assert esiti(controlli.run()) == {"saluti": (OK, "c'è Ada")}
    assert "health" in app.console.commands


@pytest.mark.parametrize(
    ("impostazione", "valore", "errore"),
    [
        ("HEALTH_TIMEOUT", "x", "'HEALTH_TIMEOUT' deve essere un numero, non 'x'."),
        ("HEALTH_QUEUE_MAX_WAIT", "5m", "'HEALTH_QUEUE_MAX_WAIT' deve essere un numero intero, non '5m'."),
        (
            "HEALTH_SCHEDULE_MAX_DELAY",
            "x",
            "'HEALTH_SCHEDULE_MAX_DELAY' deve essere un numero intero, non 'x'.",
        ),
        ("HEALTH_MAIL", "forse", "'HEALTH_MAIL' deve essere vero o falso (true/false, 1/0), non 'forse'."),
    ],
)
def test_un_impostazione_sbagliata_ferma_l_avvio(impostazione: str, valore: str, errore: str) -> None:
    # all'avvio, come gli altri moduli: non al primo controllo di salute, magari in produzione.
    # Anche se il controllo che la usa non c'è (qui niente coda né scheduler)
    with pytest.raises(ConfigError) as eccezione:
        Application(providers=[HealthProvider], config=Config({impostazione: valore}))
    assert str(eccezione.value) == errore
