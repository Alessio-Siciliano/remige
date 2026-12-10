"""Test dei ServiceProvider: prima register() di tutti, poi boot() di tutti."""

from __future__ import annotations

import argparse
from collections.abc import Iterator

import pytest

from remige import Application, Command, ServiceProvider


class Configurazione:
    def __init__(self) -> None:
        self.nome = "app"


class Eventi:
    """Registra l'ordine delle fasi dei provider."""

    righe: list[str] = []


class VersioneCommand(Command):
    name = "versione"

    def handle(self, args: argparse.Namespace) -> int:
        return 0


class ConfigProvider(ServiceProvider):
    def register(self) -> None:
        Eventi.righe.append("config.register")
        self.app.singleton(Configurazione)

    def boot(self) -> None:
        Eventi.righe.append("config.boot")


class ConsoleProvider(ServiceProvider):
    def register(self) -> None:
        Eventi.righe.append("console.register")

    def boot(self) -> None:
        # In boot() i servizi degli altri provider sono già registrati.
        Eventi.righe.append(f"console.boot:{self.app.resolve(Configurazione).nome}")
        self.app.console.add(VersioneCommand)


@pytest.fixture(autouse=True)
def _azzera_eventi() -> Iterator[None]:
    """Ogni test parte con il registro delle fasi vuoto."""
    Eventi.righe = []
    yield


def test_tutti_i_register_prima_di_tutti_i_boot() -> None:
    Application(providers=[ConsoleProvider, ConfigProvider])
    assert Eventi.righe == ["console.register", "config.register", "console.boot:app", "config.boot"]


def test_provider_aggiunto_dopo_l_avvio_fa_subito_boot() -> None:
    app = Application(providers=[ConfigProvider])
    app.register_provider(ConsoleProvider)
    assert Eventi.righe[-2:] == ["console.register", "console.boot:app"]
    assert "versione" in app.console.commands


def test_i_provider_sono_accessibili_dall_application() -> None:
    app = Application(providers=[ConfigProvider])
    assert isinstance(app.providers[0], ConfigProvider)


def test_boot_chiamato_due_volte_non_ripete_i_provider() -> None:
    app = Application(providers=[ConfigProvider])
    app.boot()
    app.boot()
    assert Eventi.righe.count("config.boot") == 1
