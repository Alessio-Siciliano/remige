"""Keys: APP_KEY, APP_PREVIOUS_KEYS, HKDF and the URL-safe base64."""

from __future__ import annotations

import pytest

from remige import Application, CacheProvider, Config, DatabaseProvider, QueueProvider
from remige.exceptions import ConfigError
from remige.modules.security import Keys
from remige.modules.security.keys import b64, hkdf, keys_from_config, unb64


def test_from_the_settings() -> None:
    current, old_a, old_b = (
        "the-k-key-for-tests-0123456789-abcdef",
        "the-old-key-a-0123456789-abcdefgh",
        "the-old-key-b-0123456789-abcdefgh",
    )
    keys = keys_from_config(Config({"APP_KEY": f" {current} ", "APP_PREVIOUS_KEYS": f"{old_a}, ,{old_b}"}))
    assert keys.current == current
    assert keys.previous == (old_a, old_b)
    assert keys.all == (current, old_a, old_b)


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
        Keys("the-k-key-for-tests-0123456789-abc", previous=("short",))


@pytest.mark.parametrize("key", ["a" * 32, "abab" * 8, "012345678" * 4])
def test_too_simple(key: str) -> None:
    # long enough, but one character, a pair, nine digits: not a secret
    with pytest.raises(ConfigError, match="APP_KEY is too simple: it needs at least 10 different characters"):
        Keys(key)
    with pytest.raises(ConfigError, match="APP_PREVIOUS_KEYS is too simple"):
        Keys("the-k-key-for-tests-0123456789-abc", previous=(key,))


def test_the_keys_of_key_generate_are_never_too_simple() -> None:
    from remige.modules.security.commands import generate_key

    for _ in range(1000):
        Keys(generate_key())


def test_repr_hides_the_keys() -> None:
    # a repr ends up in logs, error reports and tracebacks with the local variables
    keys = Keys("the-k-key-for-tests-0123456789-abc", previous=("the-old-key-a-0123456789-abcdefgh",))
    assert repr(keys) == str(keys) == "Keys(1 previous)"
    assert "key" not in repr({"keys": keys}).replace("'keys'", "")


def test_hkdf_rfc5869() -> None:
    """Test case 3 of RFC 5869 (without salt)."""
    key = hkdf(bytes([0x0B] * 22), b"", 42)
    assert key.hex() == (
        "8da4e775a563c18f715f802a063c5a31b8a11f5c5ee1879ec3454e5f3c738d2d9d201395faa4b61a96c8"
    )


def test_base64_for_urls() -> None:
    assert b64(b"\xfb\xff") == "-_8"
    assert unb64("-_8") == b"\xfb\xff"


@pytest.mark.parametrize(
    "text",
    [
        "-_8=",  # padding
        "+/8",  # the other base64 alphabet
        "-_ 8",  # a space: the decoder would skip it
        "-_\x008",  # NUL: the decoder would skip it too
        "-_\u00e9",  # outside ASCII
        "-_9",  # the same bytes as "-_8": the last bits don't count, so they must be 0
        "a",  # one character can't be a byte
    ],
)
def test_base64_is_strict(text: str) -> None:
    # one text for each value: a changed text is never read as the same value
    with pytest.raises(ValueError, match="Not URL-safe base64 without padding"):
        unb64(text)
