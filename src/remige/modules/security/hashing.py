"""Passwords: :class:`Hasher`, with ``hashlib.scrypt`` from the standard library."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets

from ...config import Config
from ...exceptions import ConfigError
from .keys import b64, unb64

#: ``$scrypt$n=16384,r=8,p=1$<salt>$<hash>``, in base64 without trailing ``=``.
FORMAT = re.compile(r"\$scrypt\$n=(\d+),r=(\d+),p=(\d+)\$([A-Za-z0-9_-]+)\$([A-Za-z0-9_-]+)")

#: the highest cost accepted in a stored hash: beyond it, verifying would need too much memory.
MAX_N = 2**20
#: the lowest cost accepted in ``HASH_SCRYPT_N`` (fine in tests, not in production).
MIN_N = 2**10


class Hasher:
    """Stores and checks passwords.

    Args:
        n: the cost of scrypt, a power of 2: ``16384`` uses about 16 MB and 50 ms per hash.
        r: the block size.
        p: the parallelism.
    """

    def __init__(self, n: int = 16384, r: int = 8, p: int = 1) -> None:
        if n < MIN_N or n > MAX_N or n & (n - 1):
            raise ConfigError(f"HASH_SCRYPT_N must be a power of 2 between {MIN_N} and {MAX_N}, not {n}.")
        self.n, self.r, self.p = n, r, p

    def hash(self, password: str) -> str:
        """The hash to store in the database: different every time, because of the random salt."""
        salt = secrets.token_bytes(16)
        digest = _scrypt(password, salt, self.n, self.r, self.p)
        return f"$scrypt$n={self.n},r={self.r},p={self.p}${b64(salt)}${b64(digest)}"

    def verify(self, password: str, hashed: str | None) -> bool:
        """``True`` if ``password`` matches ``hashed``.

        With ``hashed=None`` (the user doesn't exist) it computes a hash anyway and returns
        ``False``: the response time doesn't reveal which users exist.

        Raises:
            ValueError: if ``hashed`` is not a hash of :meth:`hash`.
        """
        if hashed is None:
            self.hash(password)
            return False
        n, r, p, salt, digest = _parse(hashed)
        return hmac.compare_digest(_scrypt(password, salt, n, r, p), digest)

    def needs_rehash(self, hashed: str) -> bool:
        """``True`` if ``hashed`` uses parameters other than the current ones: recompute it at login."""
        n, r, p, _, _ = _parse(hashed)
        return (n, r, p) != (self.n, self.r, self.p)


def hasher_from_config(config: Config) -> Hasher:
    return Hasher(n=config.get_int("HASH_SCRYPT_N", 16384))


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    maxmem = 128 * r * (n + p + 2) + 2**20  # what it really needs, plus a margin
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=maxmem, dklen=32)


def _parse(hashed: str) -> tuple[int, int, int, bytes, bytes]:
    match = FORMAT.fullmatch(hashed)
    if match is None:
        raise ValueError("Not a Remige password hash ($scrypt$...).")
    n, r, p = int(match[1]), int(match[2]), int(match[3])
    if n < 2 or n > MAX_N or n & (n - 1) or not 1 <= r <= 64 or not 1 <= p <= 16:
        raise ValueError("Password hash with invalid parameters.")
    return n, r, p, unb64(match[4]), unb64(match[5])
