"""Tests for ServiceProviders: first register() of all of them, then boot() of all of them."""

from __future__ import annotations

import argparse
from collections.abc import Iterator

import pytest

from remige import Application, Command, ServiceProvider


class Settings:
    def __init__(self) -> None:
        self.name = "app"


class Phases:
    """Records the order of the provider phases."""

    lines: list[str] = []


class VersionCommand(Command):
    name = "version"

    def handle(self, args: argparse.Namespace) -> int:
        return 0


class ConfigProvider(ServiceProvider):
    def register(self) -> None:
        Phases.lines.append("config.register")
        self.app.singleton(Settings)

    def boot(self) -> None:
        Phases.lines.append("config.boot")


class ConsoleProvider(ServiceProvider):
    def register(self) -> None:
        Phases.lines.append("console.register")

    def boot(self) -> None:
        # In boot() the other providers' services are already registered.
        Phases.lines.append(f"console.boot:{self.app.resolve(Settings).name}")
        self.app.console.add(VersionCommand)


@pytest.fixture(autouse=True)
def _reset_phases() -> Iterator[None]:
    """Every test starts with an empty record of the phases."""
    Phases.lines = []
    yield


def test_every_register_runs_before_any_boot() -> None:
    Application(providers=[ConsoleProvider, ConfigProvider])
    assert Phases.lines == ["console.register", "config.register", "console.boot:app", "config.boot"]


def test_provider_added_after_boot_boots_right_away() -> None:
    app = Application(providers=[ConfigProvider])
    app.register_provider(ConsoleProvider)
    assert Phases.lines[-2:] == ["console.register", "console.boot:app"]
    assert "version" in app.console.commands


def test_providers_are_accessible_from_the_application() -> None:
    app = Application(providers=[ConfigProvider])
    assert isinstance(app.providers[0], ConfigProvider)


def test_calling_boot_twice_does_not_repeat_the_providers() -> None:
    app = Application(providers=[ConfigProvider])
    app.boot()
    app.boot()
    assert Phases.lines.count("config.boot") == 1
