"""La CLI: i comandi a classi (argparse, DI nel costruttore, uno scope per comando), l'aiuto e
il comando ``remige``, che trova l'applicazione ed esegue i comandi."""

from __future__ import annotations

import argparse
import asyncio
import subprocess
import sys
from collections.abc import Callable, Iterator
from datetime import date
from pathlib import Path

import pytest

import remige
from remige import Application, Command, Config
from remige.console import ApplicationNotFound, load_app, main
from remige.modules.database import DatabaseProvider
from remige.modules.log import configure_logging

from .helpers import FakeResource, senza_configurazione


class Connessione(FakeResource):
    pass


class Registro:
    """Raccoglie quello che fanno i comandi, per verificarlo nei test."""

    def __init__(self) -> None:
        self.righe: list[str] = []


class SalutaCommand(Command):
    name = "saluta"
    help = "Saluta qualcuno"

    def __init__(self, registro: Registro, db: Connessione) -> None:
        self.registro = registro
        self.db = db

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("nome")
        parser.add_argument("--volte", type=int, default=1)

    def handle(self, args: argparse.Namespace) -> int:
        self.registro.righe.extend([f"ciao {args.nome}"] * args.volte)
        return 0


class FallisceCommand(Command):
    name = "fallisce"

    def handle(self, args: argparse.Namespace) -> int:
        return 3


class AsyncCommand(Command):
    name = "async"

    def __init__(self, registro: Registro) -> None:
        self.registro = registro

    async def handle(self, args: argparse.Namespace) -> None:
        await asyncio.sleep(0)
        self.registro.righe.append("async")


class SenzaNome(Command):
    pass


class SenzaHandle(Command):
    name = "senza-handle"


class OmonimoDiSenzaHandle(Command):
    name = "senza-handle"


@pytest.fixture
def registro() -> Registro:
    return Registro()


@pytest.fixture
def app(app: Application, registro: Registro) -> Application:
    """L'``Application`` vuota condivisa, con il registro, la connessione scoped e i comandi di prova."""
    app.instance(Registro, registro)
    app.scoped(Connessione)
    app.console.add(SalutaCommand, FallisceCommand, AsyncCommand)
    return app


@pytest.fixture
def esegui(app: Application, capsys: pytest.CaptureFixture[str]) -> Callable[..., int]:
    """Esegue la console con gli argomenti dati; ``capsys`` tiene fuori stdout e stderr."""

    def _esegui(*argv: str) -> int:
        return app.console.run(list(argv))

    return _esegui


def test_comando_con_argomenti_e_opzioni(esegui: Callable[..., int], registro: Registro) -> None:
    assert esegui("saluta", "Ada", "--volte", "2") == 0
    assert registro.righe == ["ciao Ada", "ciao Ada"]


def test_comando_eseguito_dentro_uno_scope(esegui: Callable[..., int]) -> None:
    esegui("saluta", "Ada")
    assert FakeResource.closed == [1]  # la connessione scoped è chiusa a fine comando


def test_exit_code_restituito_da_handle(esegui: Callable[..., int]) -> None:
    assert esegui("fallisce") == 3


def test_comando_async(esegui: Callable[..., int], registro: Registro) -> None:
    assert esegui("async") == 0
    assert registro.righe == ["async"]


@pytest.mark.parametrize(
    "argv",
    [("inesistente",), ("saluta",)],  # comando sconosciuto; `saluta` senza `nome`
    ids=["comando-sconosciuto", "argomento-mancante"],
)
def test_comando_sconosciuto_o_argomenti_mancanti_ritornano_2(
    esegui: Callable[..., int], argv: tuple[str, ...]
) -> None:
    assert esegui(*argv) == 2


@pytest.mark.parametrize(
    "argv", [("--help",), (), ("saluta", "--help")], ids=["help", "vuoto", "help-comando"]
)
def test_help_ritorna_0(esegui: Callable[..., int], argv: tuple[str, ...]) -> None:
    assert esegui(*argv) == 0


def test_comando_senza_nome_rifiutato(app: Application) -> None:
    with pytest.raises(TypeError):
        app.console.add(SenzaNome)


def test_comando_senza_handle() -> None:
    with pytest.raises(NotImplementedError):
        SenzaHandle().handle(argparse.Namespace())


def test_due_comandi_con_lo_stesso_nome(app: Application) -> None:
    app.console.add(SenzaHandle)
    app.console.add(SenzaHandle)  # la stessa classe due volte è ammessa
    with pytest.raises(ValueError):
        app.console.add(OmonimoDiSenzaHandle)


# -- l'aiuto ----------------------------------------------------------------------------------


class MigrateCommand(Command):
    name = "migrate"
    help = "Esegue le migrazioni"

    def handle(self, args: argparse.Namespace) -> None:
        pass


class MigrateStatusCommand(MigrateCommand):
    name = "migrate:status"
    help = "Mostra le migrazioni " + "eseguite e da eseguire, " * 6


def _aiuto(app: Application, capsys: pytest.CaptureFixture[str], *argv: str) -> str:
    assert app.console.run(list(argv)) == 0
    return capsys.readouterr().out


def test_aiuto_con_i_comandi_raggruppati(app: Application, capsys: pytest.CaptureFixture[str]) -> None:
    app.console.add(MigrateCommand, MigrateStatusCommand)
    app.console.prog = "remige"
    uscita = _aiuto(app, capsys, "--help")
    assert uscita.startswith("uso: remige <comando> [argomenti] [opzioni]\n\nRemige ")
    assert "  -h, --help " in uscita and "  -V, --version " in uscita
    assert "--app" not in uscita  # solo per il comando remige
    righe = uscita[uscita.index("comandi:") :].splitlines()
    # i comandi senza prefisso in "generali", "migrate" nel suo gruppo; le descrizioni lunghe vanno a capo
    assert righe[:4] == [
        "comandi:",
        " generali",
        "  async",
        "  fallisce",
    ]
    assert righe[righe.index(" migrate") + 1].startswith("  migrate           Esegue le migrazioni")
    assert righe[righe.index(" migrate") + 3].startswith("                    ")
    assert righe[-1] == "Aiuto su un comando: remige <comando> --help"
    assert _aiuto(app, capsys) == uscita  # senza comando: l'aiuto


def test_aiuto_senza_comandi(capsys: pytest.CaptureFixture[str]) -> None:
    from remige import Application as App

    assert "Nessun comando registrato." in _aiuto(App(), capsys, "--help")


def test_versione(app: Application, capsys: pytest.CaptureFixture[str]) -> None:
    from remige import __version__

    assert _aiuto(app, capsys, "--version") == f"Remige {__version__}\n"
    assert _aiuto(app, capsys, "-V") == f"Remige {__version__}\n"


def test_aiuto_di_un_comando(app: Application, capsys: pytest.CaptureFixture[str]) -> None:
    app.console.prog = "remige"
    uscita = _aiuto(app, capsys, "saluta", "--help")
    assert uscita.startswith("uso: remige saluta [-h] [--volte VOLTE] nome\n\nSaluta qualcuno\n")
    assert "argomenti:\n  nome" in uscita and "opzioni:\n  -h, --help" in uscita


def test_comando_sconosciuto_con_suggerimento(app: Application, capsys: pytest.CaptureFixture[str]) -> None:
    app.console.prog = "remige"
    assert app.console.run(["salutaa"]) == 2
    assert capsys.readouterr().err == (
        "Comando 'salutaa' sconosciuto.\nForse cercavi: saluta\nI comandi disponibili: remige --help\n"
    )
    assert app.console.run(["xyz"]) == 2
    assert "Forse cercavi" not in capsys.readouterr().err


def test_errori_di_argparse_in_italiano(app: Application, capsys: pytest.CaptureFixture[str]) -> None:
    app.console.prog = "remige"
    assert app.console.run(["saluta"]) == 2
    assert capsys.readouterr().err.endswith("remige saluta: errore: mancano gli argomenti: nome\n")
    assert app.console.run(["saluta", "Ada", "--volte", "x"]) == 2
    assert "l'opzione --volte: non è un numero intero: 'x'" in capsys.readouterr().err
    assert app.console.run(["saluta", "Ada", "in più"]) == 2
    assert "errore: argomenti non riconosciuti: in più" in capsys.readouterr().err


def test_il_nome_del_programma_da_argv(
    app: Application, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sys.argv", ["/usr/bin/mio-cli"])
    assert app.console.run(["xyz"]) == 2
    assert "I comandi disponibili: mio-cli --help" in capsys.readouterr().err


APP_PY = """
from remige import Application, Command, Config


class Ciao(Command):
    name = "ciao"

    def handle(self, args):
        print("ciao da {dove}")
        return 3


app = Application(config=Config({{}}))
app.console.add(Ciao)
"""

MIGRAZIONE = """
from remige.modules.database import Connection, Migration


class CreaUtenti(Migration):
    def up(self, db: Connection) -> None:
        db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY)")

    def down(self, db: Connection) -> None:
        db.execute("DROP TABLE users")
"""


@pytest.fixture
def progetto(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Una cartella di progetto vuota come cartella corrente; i suoi moduli vengono dimenticati dopo."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("REMIGE_APP", raising=False)
    monkeypatch.setattr(sys, "path", list(sys.path))
    prima = set(sys.modules)
    yield tmp_path
    for nome in set(sys.modules) - prima:
        if nome.split(".")[0] in ("app", "main", "bootstrap", "progetto"):
            del sys.modules[nome]


def test_trova_bootstrap_app(progetto: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (progetto / "bootstrap").mkdir()
    (progetto / "bootstrap" / "__init__.py").write_text("")
    (progetto / "bootstrap" / "app.py").write_text(APP_PY.format(dove="bootstrap"))
    assert main(["ciao"]) == 3
    assert capsys.readouterr().out == "ciao da bootstrap\n"


@pytest.mark.parametrize("file", ["app.py", "main.py"])
def test_trova_app_py_e_main_py(progetto: Path, capsys: pytest.CaptureFixture[str], file: str) -> None:
    (progetto / file).write_text(APP_PY.format(dove=file))
    assert main(["ciao"]) == 3
    assert capsys.readouterr().out == f"ciao da {file}\n"


@pytest.mark.parametrize("modo", ["--app", "--app=", "REMIGE_APP"])
def test_applicazione_indicata(
    progetto: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, modo: str
) -> None:
    (progetto / "progetto.py").write_text(APP_PY.format(dove="progetto").replace("app", "mia"))
    if modo == "--app":
        argv = ["--app", "progetto:mia", "ciao"]
    elif modo == "--app=":
        argv = ["--app=progetto:mia", "ciao"]
    else:
        monkeypatch.setenv("REMIGE_APP", "progetto:mia")
        argv = ["ciao"]
    assert main(argv) == 3
    assert capsys.readouterr().out == "ciao da progetto\n"


@pytest.mark.parametrize(
    ("target", "messaggio"),
    [("non_esiste:app", "non trovata"), ("progetto:altro", "non è un'Application")],
)
def test_applicazione_indicata_sbagliata(
    progetto: Path, capsys: pytest.CaptureFixture[str], target: str, messaggio: str
) -> None:
    (progetto / "progetto.py").write_text(APP_PY.format(dove="progetto"))
    assert main(["--app", target, "ciao"]) == 1
    assert messaggio in capsys.readouterr().err


def test_un_main_py_senza_application_viene_saltato(progetto: Path) -> None:
    (progetto / "main.py").write_text("app = 'non sono un Application'\n")
    with pytest.raises(ApplicationNotFound):
        load_app()


def test_errore_vero_nel_file_dell_app_non_viene_nascosto(progetto: Path) -> None:
    (progetto / "app.py").write_text("import modulo_che_non_esiste\n")
    with pytest.raises(ModuleNotFoundError, match="modulo_che_non_esiste"):
        load_app()


DB_APP_PY = """
from remige import Application, DatabaseProvider

app = Application(providers=[DatabaseProvider])
"""


def test_fuori_da_un_progetto_nessun_comando(progetto: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Senza un'applicazione remige non ne inventa una: anche con un .env, migrate non parte."""
    (progetto / ".env").write_text(f"DATABASE_URL=sqlite:///{progetto / 'db.sqlite3'}\n")
    assert main(["migrate"]) == 1
    errore = capsys.readouterr().err
    assert errore.startswith("Errore: Nessuna applicazione trovata in questa cartella")
    assert "bootstrap/app.py, app.py, main.py" in errore
    assert "remige new" in errore and "remige --app modulo:app" in errore
    assert not (progetto / "db.sqlite3").exists()


@pytest.mark.parametrize("argomenti", [[], ["--help"], ["-h"]])
def test_fuori_da_un_progetto_l_aiuto_mostra_solo_new(
    progetto: Path, capsys: pytest.CaptureFixture[str], argomenti: list[str]
) -> None:
    assert main(argomenti) == 0
    uscita = capsys.readouterr().out
    assert "new    Crea un progetto nuovo" in uscita
    assert "migrate" not in uscita


def test_fuori_da_un_progetto_la_versione(progetto: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--version"]) == 0
    assert remige.__version__ in capsys.readouterr().out


def test_con_un_app_che_attiva_il_database_migrate_funziona(
    progetto: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (progetto / ".env").write_text(f"DATABASE_URL=sqlite:///{progetto / 'db.sqlite3'}\n")
    (progetto / "app.py").write_text(DB_APP_PY)
    (progetto / "database" / "migrations").mkdir(parents=True)
    (progetto / "database" / "migrations" / "2026_01_01_000000_crea_utenti.py").write_text(MIGRAZIONE)
    assert any(isinstance(p, DatabaseProvider) for p in load_app().providers)
    assert main(["migrate"]) == 0
    assert "Eseguita: 2026_01_01_000000_crea_utenti" in capsys.readouterr().out
    assert main(["migrate:status"]) == 0
    assert "batch 1" in capsys.readouterr().out


def test_gli_errori_di_remige_sono_messaggi_senza_traceback(
    progetto: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (progetto / ".env").write_text("DATABASE_URL=mysql://db/app\n")  # nessun driver: ConfigError all'avvio
    (progetto / "app.py").write_text(DB_APP_PY)
    assert main(["migrate"]) == 1
    errore = capsys.readouterr().err
    assert errore.startswith("Errore: ") and "mysql" in errore


def test_help_mostra_il_nome_remige(progetto: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (progetto / "app.py").write_text(DB_APP_PY)
    assert main(["--help"]) == 0
    uscita = capsys.readouterr().out
    assert uscita.startswith("uso: remige <comando> [argomenti] [opzioni]\n")
    assert "--app MODULO:VARIABILE" in uscita  # solo per il comando remige
    assert "migrate:fresh" in uscita
    assert uscita.endswith("Aiuto su un comando: remige <comando> --help\n")


def test_python_m_remige(progetto: Path) -> None:
    (progetto / "app.py").write_text(DB_APP_PY)
    risultato = subprocess.run(
        [sys.executable, "-m", "remige", "--help"], capture_output=True, text=True, check=True, cwd=progetto
    )
    assert "make:migration" in risultato.stdout


def test_load_app_restituisce_un_application(progetto: Path) -> None:
    (progetto / "app.py").write_text(DB_APP_PY)
    assert isinstance(load_app(), Application)


APP_CON_RISORSE = """
import asyncio

from remige import Application, Command, Config


class Risorsa:
    def close(self) -> None:
        print("chiusa")


class RisorsaAsync:
    def __init__(self) -> None:
        self.loop = asyncio.get_running_loop()

    async def aclose(self) -> None:
        # nello stesso event loop in cui è stata creata, come un pool async del database
        print("chiusa async", asyncio.get_running_loop() is self.loop)


class Usa(Command):
    name = "usa"

    def __init__(self, risorsa: Risorsa) -> None:
        pass

    def handle(self, args):
        print("fatto")


class UsaAsync(Command):
    name = "usa-async"

    def __init__(self, app: Application) -> None:
        self.app = app

    async def handle(self, args):
        self.app.resolve(RisorsaAsync)  # creata dentro l'event loop del comando
        print("fatto")


class Rompe(Command):
    name = "rompe"

    def __init__(self, risorsa: Risorsa) -> None:
        pass

    def handle(self, args):
        raise RuntimeError("rotto")


app = Application(config=Config({}))
app.singleton(Risorsa)
app.singleton(RisorsaAsync)
app.console.add(Usa, UsaAsync, Rompe)
"""


def test_remige_chiude_i_servizi_alla_fine(progetto: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (progetto / "app.py").write_text(APP_CON_RISORSE)
    assert main(["usa"]) == 0
    assert capsys.readouterr().out == "fatto\nchiusa\n"


def test_remige_chiude_i_servizi_async_nel_loop_del_comando(
    progetto: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (progetto / "app.py").write_text(APP_CON_RISORSE)
    assert main(["usa-async"]) == 0
    assert capsys.readouterr().out == "fatto\nchiusa async True\n"


def test_remige_chiude_i_servizi_anche_dopo_un_errore(
    progetto: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (progetto / "app.py").write_text(APP_CON_RISORSE)
    assert main(["rompe"]) == 1
    assert capsys.readouterr().out.endswith("chiusa\n")


def test_un_comando_che_fallisce_scrive_nel_log_con_il_traceback(
    progetto: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (progetto / "app.py").write_text(APP_CON_RISORSE)
    with senza_configurazione():  # come fuori da pytest: scrive l'uscita di Remige
        assert main(["rompe"]) == 1
    uscita = capsys.readouterr()
    righe = uscita.out.splitlines()
    assert righe[0].endswith(" ERROR    remige: Comando rompe fallito: RuntimeError: rotto")
    assert righe[1] == "Traceback (most recent call last):"  # un errore qualunque: serve il punto
    assert righe[-1] == "chiusa"
    assert uscita.err == ""  # il log va già sul terminale: niente da aggiungere


APP_CHE_FALLISCE = """
from remige import Application, Command, Config
from remige.exceptions import ConfigError


class Configura(Command):
    name = "configura"

    def handle(self, args):
        raise ConfigError("Manca SERVIZIO_URL: aggiungilo al .env.")


app = Application(config=Config({{"LOG_FILE": {file!r}, "LOG_FORMAT": "%(levelname)s %(message)s"}}))
app.console.add(Configura)
"""


def test_con_log_file_il_terminale_dice_dove_guardare(
    progetto: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file = progetto / "app.log"
    (progetto / "app.py").write_text(APP_CHE_FALLISCE.format(file=str(file)))
    try:
        with senza_configurazione():
            assert main(["configura"]) == 1
    finally:
        configure_logging(Config({}))  # il log torna sullo standard output, per gli altri test
    assert capsys.readouterr() == ("", f"Comando fallito: i dettagli sono nel log ({file}).\n")
    # un errore di Remige spiega già cosa fare: niente traceback
    assert file.read_text() == "ERROR Comando configura fallito: Manca SERVIZIO_URL: aggiungilo al .env.\n"


APP_CON_CANALI = """
from remige import Application, Command, Config


class Rompe(Command):
    name = "rompe"

    def handle(self, args):
        raise RuntimeError("rotto")


app = Application(config=Config({{"LOG_CHANNELS": {canali!r}, "LOG_FILE": "logs/app.log"}}))
app.console.add(Rompe)
"""


def test_con_daily_il_terminale_dice_il_file_di_oggi(
    progetto: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (progetto / "app.py").write_text(APP_CON_CANALI.format(canali="daily"))
    try:
        with senza_configurazione():
            assert main(["rompe"]) == 1
    finally:
        configure_logging(Config({}))
    oggi = f"logs/app-{date.today().isoformat()}.log"
    assert capsys.readouterr() == ("", f"Comando fallito: i dettagli sono nel log ({oggi}).\n")
    assert "Comando rompe fallito: RuntimeError: rotto" in (progetto / oggi).read_text()


def test_con_il_log_spento_l_errore_va_sullo_standard_error(
    progetto: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (progetto / "app.py").write_text(APP_CON_CANALI.format(canali="null"))
    with senza_configurazione():
        assert main(["rompe"]) == 1
    # nessun canale scrive la riga: il messaggio non va perso
    assert capsys.readouterr() == ("", "Comando fallito: RuntimeError: rotto\n")


def test_con_il_tuo_logging_il_terminale_dice_di_guardare_il_log(
    progetto: Path, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    (progetto / "app.py").write_text(APP_CON_RISORSE)  # pytest ha configurato il logger radice
    assert main(["rompe"]) == 1
    assert capsys.readouterr().err == "Comando fallito: i dettagli sono nel log.\n"
    [record] = [r for r in caplog.records if r.levelname == "ERROR"]
    assert record.getMessage() == "Comando rompe fallito: RuntimeError: rotto" and record.exc_info
    assert record.__dict__["event.name"] == "remige.command.failed"
    assert record.__dict__["remige.command.name"] == "rompe"


def test_ctrl_c_in_un_comando_non_e_un_errore(progetto: Path) -> None:
    (progetto / "app.py").write_text(
        "from remige import Application, Command, Config\n"
        "class Ferma(Command):\n"
        "    name = 'ferma'\n"
        "    def handle(self, args):\n"
        "        raise KeyboardInterrupt\n"
        "app = Application(config=Config({}))\n"
        "app.console.add(Ferma)\n"
    )
    with pytest.raises(KeyboardInterrupt):
        main(["ferma"])


def test_console_run_non_chiude_niente(progetto: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """``app.console.run`` (es. nei test) lascia i servizi aperti: li chiude solo il comando ``remige``."""
    (progetto / "app.py").write_text(APP_CON_RISORSE)
    from remige.console import load_app

    app = load_app()
    assert app.console.run(["usa"]) == 0
    assert app.console.run(["usa-async"]) == 0
    assert capsys.readouterr().out == "fatto\nfatto\n"
