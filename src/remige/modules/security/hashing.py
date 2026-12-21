"""Passwords: :class:`Hasher`, with ``hashlib.scrypt`` from the standard library."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets

from ...config import Config
from ...exceptions import ConfigError
from .keys import b64, unb64

#: ``$scrypt$n=16384,r=8,p=5$<salt>$<hash>``, in base64 without trailing ``=``.
FORMAT = re.compile(r"\$scrypt\$n=(\d+),r=(\d+),p=(\d+)\$([A-Za-z0-9_-]+)\$([A-Za-z0-9_-]+)")

#: the most memory a hash may ask for (scrypt needs ``128 * r * n`` bytes): 256 MiB. A stored
#: hash with bigger parameters is refused, so a forged one can't ask for gigabytes.
MAX_MEMORY = 2**28
#: the lowest cost accepted in ``HASH_SCRYPT_N`` (fine in tests, not in production).
MIN_N = 2**10


class Hasher:
    """Stores and checks passwords.

    The default (``n=16384, r=8, p=5``) is one of OWASP's recommended settings for scrypt: about
    190 ms and 16 MiB per hash.

    Args:
        n: the cost of scrypt, a power of 2: it multiplies both time and memory.
        r: the block size, from 1 to 64.
        p: the parallelism, from 1 to 16: it multiplies the time, not the memory.
    """

    def __init__(self, n: int = 16384, r: int = 8, p: int = 5) -> None:
        if not 1 <= r <= 64 or not 1 <= p <= 16:
            raise ConfigError(f"scrypt needs r between 1 and 64 and p between 1 and 16, not r={r}, p={p}.")
        highest = MAX_MEMORY // (128 * r)
        if not _valid(n, r, p) or n < MIN_N:
            raise ConfigError(f"HASH_SCRYPT_N must be a power of 2 between {MIN_N} and {highest}, not {n}.")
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


def _valid(n: int, r: int, p: int) -> bool:
    """Parameters that scrypt accepts and that stay within :data:`MAX_MEMORY`."""
    return n >= 2 and not n & (n - 1) and 1 <= r <= 64 and 1 <= p <= 16 and 128 * r * n <= MAX_MEMORY


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    maxmem = 128 * r * (n + p + 2) + 2**20  # what it really needs, plus a margin
    # "surrogatepass": a text with half of a pair (e.g. "\ud800" from JSON) is a password like
    # the others, not an error; the other texts give the same bytes as plain UTF-8
    secret = password.encode("utf-8", "surrogatepass")
    return hashlib.scrypt(secret, salt=salt, n=n, r=r, p=p, maxmem=maxmem, dklen=32)


def _parse(hashed: str) -> tuple[int, int, int, bytes, bytes]:
    match = FORMAT.fullmatch(hashed)
    if match is None:
        raise ValueError("Not a Remige password hash ($scrypt$...).")
    n, r, p = int(match[1]), int(match[2]), int(match[3])
    if not _valid(n, r, p):
        raise ValueError("Password hash with invalid parameters.")
    return n, r, p, unb64(match[4]), unb64(match[5])
