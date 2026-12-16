"""Encrypted data, to read back: :class:`Encrypter`, with AES-GCM from ``cryptography``.

The standard library has no cipher: it needs the extra ``pip install "remige[crypto]"``.
"""

from __future__ import annotations

import binascii
import json
import secrets
from typing import Any

from ...exceptions import ConfigError, RemigeError
from .keys import ENCRYPTION_PURPOSE, Keys, b64, unb64


class DecryptionError(RemigeError, ValueError):
    """The encrypted text was changed, is too short, or was encrypted with another key."""


class Encrypter:
    """Encrypts and decrypts texts and JSON data with ``APP_KEY`` (AES-256-GCM).

    The result is a text (base64), to store wherever you like: a column, a file, a cookie.
    Who doesn't have the key can't read it, nor change it without us noticing.
    """

    def __init__(self, keys: Keys) -> None:
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        except ImportError:
            raise ConfigError('Encrypter needs cryptography: pip install "remige[crypto]".') from None
        self._ciphers = [AESGCM(key) for key in keys.derive(ENCRYPTION_PURPOSE)]

    def encrypt(self, value: str) -> str:
        """The encrypted text of ``value``: different every time, because of the random nonce."""
        nonce = secrets.token_bytes(12)
        return b64(nonce + self._ciphers[0].encrypt(nonce, value.encode(), None))

    def decrypt(self, token: str) -> str:
        """The plain text of ``token``.

        Raises:
            DecryptionError: if it was changed or encrypted with a key that's no longer there.
        """
        from cryptography.exceptions import InvalidTag

        try:
            data = unb64(token)
        except (binascii.Error, ValueError):
            raise DecryptionError("Invalid encrypted text.") from None
        nonce, ciphertext = data[:12], data[12:]
        if len(nonce) < 12 or len(ciphertext) < 16:
            raise DecryptionError("Invalid encrypted text.")
        for cipher in self._ciphers:
            try:
                return cipher.decrypt(nonce, ciphertext, None).decode()
            except InvalidTag:
                continue
        raise DecryptionError("Can't decrypt: the data was changed, or encrypted with another key.")

    def encrypt_json(self, data: Any) -> str:
        """Like :meth:`encrypt`, for JSON data."""
        return self.encrypt(json.dumps(data, separators=(",", ":")))

    def decrypt_json(self, token: str) -> Any:
        """Like :meth:`decrypt`, for the texts of :meth:`encrypt_json`."""
        return json.loads(self.decrypt(token))
