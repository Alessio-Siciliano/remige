"""Test dei moduli inclusi: DEFAULT_PROVIDERS, caricamento pigro e attributi sconosciuti."""

from __future__ import annotations

import logging
import subprocess
import sys
from types import ModuleType

import pytest

import remige
import remige.modules
from remige import DEFAULT_PROVIDERS, Application, Config
from remige.modules.archive import ZipArchiver
from remige.modules.cache import Cache
from remige.modules.database import Connection
from remige.modules.mail import LogMailer, Mailer
from remige.modules.storage import MemoryStorage, Storage


def test_default_providers_attivano_tutti_i_moduli() -> None:
    config = Config({"DATABASE_URL": "sqlite:///:memory:", "STORAGE_DRIVER": "memory", "LOG_NAME": "t"})
    app = Application(providers=DEFAULT_PROVIDERS, config=config)

    with app.scope():
        assert app.resolve(Connection).fetch_value("SELECT 1") == 1
    assert isinstance(app.resolve(Mailer), LogMailer)
    assert isinstance(app.resolve(Storage), MemoryStorage)
    assert app.resolve(ZipArchiver).storage is app.resolve(Storage)
    assert isinstance(app.resolve(Cache), Cache)
    assert app.resolve(logging.Logger).name == "t"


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
    assert "DEFAULT_PROVIDERS" in dir(remige)
    assert "MailProvider" in dir(remige.modules)
