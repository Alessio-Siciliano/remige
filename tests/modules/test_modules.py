"""Test dei moduli inclusi: attivazione con i provider, messaggi per i moduli spenti, caricamento pigro."""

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

TUTTI = [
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


def test_i_provider_attivano_i_moduli() -> None:
    config = Config(
        {
            "DATABASE_URL": "sqlite:///:memory:",
            "STORAGE_DRIVER": "memory",
            "LOG_NAME": "t",
            "APP_KEY": "k" * 40,
        }
    )
    app = Application(providers=TUTTI, config=config)

    with app.scope():
        assert app.resolve(Connection).fetch_value("SELECT 1") == 1
    assert isinstance(app.resolve(Mailer).transport, LogTransport)
    assert isinstance(app.resolve(Storage), MemoryStorage)
    assert app.resolve(ZipArchiver).storage is app.resolve(Storage)
    assert isinstance(app.resolve(Cache), MemoryCache)
    assert app.resolve(logging.Logger).name == "t"
    assert "cache:clear" in app.console.commands


def test_senza_provider_nessun_modulo_e_nessun_comando() -> None:
    app = Application(config=Config({}))
    assert app.console.commands == {}
    assert all(not _activation.is_active(app, modulo) for modulo in _activation.MODULES.values())


def servizi() -> list[tuple[str, str]]:
    return [
        (modulo.name, servizio) for modulo in _activation.MODULES.values() for servizio in modulo.services
    ]


@pytest.mark.parametrize(("modulo", "servizio"), servizi(), ids=lambda valore: str(valore))
def test_un_servizio_di_un_modulo_spento_dice_cosa_aggiungere(modulo: str, servizio: str) -> None:
    percorso, _, nome = servizio.rpartition(".")
    classe = getattr(importlib.import_module(percorso), nome)  # il registro è giusto
    provider = _activation.MODULES[modulo].provider
    with pytest.raises(ServiceNotRegisteredError) as errore:
        Application(config=Config({})).resolve(classe)
    messaggio = str(errore.value)
    assert messaggio.startswith(f"È stato chiesto '{nome}', ma il modulo {modulo} non è attivo.")
    assert (
        f"aggiungi {provider} ai provider dell'applicazione, in tests/modules/test_modules.py:" in messaggio
    )
    assert f"from remige import {provider}" in messaggio
    assert f"        {provider},\n" in messaggio
    assert messaggio.endswith(f"Guida: {_activation.MODULES[modulo].url}")
    assert getattr(remige, provider) is getattr(remige.modules, provider)


def test_ogni_provider_ha_il_suo_modulo() -> None:
    # LogProvider resta solo per i progetti che lo elencano: il log è sempre acceso
    providers = set(remige.modules.__all__) - {"LogProvider"}
    assert {modulo.provider for modulo in _activation.MODULES.values()} == providers


class Cambi:
    def __init__(self, cache: Cache) -> None:
        self.cache = cache


class CambiFacoltativi:
    def __init__(self, cache: Cache | None, log: logging.Logger | None = None) -> None:
        self.cache = cache
        self.log = log


def test_chi_lo_chiede_nel_costruttore() -> None:
    with pytest.raises(
        ServiceNotRegisteredError, match="^'Cache' è richiesto da 'Cambi', ma il modulo cache"
    ):
        Application(config=Config({})).resolve(Cambi)


def test_un_parametro_facoltativo_resta_vuoto() -> None:
    cambi = Application(config=Config({})).resolve(CambiFacoltativi)
    assert cambi.cache is None
    assert isinstance(cambi.log, logging.Logger)  # il log invece c'è sempre


def test_il_file_dell_applicazione(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert Application(config=Config({})).defined_in == "tests/modules/test_modules.py"
    monkeypatch.chdir(tmp_path)  # il file non sta nella cartella corrente: il percorso intero
    assert Application(config=Config({})).defined_in == __file__
    globali: dict[str, object] = {"Application": Application, "Config": Config}
    exec(compile("app = Application(config=Config({}))", "<string>", "exec"), globali)
    app = globali["app"]
    assert isinstance(app, Application) and app.defined_in is None
    assert "ai provider dell'applicazione:\n" in _activation.inactive(app, "cache")


def test_il_file_su_un_altro_disco(monkeypatch: pytest.MonkeyPatch) -> None:
    def altro_disco(path: str, start: str | None = None) -> str:
        raise ValueError("path is on mount 'D:', start on mount 'C:'")  # come os.path.relpath su Windows

    monkeypatch.setattr("remige.application.os.path.relpath", altro_disco)
    assert Application(config=Config({})).defined_in == __file__


class ConAttivita(ServiceProvider):
    def schedule(self, schedule: Schedule) -> None:
        schedule.call(lambda: None).daily()


class ConListener(ServiceProvider):
    listen = {str: [print]}


class SenzaListener(ServiceProvider):
    listen: dict[type, list[object]] = {}


class ConControlli(ServiceProvider):
    def health(self, health: Health) -> None:
        health.check("x", lambda: Result.ok())


@pytest.mark.parametrize(
    ("provider", "modulo", "inizio"),
    [
        (ConAttivita, ScheduleProvider, "ConAttivita ha schedule(), ma il modulo scheduler non è attivo."),
        (
            ConListener,
            EventsProvider,
            "ConListener ha il dizionario listen, ma il modulo eventi non è attivo.",
        ),
        (ConControlli, HealthProvider, "ConControlli ha health(), ma il modulo salute non è attivo."),
    ],
)
def test_un_provider_che_usa_un_modulo_spento(
    provider: type[ServiceProvider], modulo: type[ServiceProvider], inizio: str
) -> None:
    with pytest.raises(ConfigError) as errore:
        Application(providers=[provider], config=Config({}))
    assert str(errore.value).startswith(inizio)
    assert f"aggiungi {modulo.__name__} ai provider" in str(errore.value)
    Application(providers=[provider, modulo], config=Config({}))  # con il modulo va bene
    app = Application(config=Config({}))
    with pytest.raises(ConfigError, match=inizio.split(",")[0]):
        app.register_provider(provider)  # anche aggiunto dopo l'avvio


def test_un_dizionario_listen_vuoto_non_chiede_niente() -> None:
    Application(providers=[SenzaListener], config=Config({}))


def test_una_sottoclasse_del_provider_attiva_il_modulo() -> None:
    class MioScheduler(ScheduleProvider):
        pass

    Application(providers=[ConAttivita, MioScheduler], config=Config({}))


def test_i_moduli_si_caricano_solo_quando_servono() -> None:
    # in un processo nuovo: in questo i moduli sono già stati importati da altri test
    codice = (
        "import sys, remige\n"
        "pesanti = ('remige.modules.mail', 'remige.modules.database', 'smtplib', 'sqlite3', 'asyncio')\n"
        "print(sorted(m for m in pesanti if m in sys.modules))\n"
        "from remige import MailProvider\n"
        "print('remige.modules.mail' in sys.modules, 'remige.modules.database' in sys.modules)\n"
    )
    uscita = subprocess.run(
        [sys.executable, "-c", codice], capture_output=True, text=True, check=True
    ).stdout.splitlines()
    assert uscita == ["[]", "True False"]


@pytest.mark.parametrize("modulo", [remige, remige.modules], ids=lambda modulo: modulo.__name__)
def test_nome_inesistente(modulo: ModuleType) -> None:
    with pytest.raises(AttributeError):
        _ = modulo.NonEsiste


def test_dir_elenca_i_nomi_caricati_su_richiesta() -> None:
    assert "CacheProvider" in dir(remige)
    assert "DEFAULT_PROVIDERS" not in dir(remige)
    assert "MailProvider" in dir(remige.modules)
