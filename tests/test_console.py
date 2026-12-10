"""Test della CLI a classi: comandi con argparse, DI nel costruttore, esecuzione in uno scope."""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Callable

import pytest

from remige import Application, Command

from .helpers import FakeResource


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
