"""Valori firmati, anche a tempo: :class:`Signer`, con ``hmac`` della libreria standard.

Un token firmato si può leggere (non è cifrato) ma non modificare: la firma non torna più.
"""

from __future__ import annotations

import binascii
import hashlib
import hmac
import json
import time
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from ...exceptions import RemigeError
from .keys import Keys, b64, unb64


class BadSignature(RemigeError, ValueError):
    """Il token è stato modificato, è falso, o è stato firmato per un altro ``purpose``."""


class SignatureExpired(BadSignature):
    """La firma è giusta, ma il token è scaduto."""


class Signer:
    """Firma testi e dati JSON con ``APP_KEY``.

    Ogni firma ha un ``purpose`` (obbligatorio): un token firmato per ``"conferma-email"``
    non vale per ``"reset-password"``.

    Args:
        keys: la chiave attuale e quelle precedenti (accettate solo in lettura).
        clock: l'ora corrente in secondi, sostituibile nei test.
    """

    def __init__(self, keys: Keys, clock: Callable[[], float] = time.time) -> None:
        self._keys = keys.derive("remige:firma")
        self._clock = clock

    def sign(self, value: str, *, purpose: str, expires_in: timedelta | float | None = None) -> str:
        """Il token di ``value``, valido per ``expires_in`` (secondi o ``timedelta``; ``None``: sempre)."""
        body = b64(value.encode())
        expires = "" if expires_in is None else str(int(self._clock() + _seconds(expires_in)))
        return f"{body}.{expires}.{self._mac(self._keys[0], purpose, body, expires)}"

    def unsign(self, token: str, *, purpose: str) -> str:
        """Il testo firmato in ``token``.

        Raises:
            SignatureExpired: se è scaduto.
            BadSignature: se è stato modificato, è falso o ha un altro ``purpose``.
        """
        parts = token.split(".")
        if len(parts) != 3:
            raise BadSignature("Token non valido.")
        body, expires, mac = parts
        _check_purpose(purpose)
        if not any(hmac.compare_digest(self._mac(key, purpose, body, expires), mac) for key in self._keys):
            raise BadSignature("Firma non valida.")
        if expires and self._clock() >= int(expires):
            raise SignatureExpired("Token scaduto.")
        try:
            return unb64(body).decode()
        except (binascii.Error, UnicodeDecodeError):  # pragma: no cover - firmato da noi, quindi valido
            raise BadSignature("Token non valido.") from None

    def dumps(self, data: Any, *, purpose: str, expires_in: timedelta | float | None = None) -> str:
        """Come :meth:`sign`, per dati JSON (dizionari, liste, numeri, testi)."""
        return self.sign(json.dumps(data, separators=(",", ":")), purpose=purpose, expires_in=expires_in)

    def loads(self, token: str, *, purpose: str) -> Any:
        """Come :meth:`unsign`, per i token di :meth:`dumps`."""
        return json.loads(self.unsign(token, purpose=purpose))

    @staticmethod
    def _mac(key: bytes, purpose: str, body: str, expires: str) -> str:
        _check_purpose(purpose)
        message = f"{purpose}\x00{body}.{expires}".encode()
        return b64(hmac.new(key, message, hashlib.sha256).digest())


def _check_purpose(purpose: str) -> None:
    if not purpose:
        raise ValueError("Serve un purpose: a cosa serve il token (es. 'reset-password').")


def _seconds(value: timedelta | float) -> float:
    return value.total_seconds() if isinstance(value, timedelta) else float(value)
