"""Signed values, timed too: :class:`Signer`, with ``hmac`` from the standard library.

A signed token can be read (it's not encrypted) but not changed: the signature would no longer match.
"""

from __future__ import annotations

import binascii
import hashlib
import hmac
import json
import re
import time
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from ...exceptions import RemigeError
from .keys import SIGNING_PURPOSE, Keys, b64, unb64

#: ``<body>.<expires>.<signature>``: base64 of the text, seconds (or nothing), base64 of HMAC-SHA256.
TOKEN = re.compile(r"([A-Za-z0-9_-]*)\.([0-9]*)\.([A-Za-z0-9_-]{43})")


class BadSignature(RemigeError, ValueError):
    """The token was changed, is forged, or was signed for another ``purpose``."""


class SignatureExpired(BadSignature):
    """The signature is right, but the token has expired."""


class Signer:
    """Signs texts and JSON data with ``APP_KEY``.

    Every signature has a ``purpose`` (required): a token signed for ``"confirm-email"``
    is not valid for ``"reset-password"``.

    Args:
        keys: the current key and the previous ones (accepted only for reading).
        clock: the current time in seconds, replaceable in tests.
    """

    def __init__(self, keys: Keys, clock: Callable[[], float] = time.time) -> None:
        self._keys = keys.derive(SIGNING_PURPOSE)
        self._clock = clock

    def sign(self, value: str, *, purpose: str, expires_in: timedelta | float | None = None) -> str:
        """The token of ``value``, valid for ``expires_in`` (seconds or ``timedelta``; ``None``: forever)."""
        body = b64(value.encode())
        expires = "" if expires_in is None else str(int(self._clock() + _seconds(expires_in)))
        return f"{body}.{expires}.{self._mac(self._keys[0], purpose, body, expires)}"

    def unsign(self, token: str, *, purpose: str) -> str:
        """The text signed in ``token``.

        Raises:
            SignatureExpired: if it has expired.
            BadSignature: if it was changed, is forged or has another ``purpose``.
        """
        _check_purpose(purpose)
        match = TOKEN.fullmatch(token)
        if match is None:  # also what comes from a URL with characters we never write (accents, %, spaces)
            raise BadSignature("Invalid token.")
        body, expires, mac = match.groups()
        if not any(hmac.compare_digest(self._mac(key, purpose, body, expires), mac) for key in self._keys):
            raise BadSignature("Invalid signature.")
        if expires and self._clock() >= int(expires):
            raise SignatureExpired("Token expired.")
        try:
            return unb64(body).decode()
        except (binascii.Error, UnicodeDecodeError):  # pragma: no cover - signed by us, so valid
            raise BadSignature("Invalid token.") from None

    def dumps(self, data: Any, *, purpose: str, expires_in: timedelta | float | None = None) -> str:
        """Like :meth:`sign`, for JSON data (dictionaries, lists, numbers, texts)."""
        return self.sign(json.dumps(data, separators=(",", ":")), purpose=purpose, expires_in=expires_in)

    def loads(self, token: str, *, purpose: str) -> Any:
        """Like :meth:`unsign`, for the tokens of :meth:`dumps`."""
        return json.loads(self.unsign(token, purpose=purpose))

    @staticmethod
    def _mac(key: bytes, purpose: str, body: str, expires: str) -> str:
        _check_purpose(purpose)
        message = f"{purpose}\x00{body}.{expires}".encode()
        return b64(hmac.new(key, message, hashlib.sha256).digest())


def _check_purpose(purpose: str) -> None:
    if not purpose:
        raise ValueError("A purpose is needed: what the token is for (e.g. 'reset-password').")
    if "\x00" in purpose:  # it separates the purpose from the token in what is signed
        raise ValueError("The purpose can't contain the NUL character.")


def _seconds(value: timedelta | float) -> float:
    return value.total_seconds() if isinstance(value, timedelta) else float(value)
