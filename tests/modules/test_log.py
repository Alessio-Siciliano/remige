"""Test del log: sempre acceso, configurato dalle impostazioni, e che si fa da parte."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from remige import Application, Config, ConfigError, LogProvider, MailProvider
from remige.modules.log import configure_logging
from remige.modules.mail import Mailer, Message


@pytest.fixture(autouse=True)
def log_come_prima() -> Iterator[None]:
    """Ogni test configura il log a modo suo: dopo, torna quello di default."""
    yield
    configure_logging(Config({}))


@contextmanager
def senza_configurazione() -> Iterator[None]:
    """Il logging di Python come in un progetto nuovo o con uvicorn: nessuno ha configurato il
    logger radice. Pytest invece lo configura all'inizio di ogni test, per catturare le righe:
    per questo è un ``with`` nel test, non una fixture."""
    radice = logging.getLogger()
    gestori, radice.handlers = radice.handlers, []
    try:
        yield
    finally:
        radice.handlers = gestori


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
