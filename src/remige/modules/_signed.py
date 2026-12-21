"""Texts saved where someone else could write them (a database table), signed with ``APP_KEY``.

A queued job or a cached value is read back as Python classes and objects: whoever could
write into the table could make the worker import a module or build an object of their
choice. Signed, the text is read only if it was written by an application with the same key.

The text stays readable in the table: ``v1.<signature>.<text>``. The signature is an HMAC-SHA256
of the text, with a key derived from ``APP_KEY`` for a single use (``remige:queue``,
``remige:cache``): a signed job isn't a valid cache value, and the other way around. The
previous keys (``APP_PREVIOUS_KEYS``) are still accepted, so a rotation doesn't throw away
what is already saved.
"""

from __future__ import annotations

import hashlib
import hmac

from .security.keys import Keys, b64

#: the start of a signed text: the version of the format, then the signature.
PREFIX = "v1."


class InvalidSignature(ValueError):
    """A text without a signature, or with one that doesn't match (changed, or another key)."""


class NotSigned(InvalidSignature):
    """A text without a signature at all: written by someone else, or by an older version."""


class SignedText:
    """Signs texts with the keys derived from ``APP_KEY`` for ``purpose``, and checks them."""

    def __init__(self, keys: Keys, purpose: str) -> None:
        self._keys = keys.derive(purpose)

    def sign(self, text: str) -> str:
        """``v1.<signature>.<text>``, with the current key."""
        return f"{PREFIX}{self._signature(self._keys[0], text)}.{text}"

    def open(self, signed: str) -> str:
        """The text, if the signature matches one of the keys.

        Raises:
            NotSigned: if it has no signature.
            InvalidSignature: if the signature doesn't match.
        """
        if not signed.startswith(PREFIX):
            raise NotSigned("it isn't signed")
        signature, dot, text = signed[len(PREFIX) :].partition(".")
        given = signature.encode("utf-8", "surrogatepass")
        if dot and any(hmac.compare_digest(self._signature(key, text).encode(), given) for key in self._keys):
            return text
        raise InvalidSignature(
            "the signature doesn't match: it was changed after it was saved, or signed with a key "
            "that is no longer in APP_KEY or APP_PREVIOUS_KEYS"
        )

    @staticmethod
    def _signature(key: bytes, text: str) -> str:
        return b64(hmac.new(key, text.encode("utf-8", "surrogatepass"), hashlib.sha256).digest())


def unverified(signed: str) -> str:
    """The text of a signed text **without checking it**: only to show it (``queue:failed``)."""
    if signed.startswith(PREFIX):
        return signed[len(PREFIX) :].partition(".")[2]
    return signed
