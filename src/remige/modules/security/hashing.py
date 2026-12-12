"""Le password: :class:`Hasher`, con ``hashlib.scrypt`` della libreria standard."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets

from ...config import Config
from ...exceptions import ConfigError
from .keys import b64, unb64

#: ``$scrypt$n=16384,r=8,p=1$<sale>$<hash>``, in base64 senza ``=`` finali.
FORMAT = re.compile(r"^\$scrypt\$n=(\d+),r=(\d+),p=(\d+)\$([A-Za-z0-9_-]+)\$([A-Za-z0-9_-]+)$")

#: il costo più alto accettato in un hash salvato: oltre, verificarlo richiederebbe troppa memoria.
MAX_N = 2**20
#: il costo più basso accettato in ``HASH_SCRYPT_N`` (va bene nei test, non in produzione).
MIN_N = 2**10


class Hasher:
    """Salva e controlla le password.

    Args:
        n: il costo di scrypt, una potenza di 2: ``16384`` usa circa 16 MB e 50 ms per hash.
        r: la dimensione del blocco.
        p: il parallelismo.
    """

    def __init__(self, n: int = 16384, r: int = 8, p: int = 1) -> None:
        if n < MIN_N or n > MAX_N or n & (n - 1):
            raise ConfigError(f"HASH_SCRYPT_N deve essere una potenza di 2 tra {MIN_N} e {MAX_N}, non {n}.")
        self.n, self.r, self.p = n, r, p

    def hash(self, password: str) -> str:
        """L'hash da salvare nel database: ogni volta diverso, per il sale casuale."""
        salt = secrets.token_bytes(16)
        digest = _scrypt(password, salt, self.n, self.r, self.p)
        return f"$scrypt$n={self.n},r={self.r},p={self.p}${b64(salt)}${b64(digest)}"

    def verify(self, password: str, hashed: str | None) -> bool:
        """``True`` se ``password`` corrisponde a ``hashed``.

        Con ``hashed=None`` (l'utente non esiste) calcola comunque un hash e restituisce
        ``False``: il tempo di risposta non rivela quali utenti esistono.

        Raises:
            ValueError: se ``hashed`` non è un hash di :meth:`hash`.
        """
        if hashed is None:
            self.hash(password)
            return False
        n, r, p, salt, digest = _parse(hashed)
        return hmac.compare_digest(_scrypt(password, salt, n, r, p), digest)

    def needs_rehash(self, hashed: str) -> bool:
        """``True`` se ``hashed`` usa parametri diversi da quelli attuali: va ricalcolato al login."""
        n, r, p, _, _ = _parse(hashed)
        return (n, r, p) != (self.n, self.r, self.p)


def hasher_from_config(config: Config) -> Hasher:
    return Hasher(n=config.get_int("HASH_SCRYPT_N", 16384))


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    maxmem = 128 * r * (n + p + 2) + 2**20  # quanto serve davvero, più un margine
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=maxmem, dklen=32)


def _parse(hashed: str) -> tuple[int, int, int, bytes, bytes]:
    match = FORMAT.match(hashed)
    if match is None:
        raise ValueError("Non è un hash di password di Remige ($scrypt$...).")
    n, r, p = int(match[1]), int(match[2]), int(match[3])
    if n < 2 or n > MAX_N or n & (n - 1) or not 1 <= r <= 64 or not 1 <= p <= 16:
        raise ValueError("Hash di password con parametri non validi.")
    return n, r, p, unb64(match[4]), unb64(match[5])
