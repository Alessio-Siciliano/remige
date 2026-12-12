from __future__ import annotations

import pytest

from remige import DEFAULT_PROVIDERS, Application, Config
from remige.exceptions import ConfigError
from remige.modules.security import Encrypter, Hasher, SecurityProvider, Signer


def app(**valori: str) -> Application:
    return Application(providers=[SecurityProvider], config=Config(valori))


def test_nei_provider_di_default() -> None:
    assert SecurityProvider in DEFAULT_PROVIDERS


def test_servizi_singleton() -> None:
    a = app(APP_KEY="k" * 40, HASH_SCRYPT_N="1024")
    assert a.resolve(Hasher) is a.resolve(Hasher)
    assert a.resolve(Hasher).n == 1024
    signer = a.resolve(Signer)
    assert signer is a.resolve(Signer)
    assert signer.unsign(signer.sign("x", purpose="p"), purpose="p") == "x"
    encrypter = a.resolve(Encrypter)
    assert encrypter.decrypt(encrypter.encrypt("x")) == "x"
    assert "key:generate" in a.console.commands


def test_senza_chiave_si_avvia_ma_signer_la_chiede() -> None:
    a = app()
    assert a.resolve(Hasher).n == 16384
    with pytest.raises(ConfigError, match="Manca APP_KEY"):
        a.resolve(Signer)


def test_una_chiave_corta_ferma_l_avvio() -> None:
    with pytest.raises(ConfigError, match="APP_KEY è troppo corta"):
        app(APP_KEY="corta")


def test_un_costo_sbagliato_ferma_l_avvio() -> None:
    with pytest.raises(ConfigError, match="HASH_SCRYPT_N"):
        app(HASH_SCRYPT_N="1000")
