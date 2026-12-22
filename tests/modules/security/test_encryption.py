"""Encrypter: encrypts and decrypts with AES-GCM, with key rotation."""

from __future__ import annotations

import base64
import builtins
from typing import Any

import pytest

from remige.exceptions import ConfigError
from remige.modules.security import DecryptionError, Encrypter, Keys
from remige.modules.security.keys import ENCRYPTION_PURPOSE, SIGNING_PURPOSE, b64, unb64

KEY = "the-k-key-for-tests-0123456789-abcdef"
OTHER = "the-a-key-for-tests-0123456789-abcdef"

encrypter = Encrypter(Keys(KEY))


def test_encrypts_and_decrypts() -> None:
    encrypted = encrypter.encrypt("sk_live_123 is secret: café €")
    assert "sk_live" not in encrypted
    assert encrypter.decrypt(encrypted) == "sk_live_123 is secret: café €"


def test_different_every_time() -> None:
    assert encrypter.encrypt("same") != encrypter.encrypt("same")


def test_json_data() -> None:
    data = {"token": "abc", "expires": 1800000000}
    assert encrypter.decrypt_json(encrypter.encrypt_json(data)) == data


def test_changed() -> None:
    raw = unb64(encrypter.encrypt("secret"))
    # one bit of the last byte flipped, written back as valid base64: changing the last characters
    # of the text instead can give invalid base64 (1 time in 256), a different error
    changed = b64(raw[:-1] + bytes([raw[-1] ^ 1]))
    with pytest.raises(
        DecryptionError, match="Can't decrypt: the data was changed, or encrypted with another key."
    ):
        encrypter.decrypt(changed)


@pytest.mark.parametrize("text", ["", "short", "not base64 ✗", "a"])
def test_invalid(text: str) -> None:
    with pytest.raises(DecryptionError, match="Invalid encrypted text."):
        encrypter.decrypt(text)


def test_the_same_bytes_written_otherwise_are_invalid() -> None:
    # only what encrypt writes: padding, the other alphabet or spaces aren't read as the same value
    encrypted = encrypter.encrypt("secret")
    standard = base64.b64encode(unb64(encrypted)).decode()  # with "+", "/" and "="
    assert standard.endswith("=")  # 34 bytes: padding is needed
    for text in (encrypted + "=" * (-len(encrypted) % 4 or 4), f" {encrypted}", f"{encrypted}\n", standard):
        with pytest.raises(DecryptionError, match="Invalid encrypted text."):
            encrypter.decrypt(text)


def test_key_rotation() -> None:
    old = Encrypter(Keys(OTHER)).encrypt("secret")
    new = Encrypter(Keys(KEY, previous=(OTHER,)))
    assert new.decrypt(old) == "secret"
    with pytest.raises(DecryptionError):
        encrypter.decrypt(old)


def test_different_keys_for_signing_and_encrypting() -> None:
    keys = Keys(KEY)
    assert keys.derive(SIGNING_PURPOSE) != keys.derive(ENCRYPTION_PURPOSE)


def test_the_derivation_labels_do_not_change() -> None:
    # changing them would make every signed token and every encrypted value invalid
    assert (SIGNING_PURPOSE, ENCRYPTION_PURPOSE) == ("remige:signing", "remige:encryption")


def test_without_cryptography(monkeypatch: pytest.MonkeyPatch) -> None:
    real_import = builtins.__import__

    def without(name: str, *args: Any, **kwargs: Any) -> Any:
        if name.startswith("cryptography"):
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without)
    with pytest.raises(ConfigError, match=r'Encrypter needs cryptography: pip install "remige\[crypto\]"\.'):
        Encrypter(Keys(KEY))
