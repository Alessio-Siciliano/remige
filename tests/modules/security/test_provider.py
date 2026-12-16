from __future__ import annotations

import pytest

from remige import Application, Config
from remige.exceptions import ConfigError
from remige.modules.security import Encrypter, Hasher, SecurityProvider, Signer


def app(**valori: str) -> Application:
    return Application(providers=[SecurityProvider], config=Config(valori))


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


def test_chiavi_vecchie_senza_quella_attuale_fermano_l_avvio() -> None:
    with pytest.raises(ConfigError) as errore:
        app(APP_PREVIOUS_KEYS="v" * 40)
    assert str(errore.value) == (
        "C'è APP_PREVIOUS_KEYS ma manca APP_KEY: le chiavi vecchie servono solo a leggere, per "
        "firmare e cifrare serve quella attuale. Rimettila in APP_KEY, o creane una con "
        "remige key:generate."
    )


def test_una_chiave_vecchia_corta_ferma_l_avvio() -> None:
    with pytest.raises(ConfigError, match="APP_PREVIOUS_KEYS è troppo corta"):
        app(APP_KEY="k" * 40, APP_PREVIOUS_KEYS="corta")
