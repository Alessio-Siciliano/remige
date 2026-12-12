"""Dati cifrati, da rileggere: :class:`Encrypter`, con AES-GCM di ``cryptography``.

La libreria standard non ha un cifrario: serve l'extra ``pip install "remige[crypto]"``.
"""

from __future__ import annotations

import binascii
import json
import secrets
from typing import Any

from ...exceptions import ConfigError, RemigeError
from .keys import Keys, b64, unb64


class DecryptionError(RemigeError, ValueError):
    """Il testo cifrato è stato modificato, è troppo corto, o è stato cifrato con un'altra chiave."""


class Encrypter:
    """Cifra e decifra testi e dati JSON con ``APP_KEY`` (AES-256-GCM).

    Il risultato è un testo (base64), da salvare dove vuoi: una colonna, un file, un cookie.
    Chi non ha la chiave non lo legge e non lo modifica senza che ce ne accorgiamo.
    """

    def __init__(self, keys: Keys) -> None:
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        except ImportError:
            raise ConfigError('Encrypter usa cryptography: pip install "remige[crypto]".') from None
        self._ciphers = [AESGCM(key) for key in keys.derive("remige:cifratura")]

    def encrypt(self, value: str) -> str:
        """Il testo cifrato di ``value``: ogni volta diverso, per il nonce casuale."""
        nonce = secrets.token_bytes(12)
        return b64(nonce + self._ciphers[0].encrypt(nonce, value.encode(), None))

    def decrypt(self, token: str) -> str:
        """Il testo in chiaro di ``token``.

        Raises:
            DecryptionError: se è stato modificato o cifrato con una chiave che non c'è più.
        """
        from cryptography.exceptions import InvalidTag

        try:
            data = unb64(token)
        except (binascii.Error, ValueError):
            raise DecryptionError("Testo cifrato non valido.") from None
        nonce, ciphertext = data[:12], data[12:]
        if len(nonce) < 12 or len(ciphertext) < 16:
            raise DecryptionError("Testo cifrato non valido.")
        for cipher in self._ciphers:
            try:
                return cipher.decrypt(nonce, ciphertext, None).decode()
            except InvalidTag:
                continue
        raise DecryptionError("Impossibile decifrare: dato modificato, o cifrato con un'altra chiave.")

    def encrypt_json(self, data: Any) -> str:
        """Come :meth:`encrypt`, per dati JSON."""
        return self.encrypt(json.dumps(data, separators=(",", ":")))

    def decrypt_json(self, token: str) -> Any:
        """Come :meth:`decrypt`, per i testi di :meth:`encrypt_json`."""
        return json.loads(self.decrypt(token))
