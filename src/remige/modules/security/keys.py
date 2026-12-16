"""La chiave dell'applicazione (``APP_KEY``) e le chiavi derivate per firmare e cifrare."""

from __future__ import annotations

import base64
import hashlib
import hmac
from dataclasses import dataclass

from ...config import Config
from ...exceptions import ConfigError

#: la lunghezza minima di ``APP_KEY``; ``remige key:generate`` ne crea una di 43 caratteri.
MIN_KEY_LENGTH = 32


@dataclass(frozen=True)
class Keys:
    """La chiave attuale e quelle precedenti, ancora accettate in lettura (rotazione)."""

    current: str
    previous: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name, key in (("APP_KEY", self.current), *(("APP_PREVIOUS_KEYS", key) for key in self.previous)):
            if len(key) < MIN_KEY_LENGTH:
                raise ConfigError(
                    f"{name} è troppo corta: servono almeno {MIN_KEY_LENGTH} caratteri. "
                    "Creane una con remige key:generate."
                )

    @property
    def all(self) -> tuple[str, ...]:
        """Tutte le chiavi, la attuale per prima."""
        return (self.current, *self.previous)

    def derive(self, purpose: str) -> list[bytes]:
        """Una chiave di 32 byte per ogni chiave, distinta per ogni uso (``"firma"``, ``"cifratura"``)."""
        return [hkdf(key.encode(), purpose.encode()) for key in self.all]


def keys_from_config(config: Config) -> Keys:
    """Le chiavi da ``APP_KEY`` e ``APP_PREVIOUS_KEYS`` (separate da virgole)."""
    current = (config.get("APP_KEY") or "").strip()
    if not current and (config.get("APP_PREVIOUS_KEYS") or "").strip():
        raise ConfigError(
            "C'è APP_PREVIOUS_KEYS ma manca APP_KEY: le chiavi vecchie servono solo a leggere, per "
            "firmare e cifrare serve quella attuale. Rimettila in APP_KEY, o creane una con "
            "remige key:generate."
        )
    if not current:
        raise ConfigError(
            "Manca APP_KEY, la chiave per firmare e cifrare: creala con remige key:generate "
            "(o impostala nelle variabili d'ambiente)."
        )
    previous = tuple(key.strip() for key in (config.get("APP_PREVIOUS_KEYS") or "").split(",") if key.strip())
    return Keys(current, previous)


def hkdf(key: bytes, info: bytes, length: int = 32) -> bytes:
    """HKDF con SHA-256 (RFC 5869): da una chiave, chiavi indipendenti per usi diversi."""
    prk = hmac.new(b"\x00" * 32, key, hashlib.sha256).digest()
    output, block, counter = b"", b"", 1
    while len(output) < length:
        block = hmac.new(prk, block + info + bytes([counter]), hashlib.sha256).digest()
        output += block
        counter += 1
    return output[:length]


def b64(data: bytes) -> str:
    """Base64 per URL, senza ``=`` finali: sicuro in un link, in un cookie, in una colonna."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64(text: str) -> bytes:
    """L'inverso di :func:`b64`. Solleva ``ValueError`` (o ``binascii.Error``) se non è valido."""
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
