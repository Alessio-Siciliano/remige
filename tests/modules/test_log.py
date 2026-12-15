"""Test del log: sempre acceso, configurato dalle impostazioni, e che si fa da parte."""

from __future__ import annotations

import logging
import re
import subprocess
import sys
import threading
from collections.abc import Iterator
from pathlib import Path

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
