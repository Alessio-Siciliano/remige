from __future__ import annotations

import pytest

from remige import Config
from remige.exceptions import ConfigError
from remige.modules.security import Keys
from remige.modules.security.keys import b64, hkdf, keys_from_config, unb64


def test_dalle_impostazioni() -> None:
    keys = keys_from_config(
        Config({"APP_KEY": " " + "k" * 40 + " ", "APP_PREVIOUS_KEYS": "a" * 32 + ", ," + "b" * 32})
    )
    assert keys.current == "k" * 40
    assert keys.previous == ("a" * 32, "b" * 32)
    assert keys.all == ("k" * 40, "a" * 32, "b" * 32)


@pytest.mark.parametrize("valori", [{}, {"APP_KEY": ""}, {"APP_KEY": "   "}])
def test_manca(valori: dict[str, str]) -> None:
    with pytest.raises(
        ConfigError, match="Manca APP_KEY, la chiave per firmare e cifrare: creala con remige key:generate"
    ):
        keys_from_config(Config(valori))


def test_troppo_corta() -> None:
    with pytest.raises(ConfigError, match="APP_KEY è troppo corta: servono almeno 32 caratteri"):
        Keys("corta")
    with pytest.raises(ConfigError, match="APP_PREVIOUS_KEYS è troppo corta"):
        Keys("k" * 32, previous=("corta",))


def test_hkdf_rfc5869() -> None:
    """Il caso di prova 3 della RFC 5869 (senza sale)."""
    chiave = hkdf(bytes([0x0B] * 22), b"", 42)
    assert chiave.hex() == (
        "8da4e775a563c18f715f802a063c5a31b8a11f5c5ee1879ec3454e5f3c738d2d9d201395faa4b61a96c8"
    )


def test_base64_per_url() -> None:
    assert b64(b"\xfb\xff") == "-_8"
    assert unb64("-_8") == b"\xfb\xff"
