"""The application key (``APP_KEY``) and the keys derived from it for signing and encrypting."""

from __future__ import annotations

import base64
import hashlib
import hmac
from dataclasses import dataclass

from ...config import Config
from ...exceptions import ConfigError

#: the minimum length of ``APP_KEY``; ``remige key:generate`` creates one of 43 characters.
MIN_KEY_LENGTH = 32

# The HKDF labels of the keys derived for signing and for encrypting. Never change them:
# they are part of the derived keys, so every signed token and every encrypted value would stop
# being valid, with every key, the previous ones in APP_PREVIOUS_KEYS included.
#: the derivation label of :class:`~remige.modules.security.Signer`.
SIGNING_PURPOSE = "remige:signing"
#: the derivation label of :class:`~remige.modules.security.Encrypter`.
ENCRYPTION_PURPOSE = "remige:encryption"
#: the derivation label of the jobs saved by ``QUEUE_DRIVER=database``.
QUEUE_PURPOSE = "remige:queue"
#: the derivation label of the values saved by ``CACHE_DRIVER=database``.
CACHE_PURPOSE = "remige:cache"


@dataclass(frozen=True)
class Keys:
    """The current key and the previous ones, still accepted for reading (rotation)."""

    current: str
    previous: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name, key in (("APP_KEY", self.current), *(("APP_PREVIOUS_KEYS", key) for key in self.previous)):
            if len(key) < MIN_KEY_LENGTH:
                raise ConfigError(
                    f"{name} is too short: it needs at least {MIN_KEY_LENGTH} characters. "
                    "Create one with remige key:generate."
                )

    @property
    def all(self) -> tuple[str, ...]:
        """All the keys, the current one first."""
        return (self.current, *self.previous)

    def derive(self, purpose: str) -> list[bytes]:
        """A 32-byte key for each key, different for each use (:data:`SIGNING_PURPOSE`, ...)."""
        return [hkdf(key.encode(), purpose.encode()) for key in self.all]


def keys_from_config(config: Config) -> Keys:
    """The keys from ``APP_KEY`` and ``APP_PREVIOUS_KEYS`` (separated by commas)."""
    current = (config.get("APP_KEY") or "").strip()
    if not current and (config.get("APP_PREVIOUS_KEYS") or "").strip():
        raise ConfigError(
            "APP_PREVIOUS_KEYS is set but APP_KEY is missing: the old keys are only for reading, "
            "signing and encrypting need the current one. Put it back in APP_KEY, or create one with "
            "remige key:generate."
        )
    if not current:
        raise ConfigError(
            "APP_KEY is missing, the key for signing and encrypting: create it with remige key:generate "
            "(or set it in the environment variables)."
        )
    previous = tuple(key.strip() for key in (config.get("APP_PREVIOUS_KEYS") or "").split(",") if key.strip())
    return Keys(current, previous)


def signing_keys(config: Config, why: str) -> Keys:
    """:func:`keys_from_config` for a module that needs them: the error says which one, and why."""
    try:
        return keys_from_config(config)
    except ConfigError as exc:
        raise ConfigError(f"{why} with APP_KEY. {exc}") from None


def hkdf(key: bytes, info: bytes, length: int = 32) -> bytes:
    """HKDF with SHA-256 (RFC 5869): from one key, independent keys for different uses."""
    prk = hmac.new(b"\x00" * 32, key, hashlib.sha256).digest()
    output, block, counter = b"", b"", 1
    while len(output) < length:
        block = hmac.new(prk, block + info + bytes([counter]), hashlib.sha256).digest()
        output += block
        counter += 1
    return output[:length]


def b64(data: bytes) -> str:
    """URL-safe base64, without trailing ``=``: safe in a link, in a cookie, in a column."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64(text: str) -> bytes:
    """The inverse of :func:`b64`. Raises ``ValueError`` (or ``binascii.Error``) if it's not valid."""
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
