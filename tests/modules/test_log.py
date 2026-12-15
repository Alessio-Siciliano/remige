"""Test del log: sempre acceso, configurato dalle impostazioni, e che si fa da parte."""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import threading
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from remige import Application, Config, ConfigError, LogProvider, MailProvider
from remige.modules import log as modules_log
from remige.modules.log import configure_logging
from remige.modules.mail import Mailer, Message

from ..helpers import righe_del_log, senza_configurazione


@pytest.fixture(autouse=True)
def log_come_prima() -> Iterator[None]:
    """Ogni test configura il log a modo suo: dopo, torna quello di default."""
    yield
    configure_logging(Config({}))


def email(app: Application) -> None:
    app.resolve(Mailer).send(Message(to="ada@example.com", subject="Ciao", text="Il link: http://x"))


def test_il_logger_si_chiede_senza_attivare_niente(capsys: pytest.CaptureFixture[str]) -> None:
    with senza_configurazione():
        app = Application(config=Config({"APP_NAME": "negozio"}))
        log = app.resolve(logging.Logger)
        log.info("Ordine %s confermato", 42)

    assert log.name == "negozio"
    uscita = capsys.readouterr()
    assert re.fullmatch(r"\d{4}-\d\d-\d\d [\d:,]+ INFO     negozio: Ordine 42 confermato\n", uscita.out)
    assert uscita.err == ""


def test_senza_log_provider_l_email_si_vede(capsys: pytest.CaptureFixture[str]) -> None:
    with senza_configurazione():
        app = Application(providers=[MailProvider], config=Config({"MAIL_FROM": "noreply@example.com"}))
        email(app)

    righe = capsys.readouterr().out.splitlines()
    assert re.fullmatch(r"[\d:, -]+ INFO     app: Email \(non inviata, MAIL_DRIVER=log\)", righe[0])
    assert "  A:          ada@example.com" in righe
    assert righe[-1] == "Il link: http://x"


def test_anche_le_righe_di_remige_hanno_livello_e_nome(capsys: pytest.CaptureFixture[str]) -> None:
    with senza_configurazione():
        Application(config=Config({"LOG_FORMAT": "%(levelname)s %(name)s: %(message)s"}))
        logging.getLogger("remige.queue").warning("Job SendMail: fallito, riprovo tra 60 s: timeout")
        logging.getLogger("remige.mail").info("Email salvata in storage/mail/1.eml")

    assert capsys.readouterr() == (
        "WARNING remige.queue: Job SendMail: fallito, riprovo tra 60 s: timeout\n"
        "INFO remige.mail: Email salvata in storage/mail/1.eml\n",
        "",
    )


def test_se_il_logging_e_gia_configurato_le_righe_vanno_li_una_volta(
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    # pytest ha configurato il logger radice, come farebbe logging.basicConfig()
    app = Application(config=Config({"APP_NAME": "negozio"}))

    app.resolve(logging.Logger).info("dall'applicazione")
    logging.getLogger("remige.queue").warning("da Remige")

    assert capsys.readouterr().out == ""  # l'uscita di Remige tace
    assert [(r.name, r.getMessage()) for r in caplog.records] == [
        ("negozio", "dall'applicazione"),
        ("remige.queue", "da Remige"),
    ]


def test_un_logging_configurato_dopo_prende_il_posto_di_remige(capsys: pytest.CaptureFixture[str]) -> None:
    righe: list[str] = []

    class Mio(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            righe.append(f"mio: {record.getMessage()}")

    with senza_configurazione():
        app = Application(config=Config({}))
        logging.getLogger().addHandler(Mio())  # come un basicConfig() dopo l'Application
        app.resolve(logging.Logger).warning("una volta sola")

    assert righe == ["mio: una volta sola"]
    assert capsys.readouterr().out == ""


def test_log_level_e_log_file_valgono_anche_per_remige(tmp_path: Path) -> None:
    file_log = tmp_path / "app.log"
    config = Config(
        {"LOG_LEVEL": "error", "LOG_FILE": str(file_log), "LOG_FORMAT": "%(levelname)s %(message)s"}
    )
    with senza_configurazione():
        app = Application(config=config)
        app.resolve(logging.Logger).warning("ignorata")
        app.resolve(logging.Logger).error("dall'applicazione")
        logging.getLogger("remige.queue").warning("ignorata")
        logging.getLogger("remige.queue").error("da Remige")
    configure_logging(Config({}))  # chiude il file

    assert file_log.read_text(encoding="utf-8") == "ERROR dall'applicazione\nERROR da Remige\n"


def test_piu_applicazioni_non_duplicano_le_righe(capsys: pytest.CaptureFixture[str]) -> None:
    with senza_configurazione():
        Application(config=Config({}))
        app = Application(config=Config({}))
        app.resolve(logging.Logger).info("una")
        logging.getLogger("remige").info("due")

    assert len(capsys.readouterr().out.splitlines()) == 2


def test_un_livello_sbagliato_ferma_l_avvio(tmp_path: Path) -> None:
    file_log = tmp_path / "app.log"
    config = Config({"LOG_LEVEL": "chiacchierone", "LOG_FILE": str(file_log)})
    with pytest.raises(ConfigError, match="LOG_LEVEL 'CHIACCHIERONE' non valido. Ammessi: DEBUG, INFO"):
        Application(config=config)
    assert not file_log.exists()  # il livello si controlla prima di aprire il file


def test_log_provider_c_e_ancora_ma_non_serve(capsys: pytest.CaptureFixture[str]) -> None:
    with senza_configurazione():
        app = Application(providers=[LogProvider], config=Config({"LOG_NAME": "negozio"}))
        app.resolve(logging.Logger).info("come prima")

    assert capsys.readouterr().out.endswith("INFO     negozio: come prima\n")


@pytest.mark.parametrize(
    ("impostazioni", "livello"),
    [
        ({}, logging.DEBUG),  # senza APP_ENV si è in sviluppo: si vede tutto
        ({"APP_ENV": "local"}, logging.DEBUG),
        ({"APP_ENV": "testing"}, logging.DEBUG),
        ({"APP_ENV": "production"}, logging.INFO),
        ({"APP_ENV": "Production"}, logging.INFO),
        ({"APP_ENV": "production", "LOG_LEVEL": "debug"}, logging.DEBUG),  # LOG_LEVEL vince sempre
        ({"APP_ENV": "local", "LOG_LEVEL": "WARNING"}, logging.WARNING),
    ],
)
def test_senza_log_level_debug_in_sviluppo_e_info_in_produzione(
    impostazioni: dict[str, str], livello: int
) -> None:
    app = Application(config=Config({"APP_NAME": "negozio", **impostazioni}))
    assert app.resolve(logging.Logger).level == livello
    assert logging.getLogger("remige").level == livello


def test_in_sviluppo_si_vedono_anche_le_righe_debug(capsys: pytest.CaptureFixture[str]) -> None:
    with senza_configurazione():
        app = Application(config=Config({"APP_ENV": "local", "LOG_FORMAT": "%(levelname)s %(message)s"}))
        app.resolve(logging.Logger).debug("dettaglio")
        Application(config=Config({"APP_ENV": "production", "LOG_FORMAT": "%(levelname)s %(message)s"}))
        app.resolve(logging.Logger).debug("nascosta in produzione")
        app.resolve(logging.Logger).info("evento")

    assert capsys.readouterr().out == "DEBUG dettaglio\nINFO evento\n"


# -- errori non gestiti ------------------------------------------------------------------------

SCRIPT = """
from remige import Application, Config

app = Application(config=Config({"LOG_FORMAT": "%(levelname)s %(name)s: %(message)s"}))
raise RuntimeError("servizio giù")
"""


def test_uno_script_con_un_errore_non_gestito_lo_scrive_nel_log(tmp_path: Path) -> None:
    # un processo vero: il gancio scatta solo quando l'errore arriva in cima, e qui ci arriva
    script = tmp_path / "manda.py"
    script.write_text(SCRIPT)
    finito = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, check=False)
    righe = finito.stdout.splitlines()
    assert finito.returncode == 1
    assert (
        righe[0] == "CRITICAL remige: Errore non gestito, il programma si ferma: RuntimeError: servizio giù"
    )
    assert righe[1] == "Traceback (most recent call last):" and righe[-1] == "RuntimeError: servizio giù"
    assert finito.stderr == ""  # il traceback una volta sola: nel log, non anche quello di Python


def _thread_che_si_rompe() -> None:
    raise ValueError("riga illeggibile")


def test_un_thread_con_un_errore_non_gestito_lo_scrive_nel_log(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(threading, "excepthook", threading.__excepthook__)  # pytest mette il suo
    configure_logging(Config({}))
    with righe_del_log("remige") as righe:
        thread = threading.Thread(target=_thread_che_si_rompe, name="importa")
        thread.start()
        thread.join()
    assert righe == ['ERROR Errore non gestito nel thread "importa": ValueError: riga illeggibile']


def test_l_errore_di_un_thread_ha_il_suo_evento(caplog: pytest.LogCaptureFixture) -> None:
    modules_log._unhandled_in_thread(threading.ExceptHookArgs((KeyError, KeyError("x"), None, None)))
    [record] = caplog.records
    assert record.__dict__["event.name"] == "remige.error.unhandled"


def test_un_thread_che_esce_con_sys_exit_non_e_un_errore() -> None:
    with righe_del_log("remige") as righe:
        modules_log._unhandled_in_thread(threading.ExceptHookArgs((SystemExit, SystemExit(), None, None)))
        modules_log._unhandled_in_thread(threading.ExceptHookArgs((KeyError, None, None, None)))
    assert righe == ['ERROR Errore non gestito nel thread "?": KeyError']


def test_ctrl_c_resta_quello_di_python(monkeypatch: pytest.MonkeyPatch) -> None:
    visti: list[type[BaseException]] = []
    monkeypatch.setattr(sys, "__excepthook__", lambda tipo, errore, tb: visti.append(tipo))
    with righe_del_log("remige") as righe:
        modules_log._unhandled(KeyboardInterrupt, KeyboardInterrupt(), None)
    assert visti == [KeyboardInterrupt] and righe == []


def test_un_errore_di_remige_e_solo_il_suo_messaggio() -> None:
    assert modules_log.describe_error(ConfigError("Manca APP_KEY.")) == "Manca APP_KEY."
    assert modules_log.describe_error(RuntimeError("giù")) == "RuntimeError: giù"
    assert modules_log.describe_error(RuntimeError()) == "RuntimeError"


def test_un_gancio_messo_da_altri_resta(monkeypatch: pytest.MonkeyPatch) -> None:
    def mio(*args: object) -> None: ...

    monkeypatch.setattr(sys, "excepthook", mio)
    monkeypatch.setattr(threading, "excepthook", mio)
    Application(config=Config({}))
    assert sys.excepthook is mio and threading.excepthook is mio


def test_i_ganci_di_python_diventano_quelli_di_remige(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "excepthook", sys.__excepthook__)
    monkeypatch.setattr(threading, "excepthook", threading.__excepthook__)
    Application(config=Config({}))
    Application(config=Config({}))  # una seconda volta: niente cambia
    assert sys.excepthook is modules_log._unhandled
    assert threading.excepthook is modules_log._unhandled_in_thread


def test_il_gancio_scrive_critical_con_il_traceback(caplog: pytest.LogCaptureFixture) -> None:
    errore = RuntimeError("servizio giù")
    try:
        raise errore
    except RuntimeError:
        modules_log._unhandled(RuntimeError, errore, errore.__traceback__)
    [record] = caplog.records
    assert (record.levelname, record.name) == ("CRITICAL", "remige")
    assert record.getMessage() == "Errore non gestito, il programma si ferma: RuntimeError: servizio giù"
    assert record.exc_info is not None and record.exc_info[1] is errore
    assert record.__dict__["event.name"] == "remige.error.unhandled"


# -- canali ------------------------------------------------------------------------------------

FORMATO = "%(levelname)s %(name)s: %(message)s"
OGGI = date.today()


def oggi(file: Path, giorno: date = OGGI) -> Path:
    """Il file di ``daily`` per ``giorno``: ``app.log`` → ``app-2026-12-15.log``."""
    return file.with_name(f"{file.stem}-{giorno.isoformat()}{file.suffix}")


def scrivi(app: Application) -> None:
    app.resolve(logging.Logger).debug("dettaglio")
    app.resolve(logging.Logger).info("ordine confermato")
    logging.getLogger("remige.mail").warning("server lento")
    logging.getLogger("remige.queue").error("job fallito")


def test_console_e_daily_con_il_loro_livello(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    file = tmp_path / "logs" / "app.log"  # la cartella non c'è: la crea
    impostazioni = {
        "APP_NAME": "negozio",
        "LOG_LEVEL": "INFO",
        "LOG_CHANNELS": "console,daily:WARNING",
        "LOG_FILE": str(file),
        "LOG_FORMAT": FORMATO,
    }
    with senza_configurazione():
        app = Application(config=Config(impostazioni))
        scrivi(app)
    configure_logging(Config({}))  # chiude il file

    assert capsys.readouterr().out == (
        "INFO negozio: ordine confermato\n"
        "WARNING remige.mail: server lento\n"
        "ERROR remige.queue: job fallito\n"
    )
    assert oggi(file).read_text() == "WARNING remige.mail: server lento\nERROR remige.queue: job fallito\n"
    assert not file.exists()  # daily scrive solo nei file con la data


def test_il_livello_di_un_canale_puo_essere_piu_basso_di_log_level(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file = tmp_path / "app.log"
    impostazioni = {
        "LOG_LEVEL": "WARNING",
        "LOG_CHANNELS": " Console , file:debug ",  # spazi e maiuscole non contano
        "LOG_FILE": str(file),
        "LOG_FORMAT": FORMATO,
    }
    with senza_configurazione():
        app = Application(config=Config(impostazioni))
        scrivi(app)
    configure_logging(Config({}))

    assert app.resolve(logging.Logger).level == logging.DEBUG  # passa quello che serve a file
    assert capsys.readouterr().out == "WARNING remige.mail: server lento\nERROR remige.queue: job fallito\n"
    assert file.read_text().splitlines() == [
        "DEBUG app: dettaglio",
        "INFO app: ordine confermato",
        "WARNING remige.mail: server lento",
        "ERROR remige.queue: job fallito",
    ]


def test_le_impostazioni_vuote_valgono_come_non_scritte(capsys: pytest.CaptureFixture[str]) -> None:
    vuote = {"LOG_CHANNELS": "", "LOG_FILE": "", "LOG_LEVEL": "", "LOG_FORMAT": "", "LOG_RETENTION_DAYS": ""}
    with senza_configurazione():
        app = Application(config=Config({"APP_NAME": "negozio", **vuote}))
        app.resolve(logging.Logger).debug("come senza le righe")

    # il terminale, DEBUG in sviluppo, il formato di sempre, e nessun file
    assert re.fullmatch(r"[\d:, -]+ DEBUG    negozio: come senza le righe\n", capsys.readouterr().out)
    assert modules_log.where_errors_go() == (True, [])


def test_null_spegne_il_log(capsys: pytest.CaptureFixture[str]) -> None:
    with senza_configurazione():
        app = Application(config=Config({"LOG_CHANNELS": "null"}))
        scrivi(app)
    # niente, nemmeno sullo standard error: senza un'uscita Python stamperebbe gli errori lì
    assert capsys.readouterr() == ("", "")


def test_una_virgola_in_piu_non_fa_danni(capsys: pytest.CaptureFixture[str]) -> None:
    with senza_configurazione():
        app = Application(config=Config({"LOG_CHANNELS": "console,,", "LOG_FORMAT": FORMATO}))
        app.resolve(logging.Logger).info("una volta")
    assert capsys.readouterr().out == "INFO app: una volta\n"


@pytest.mark.parametrize(
    ("impostazioni", "errore"),
    [
        (
            {"LOG_CHANNELS": "cosole"},
            "LOG_CHANNELS: canale 'cosole' non valido. Ammessi: console, file, daily, null.",
        ),
        ({"LOG_CHANNELS": "console,console:ERROR"}, "LOG_CHANNELS: il canale console compare due volte."),
        (
            {"LOG_CHANNELS": "null,console"},
            "LOG_CHANNELS: null spegne il log, non va insieme ad altri canali.",
        ),
        ({"LOG_CHANNELS": "daily"}, "LOG_CHANNELS contiene daily: serve LOG_FILE, il file in cui scrivere"),
        ({"LOG_CHANNELS": "console,file"}, "LOG_CHANNELS contiene file: serve LOG_FILE"),
        (
            {"LOG_CHANNELS": "console,daily:AVVISO", "LOG_FILE": "app.log"},
            "LOG_CHANNELS: livello 'AVVISO' non valido per daily. "
            "Ammessi: DEBUG, INFO, WARNING, ERROR, CRITICAL.",
        ),
        ({"LOG_CHANNELS": "console:"}, "LOG_CHANNELS: livello '' non valido per console."),
        ({"LOG_RETENTION_DAYS": "0"}, "LOG_RETENTION_DAYS deve essere almeno 1 (il file di oggi)."),
        (
            {"LOG_RETENTION_DAYS": "un mese"},
            "'LOG_RETENTION_DAYS' deve essere un numero intero, non 'un mese'.",
        ),
    ],
)
def test_un_canale_sbagliato_ferma_l_avvio(impostazioni: dict[str, str], errore: str) -> None:
    with pytest.raises(ConfigError, match=re.escape(errore)):
        Application(config=Config(impostazioni))


def test_un_errore_nei_canali_non_lascia_file(tmp_path: Path) -> None:
    file = tmp_path / "app.log"
    config = Config({"LOG_CHANNELS": "file,daily:TANTO", "LOG_FILE": str(file)})
    with pytest.raises(ConfigError):
        Application(config=config)
    assert list(tmp_path.iterdir()) == []  # si controlla tutto prima di aprire un file


def test_una_cartella_impossibile_ferma_l_avvio(tmp_path: Path) -> None:
    (tmp_path / "logs").write_text("sono un file, non una cartella")
    config = Config({"LOG_FILE": str(tmp_path / "logs" / "app.log")})
    with pytest.raises(ConfigError, match="LOG_FILE: non riesco a creare la cartella '.*logs'"):
        Application(config=config)


def test_daily_senza_righe_non_crea_il_file(tmp_path: Path) -> None:
    file = tmp_path / "app.log"
    configure_logging(Config({"LOG_CHANNELS": "daily", "LOG_FILE": str(file)}))
    assert list(tmp_path.iterdir()) == []


def test_daily_tace_se_il_logging_e_gia_configurato(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    file = tmp_path / "app.log"
    app = Application(config=Config({"LOG_CHANNELS": "daily", "LOG_FILE": str(file)}))
    app.resolve(logging.Logger).warning("va a pytest")
    assert list(tmp_path.iterdir()) == []
    assert caplog.messages == ["va a pytest"]


def riga(giorno: date, testo: str) -> logging.LogRecord:
    record = logging.LogRecord("app", logging.INFO, __file__, 1, testo, None, None)
    record.created = datetime.combine(giorno, datetime.min.time()).timestamp() + 3600
    return record


def test_daily_a_mezzanotte_passa_al_file_del_giorno_dopo(tmp_path: Path) -> None:
    file = tmp_path / "app.log"
    domani = OGGI + timedelta(days=1)
    handler = modules_log._DailyFileHandler(str(file), 14)
    handler.setFormatter(logging.Formatter("%(message)s"))
    handler.handle(riga(OGGI, "prima di mezzanotte"))
    handler.handle(riga(domani, "dopo mezzanotte"))
    handler.handle(riga(OGGI, "in ritardo"))  # un thread lento: non torna al file di ieri
    handler.close()

    assert oggi(file).read_text() == "prima di mezzanotte\n"
    assert oggi(file, domani).read_text() == "dopo mezzanotte\nin ritardo\n"
    assert handler.path == str(oggi(file, domani))


def test_daily_cancella_i_file_piu_vecchi_dei_giorni_da_tenere(tmp_path: Path) -> None:
    file = tmp_path / "app.log"
    for giorni_fa in range(5):
        oggi(file, OGGI - timedelta(days=giorni_fa)).write_text("vecchio\n")
    altri = ["app.log", "app-2026-13-45.log", "altro-2020-01-01.log", "app-2020-01-01.txt"]
    for nome in altri:
        (tmp_path / nome).write_text("non è di daily\n")

    handler = modules_log._DailyFileHandler(str(file), 3)  # oggi, ieri e l'altro ieri
    restano = sorted(f.name for f in tmp_path.iterdir())
    assert restano == sorted([*altri, *(oggi(file, OGGI - timedelta(days=n)).name for n in range(3))])

    handler.setFormatter(logging.Formatter("%(message)s"))
    handler.handle(riga(OGGI + timedelta(days=1), "domani"))  # cambia il giorno: un altro va via
    handler.close()
    assert not oggi(file, OGGI - timedelta(days=2)).exists()
    assert oggi(file, OGGI - timedelta(days=1)).exists()


@pytest.mark.parametrize(
    ("impostazioni", "dove"),
    [
        ({}, (True, [])),
        ({"LOG_CHANNELS": "console:CRITICAL"}, (False, [])),
        ({"LOG_LEVEL": "CRITICAL"}, (False, [])),
        ({"LOG_CHANNELS": "null"}, (False, [])),
        ({"LOG_CHANNELS": "file,daily", "LOG_FILE": "LOG"}, (False, ["LOG", "DAILY"])),
        ({"LOG_CHANNELS": "console:ERROR,file", "LOG_FILE": "LOG"}, (True, ["LOG"])),
    ],
)
def test_dove_finiscono_gli_errori(
    tmp_path: Path, impostazioni: dict[str, str], dove: tuple[bool, list[str]]
) -> None:
    file = str(tmp_path / "app.log")
    impostazioni = {chiave: valore.replace("LOG", file) for chiave, valore in impostazioni.items()}
    configure_logging(Config(impostazioni))
    attesi = [file if f == "LOG" else str(oggi(Path(file))) for f in dove[1]]
    assert modules_log.where_errors_go() == (dove[0], attesi)


# -- formato -----------------------------------------------------------------------------------


def righe_json(capsys: pytest.CaptureFixture[str]) -> list[dict[str, Any]]:
    return [json.loads(riga) for riga in capsys.readouterr().out.splitlines()]


def test_in_json_una_riga_ha_i_campi_di_opentelemetry(capsys: pytest.CaptureFixture[str]) -> None:
    impostazioni = {"APP_NAME": "negozio", "APP_ENV": "production", "LOG_FORMAT": "json"}
    with senza_configurazione():
        app = Application(config=Config(impostazioni))
        app.resolve(logging.Logger).warning("Scorte basse: %s pezzi", 3)

    [riga] = righe_json(capsys)
    assert datetime.fromisoformat(riga.pop("timestamp")).utcoffset() is not None  # con il fuso
    attributi = riga.pop("attributes")
    assert riga == {
        "severity_text": "WARNING",
        "severity_number": 13,
        "body": "Scorte basse: 3 pezzi",
        "resource": {
            "service.name": "negozio",
            "deployment.environment.name": "production",
            "process.pid": os.getpid(),
        },
    }
    assert attributi == {
        "logger": "negozio",
        "code.function.name": "test_in_json_una_riga_ha_i_campi_di_opentelemetry",
        "code.file.path": __file__,
        "code.line.number": attributi["code.line.number"],
        "thread.name": "MainThread",
    }


def test_in_json_i_campi_di_extra_vanno_negli_attributi(capsys: pytest.CaptureFixture[str]) -> None:
    with senza_configurazione():
        app = Application(config=Config({"LOG_FORMAT": "JSON"}))  # maiuscole o minuscole
        app.resolve(logging.Logger).info(
            "Ordine confermato", extra={"order_id": 42, "total": 99.9, "giorno": date(2026, 12, 15)}
        )

    [riga] = righe_json(capsys)
    assert riga["body"] == "Ordine confermato"
    assert riga["attributes"]["order_id"] == 42
    assert riga["attributes"]["total"] == 99.9
    assert riga["attributes"]["giorno"] == "2026-12-15"  # JSON non ha le date: diventa testo
    assert riga["resource"]["service.name"] == "app"
    assert riga["resource"]["deployment.environment.name"] == "local"


def test_in_json_l_errore_e_il_traceback_stanno_nella_stessa_riga(capsys: pytest.CaptureFixture[str]) -> None:
    with senza_configurazione():
        app = Application(config=Config({"LOG_FORMAT": "json"}))
        try:
            raise ConfigError("Manca APP_KEY.")
        except ConfigError:
            app.resolve(logging.Logger).exception("Avvio fallito")
        try:
            raise ValueError("riga illeggibile")
        except ValueError:
            logging.getLogger("remige").critical("Fermo", stack_info=True, exc_info=True)

    errore, critico = righe_json(capsys)  # due righe, non una per riga del traceback
    assert (errore["severity_text"], errore["severity_number"]) == ("ERROR", 17)
    assert errore["attributes"]["exception.type"] == "remige.exceptions.ConfigError"
    assert errore["attributes"]["exception.message"] == "Manca APP_KEY."
    assert errore["attributes"]["exception.stacktrace"].startswith("Traceback (most recent call last):")
    assert critico["severity_number"] == 21
    assert critico["attributes"]["exception.type"] == "ValueError"
    assert critico["attributes"]["code.stacktrace"].startswith("Stack (most recent call last):")


@pytest.mark.parametrize(
    ("livello", "numero"),
    [
        (logging.DEBUG, 5),
        (5, 5),
        (logging.INFO, 9),
        (25, 9),
        (logging.WARNING, 13),
        (logging.ERROR, 17),
        (60, 21),
    ],
)
def test_il_numero_di_gravita_di_opentelemetry(livello: int, numero: int) -> None:
    assert modules_log._severity_number(livello) == numero


def test_text_e_il_formato_di_default(capsys: pytest.CaptureFixture[str]) -> None:
    with senza_configurazione():
        app = Application(config=Config({"LOG_FORMAT": " Text "}))
        app.resolve(logging.Logger).info("Ordine confermato", extra={"order_id": 42})
    # extra non si vede nel testo: chi non usa JSON non nota niente
    assert re.fullmatch(r"[\d:, -]+ INFO     app: Ordine confermato\n", capsys.readouterr().out)


@pytest.mark.parametrize("formato", ["jsn", "%(levelname"])
def test_un_formato_sbagliato_ferma_l_avvio(formato: str) -> None:
    errore = f"LOG_FORMAT '{formato}' non valido. Ammessi: text, json, oppure un formato di logging"
    with pytest.raises(ConfigError, match=re.escape(errore)):
        Application(config=Config({"LOG_FORMAT": formato}))
