"""Configurazione dell'applicazione: valori letti dalle variabili d'ambiente e da ``.env``.

Ogni ``Application`` ha una :class:`Config`, che si può chiedere nel costruttore di
qualsiasi servizio. I moduli inclusi in Remige (database, mail, storage, ...) la
usano per leggere host, password, percorsi.

Esempio di ``.env``::

    APP_NAME="La mia app"
    DATABASE_URL=sqlite:///database.sqlite3
    MAIL_DRIVER=smtp
    MAIL_HOST=smtp.example.com

Le variabili d'ambiente vere hanno la precedenza su quelle del file ``.env``.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from .exceptions import ConfigError

_TRUE = frozenset({"1", "true", "yes", "on", "si", "sì"})
_FALSE = frozenset({"0", "false", "no", "off", ""})


class Config:
    """Impostazioni dell'applicazione, come coppie chiave/valore testuali con letture tipizzate."""

    def __init__(self, values: Mapping[str, str] | None = None) -> None:
        self._values: dict[str, str] = dict(values or {})

    @classmethod
    def load(cls, env_file: str | Path | None = ".env", environ: Mapping[str, str] | None = None) -> Config:
        """Legge ``env_file`` (se esiste) e poi le variabili d'ambiente, che hanno la precedenza.

        Args:
            env_file: percorso del file ``.env``; ``None`` per non leggerne nessuno.
            environ: le variabili d'ambiente (default: ``os.environ``).
        """
        values: dict[str, str] = {}
        if env_file is not None and Path(env_file).is_file():
            values.update(parse_env_file(Path(env_file).read_text(encoding="utf-8")))
        values.update(os.environ if environ is None else environ)
        return cls(values)

    def get(self, key: str, default: str | None = None) -> str | None:
        """Il valore di ``key``, o ``default`` se non c'è."""
        return self._values.get(key, default)

    def require(self, key: str) -> str:
        """Il valore di ``key``; solleva :class:`ConfigError` se manca."""
        value = self._values.get(key)
        if value is None:
            raise ConfigError(f"Manca l'impostazione obbligatoria '{key}' (variabile d'ambiente o .env).")
        return value

    def get_str(self, key: str, default: str) -> str:
        """Il valore di ``key`` come testo, o ``default``."""
        return self._values.get(key, default)

    def get_int(self, key: str, default: int) -> int:
        """Il valore di ``key`` come intero, o ``default``."""
        value = self._values.get(key)
        if value is None or value.strip() == "":
            return default
        try:
            return int(value)
        except ValueError:
            raise ConfigError(f"'{key}' deve essere un numero intero, non '{value}'.") from None

    def get_float(self, key: str, default: float | None) -> float | None:
        """Il valore di ``key`` come numero decimale, o ``default``."""
        value = self._values.get(key)
        if value is None or value.strip() == "":
            return default
        try:
            return float(value)
        except ValueError:
            raise ConfigError(f"'{key}' deve essere un numero, non '{value}'.") from None

    def get_bool(self, key: str, default: bool) -> bool:
        """Il valore di ``key`` come booleano (``true/false``, ``1/0``, ``yes/no``, ``on/off``)."""
        value = self._values.get(key)
        if value is None:
            return default
        normalized = value.strip().lower()
        if normalized in _TRUE:
            return True
        if normalized in _FALSE:
            return False
        raise ConfigError(f"'{key}' deve essere vero o falso (true/false, 1/0), non '{value}'.")

    def get_path(self, key: str, default: str | Path) -> Path:
        """Il valore di ``key`` come percorso, o ``default``."""
        return Path(self._values.get(key, str(default)))

    def __contains__(self, key: object) -> bool:
        return key in self._values


def parse_env_file(text: str) -> dict[str, str]:
    """Interpreta il contenuto di un file ``.env``.

    Supporta righe ``CHIAVE=valore``, il prefisso ``export``, i commenti con ``#``
    e i valori tra virgolette singole o doppie.
    """
    values: dict[str, str] = {}
    for number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        line = line.removeprefix("export ").strip()
        key, separator, value = line.partition("=")
        key = key.strip()
        if not separator or not key:
            raise ConfigError(f".env, riga {number}: atteso CHIAVE=valore, trovato '{raw_line}'.")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()  # commento a fine riga
        values[key] = value
    return values
