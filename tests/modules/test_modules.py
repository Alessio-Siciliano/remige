"""Tests of the included modules: activation by providers, messages for modules that are off, lazy loading."""

from __future__ import annotations

import importlib
import logging
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

import remige
import remige.modules
from remige import (
    Application,
    CacheProvider,
    Config,
    ConfigError,
    DatabaseProvider,
    EventsProvider,
    HealthProvider,
    LogProvider,
    MailProvider,
    QueueProvider,
    ScheduleProvider,
    SecurityProvider,
    ServiceNotRegisteredError,
    ServiceProvider,
    StorageProvider,
)
from remige.modules import _activation
from remige.modules.archive import ZipArchiver
from remige.modules.cache import Cache, MemoryCache
from remige.modules.database import Connection
from remige.modules.health import Health, Result
from remige.modules.mail import LogTransport, Mailer
from remige.modules.schedule import Schedule
from remige.modules.storage import MemoryStorage, Storage

ALL_PROVIDERS = [
    DatabaseProvider,
    MailProvider,
    StorageProvider,
    CacheProvider,
    LogProvider,
    EventsProvider,
    QueueProvider,
    ScheduleProvider,
    SecurityProvider,
    HealthProvider,
]


def test_providers_turn_on_the_modules() -> None:
    config = Config(
        {
            "DATABASE_URL": "sqlite:///:memory:",
            "STORAGE_DRIVER": "memory",
            "LOG_NAME": "t",
            "APP_KEY": "k" * 40,
        }
    )
    app = Application(providers=ALL_PROVIDERS, config=config)

    with app.scope():
        assert app.resolve(Connection).fetch_value("SELECT 1") == 1
    assert isinstance(app.resolve(Mailer).transport, LogTransport)
    assert isinstance(app.resolve(Storage), MemoryStorage)
    assert app.resolve(ZipArchiver).storage is app.resolve(Storage)
    assert isinstance(app.resolve(Cache), MemoryCache)
    assert app.resolve(logging.Logger).name == "t"
    assert "cache:clear" in app.console.commands


def test_without_providers_no_module_and_no_command() -> None:
    app = Application(config=Config({}))
    assert app.console.commands == {}
    assert all(not _activation.is_active(app, module) for module in _activation.MODULES.values())


def services() -> list[tuple[str, str]]:
    return [(module.name, service) for module in _activation.MODULES.values() for service in module.services]


@pytest.mark.parametrize(("module", "service"), services(), ids=lambda value: str(value))
def test_a_service_of_a_module_that_is_off_says_what_to_add(module: str, service: str) -> None:
    path, _, name = service.rpartition(".")
    cls = getattr(importlib.import_module(path), name)  # the registry is right
    provider = _activation.MODULES[module].provider
    with pytest.raises(ServiceNotRegisteredError) as error:
        Application(config=Config({})).resolve(cls)
    message = str(error.value)
    assert message.startswith(f"'{name}' was requested, but the {module} module is not active.")
    assert f"add {provider} to the application's providers, in tests/modules/test_modules.py:" in message
    assert f"from remige import {provider}" in message
    assert f"        {provider},\n" in message
    assert message.endswith(f"Guide: {_activation.MODULES[module].url}")
    assert getattr(remige, provider) is getattr(remige.modules, provider)


def test_every_provider_has_its_module() -> None:
    # LogProvider stays only for projects that list it: the log is always on
    providers = set(remige.modules.__all__) - {"LogProvider"}
    assert {module.provider for module in _activation.MODULES.values()} == providers


class Rates:
    def __init__(self, cache: Cache) -> None:
        self.cache = cache


class OptionalRates:
    def __init__(self, cache: Cache | None, log: logging.Logger | None = None) -> None:
        self.cache = cache
        self.log = log


def test_who_asks_for_it_in_the_constructor() -> None:
    with pytest.raises(
        ServiceNotRegisteredError, match="^'Cache' is required by 'Rates', but the cache module"
    ):
        Application(config=Config({})).resolve(Rates)


def test_an_optional_parameter_stays_empty() -> None:
    rates = Application(config=Config({})).resolve(OptionalRates)
    assert rates.cache is None
    assert isinstance(rates.log, logging.Logger)  # the log instead is always there


def test_the_application_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert Application(config=Config({})).defined_in == "tests/modules/test_modules.py"
    monkeypatch.chdir(tmp_path)  # the file isn't in the current folder: the full path
    assert Application(config=Config({})).defined_in == __file__
    namespace: dict[str, object] = {"Application": Application, "Config": Config}
    exec(compile("app = Application(config=Config({}))", "<string>", "exec"), namespace)
    app = namespace["app"]
    assert isinstance(app, Application) and app.defined_in is None
    assert "to the application's providers:\n" in _activation.inactive(app, "cache")


def test_the_file_on_another_drive(monkeypatch: pytest.MonkeyPatch) -> None:
    def other_drive(path: str, start: str | None = None) -> str:
        raise ValueError("path is on mount 'D:', start on mount 'C:'")  # like os.path.relpath on Windows

    monkeypatch.setattr("remige.application.os.path.relpath", other_drive)
    assert Application(config=Config({})).defined_in == __file__


class WithTasks(ServiceProvider):
    def schedule(self, schedule: Schedule) -> None:
        schedule.call(lambda: None).daily()


class WithListener(ServiceProvider):
    listen = {str: [print]}


class WithoutListener(ServiceProvider):
    listen: dict[type, list[object]] = {}


class WithChecks(ServiceProvider):
    def health(self, health: Health) -> None:
        health.check("x", lambda: Result.ok())


@pytest.mark.parametrize(
    ("provider", "module", "start"),
    [
        (WithTasks, ScheduleProvider, "WithTasks has schedule(), but the scheduler module is not active."),
        (
            WithListener,
            EventsProvider,
            "WithListener has a listen dictionary, but the events module is not active.",
        ),
        (WithChecks, HealthProvider, "WithChecks has health(), but the health module is not active."),
    ],
)
def test_a_provider_that_uses_a_module_that_is_off(
    provider: type[ServiceProvider], module: type[ServiceProvider], start: str
) -> None:
    with pytest.raises(ConfigError) as error:
        Application(providers=[provider], config=Config({}))
    assert str(error.value).startswith(start)
    assert f"add {module.__name__} to the application's providers" in str(error.value)
    Application(providers=[provider, module], config=Config({}))  # with the module it's fine
    app = Application(config=Config({}))
    with pytest.raises(ConfigError, match=start.split(",")[0]):
        app.register_provider(provider)  # also when added after startup


def test_an_empty_listen_dictionary_asks_for_nothing() -> None:
    Application(providers=[WithoutListener], config=Config({}))


def test_a_subclass_of_the_provider_turns_the_module_on() -> None:
    class MyScheduler(ScheduleProvider):
        pass

    Application(providers=[WithTasks, MyScheduler], config=Config({}))


def test_modules_load_only_when_needed() -> None:
    # in a new process: in this one other tests have already imported the modules
    code = (
        "import sys, remige\n"
        "heavy = ('remige.modules.mail', 'remige.modules.database', 'smtplib', 'sqlite3', 'asyncio')\n"
        "print(sorted(m for m in heavy if m in sys.modules))\n"
        "from remige import MailProvider\n"
        "print('remige.modules.mail' in sys.modules, 'remige.modules.database' in sys.modules)\n"
    )
    output = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout.splitlines()
    assert output == ["[]", "True False"]


@pytest.mark.parametrize("module", [remige, remige.modules], ids=lambda module: module.__name__)
def test_missing_name(module: ModuleType) -> None:
    with pytest.raises(AttributeError):
        _ = module.DoesNotExist


def test_dir_lists_the_names_loaded_on_demand() -> None:
    assert "CacheProvider" in dir(remige)
    assert "DEFAULT_PROVIDERS" not in dir(remige)
    assert "MailProvider" in dir(remige.modules)
