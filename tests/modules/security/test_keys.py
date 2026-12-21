"""Keys: APP_KEY, APP_PREVIOUS_KEYS, HKDF and the URL-safe base64."""

from __future__ import annotations

import pytest

from remige import Application, CacheProvider, Config, DatabaseProvider, QueueProvider
from remige.exceptions import ConfigError
from remige.modules.security import Keys
from remige.modules.security.keys import b64, hkdf, keys_from_config, unb64


def test_from_the_settings() -> None:
    keys = keys_from_config(
        Config({"APP_KEY": " " + "k" * 40 + " ", "APP_PREVIOUS_KEYS": "a" * 32 + ", ," + "b" * 32})
    )
    assert keys.current == "k" * 40
    assert keys.previous == ("a" * 32, "b" * 32)
    assert keys.all == ("k" * 40, "a" * 32, "b" * 32)


@pytest.mark.parametrize("values", [{}, {"APP_KEY": ""}, {"APP_KEY": "   "}])
def test_missing(values: dict[str, str]) -> None:
    with pytest.raises(ConfigError) as exc_info:
        keys_from_config(Config(values))
    assert str(exc_info.value) == (
        "APP_KEY is missing, the key for signing and encrypting: create it with remige key:generate "
        "(or set it in the environment variables)."
    )


@pytest.mark.parametrize(
    ("setting", "why"),
    [
        (
            "QUEUE_DRIVER",
            "QUEUE_DRIVER=database signs the jobs it saves with APP_KEY. APP_KEY is missing",
        ),
        (
            "CACHE_DRIVER",
            "CACHE_DRIVER=database signs the values it saves with APP_KEY. APP_KEY is missing",
        ),
    ],
)
def test_the_database_drivers_need_app_key(setting: str, why: str) -> None:
    config = Config({"DATABASE_URL": "sqlite:///:memory:", setting: "database"})
    with pytest.raises(ConfigError, match=why):  # at startup, not at the first job or value
        Application(providers=[DatabaseProvider, QueueProvider, CacheProvider], config=config)


def test_too_short() -> None:
    with pytest.raises(
        ConfigError,
        match="APP_KEY is too short: it needs at least 32 characters. Create one with remige key:generate.",
    ):
        Keys("short")
    with pytest.raises(ConfigError, match="APP_PREVIOUS_KEYS is too short"):
        Keys("k" * 32, previous=("short",))


def test_hkdf_rfc5869() -> None:
    """Test case 3 of RFC 5869 (without salt)."""
    key = hkdf(bytes([0x0B] * 22), b"", 42)
    assert key.hex() == (
        "8da4e775a563c18f715f802a063c5a31b8a11f5c5ee1879ec3454e5f3c738d2d9d201395faa4b61a96c8"
    )


def test_base64_for_urls() -> None:
    assert b64(b"\xfb\xff") == "-_8"
    assert unb64("-_8") == b"\xfb\xff"
