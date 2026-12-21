"""SecurityProvider: the services as singletons, and the settings checked at startup."""

from __future__ import annotations

import pytest

from remige import Application, Config
from remige.exceptions import ConfigError
from remige.modules.security import Encrypter, Hasher, SecurityProvider, Signer


def app(**values: str) -> Application:
    return Application(providers=[SecurityProvider], config=Config(values))


def test_singleton_services() -> None:
    a = app(APP_KEY="the-k-key-for-tests-0123456789-abcdef", HASH_SCRYPT_N="1024")
    assert a.resolve(Hasher) is a.resolve(Hasher)
    assert a.resolve(Hasher).n == 1024
    signer = a.resolve(Signer)
    assert signer is a.resolve(Signer)
    assert signer.unsign(signer.sign("x", purpose="p"), purpose="p") == "x"
    encrypter = a.resolve(Encrypter)
    assert encrypter.decrypt(encrypter.encrypt("x")) == "x"
    assert "key:generate" in a.console.commands


def test_without_key_it_starts_but_signer_asks_for_it() -> None:
    a = app()
    assert a.resolve(Hasher).n == 16384
    with pytest.raises(ConfigError, match="APP_KEY is missing"):
        a.resolve(Signer)


def test_a_short_key_stops_the_startup() -> None:
    with pytest.raises(ConfigError, match="APP_KEY is too short"):
        app(APP_KEY="short")


def test_a_wrong_cost_stops_the_startup() -> None:
    with pytest.raises(ConfigError, match="HASH_SCRYPT_N"):
        app(HASH_SCRYPT_N="1000")


def test_old_keys_without_the_current_one_stop_the_startup() -> None:
    with pytest.raises(ConfigError) as exc_info:
        app(APP_PREVIOUS_KEYS="the-v-key-for-tests-0123456789-abcdef")
    assert str(exc_info.value) == (
        "APP_PREVIOUS_KEYS is set but APP_KEY is missing: the old keys are only for reading, "
        "signing and encrypting need the current one. Put it back in APP_KEY, or create one with "
        "remige key:generate."
    )


def test_a_short_old_key_stops_the_startup() -> None:
    with pytest.raises(ConfigError, match="APP_PREVIOUS_KEYS is too short"):
        app(APP_KEY="the-k-key-for-tests-0123456789-abcdef", APP_PREVIOUS_KEYS="short")
