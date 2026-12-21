"""Application configuration: values read from environment variables and from ``.env``.

Every ``Application`` has a :class:`Config`, which any service can ask for in its
constructor. The modules included in Remige (database, mail, storage, ...) use it
to read hosts, passwords and paths.

Example ``.env``::

    APP_NAME="My app"
    DATABASE_URL=sqlite:///database.sqlite3
    MAIL_DRIVER=smtp
    MAIL_HOST=smtp.example.com

Real environment variables take precedence over those in the ``.env`` file.
"""

from __future__ import annotations

import os
import stat
import tempfile
from collections.abc import Mapping
from pathlib import Path

from .exceptions import ConfigError

_TRUE = frozenset({"1", "true", "yes", "on"})
_FALSE = frozenset({"0", "false", "no", "off", ""})


class Config:
    """Application settings, as text key/value pairs with typed reads."""

    def __init__(self, values: Mapping[str, str] | None = None) -> None:
        self._values: dict[str, str] = dict(values or {})

    @classmethod
    def load(cls, env_file: str | Path | None = ".env", environ: Mapping[str, str] | None = None) -> Config:
        """Reads ``env_file`` (if it exists), then the environment variables, which take precedence.

        Args:
            env_file: path of the ``.env`` file; ``None`` to read none.
            environ: the environment variables (default: ``os.environ``).
        """
        values: dict[str, str] = {}
        if env_file is not None and Path(env_file).is_file():
            values.update(parse_env_file(Path(env_file).read_text(encoding="utf-8")))
        values.update(os.environ if environ is None else environ)
        return cls(values)

    def get(self, key: str, default: str | None = None) -> str | None:
        """The value of ``key``, or ``default`` if it is not set."""
        return self._values.get(key, default)

    def require(self, key: str) -> str:
        """The value of ``key``; raises :class:`ConfigError` if it is missing."""
        value = self._values.get(key)
        if value is None:
            raise ConfigError(f"The required setting '{key}' is missing (environment variable or .env).")
        return value

    def get_str(self, key: str, default: str) -> str:
        """The value of ``key`` as text, or ``default``."""
        return self._values.get(key, default)

    def get_int(self, key: str, default: int) -> int:
        """The value of ``key`` as an integer, or ``default``."""
        value = self._values.get(key)
        if value is None or value.strip() == "":
            return default
        try:
            return int(value)
        except ValueError:
            raise ConfigError(f"'{key}' must be an integer, not '{value}'.") from None

    def get_float(self, key: str, default: float | None) -> float | None:
        """The value of ``key`` as a decimal number, or ``default``."""
        value = self._values.get(key)
        if value is None or value.strip() == "":
            return default
        try:
            return float(value)
        except ValueError:
            raise ConfigError(f"'{key}' must be a number, not '{value}'.") from None

    def get_bool(self, key: str, default: bool) -> bool:
        """The value of ``key`` as a boolean (``true/false``, ``1/0``, ``yes/no``, ``on/off``)."""
        value = self._values.get(key)
        if value is None:
            return default
        normalized = value.strip().lower()
        if normalized in _TRUE:
            return True
        if normalized in _FALSE:
            return False
        raise ConfigError(f"'{key}' must be true or false (true/false, 1/0), not '{value}'.")

    def get_path(self, key: str, default: str | Path) -> Path:
        """The value of ``key`` as a path, or ``default``."""
        return Path(self._values.get(key, str(default)))

    def __contains__(self, key: object) -> bool:
        return key in self._values


def parse_env_file(text: str) -> dict[str, str]:
    """Parses the content of a ``.env`` file.

    Supports ``KEY=value`` lines, the ``export`` prefix, ``#`` comments
    and values in single or double quotes.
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
            raise ConfigError(f".env, line {number}: expected KEY=value, found '{raw_line}'.")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()  # comment at the end of the line
        values[key] = value
    return values


def write_env_file(path: Path, text: str) -> None:
    """Writes ``.env`` (or another file with secrets) whole, readable only by its owner.

    - A new file is created with permissions ``0600``: it holds ``APP_KEY`` and the passwords, and
      on a shared server the other users must not read it. An existing file keeps its own.
    - The text goes into a temporary file in the same folder, which then takes the place of the
      old one in a single step (``os.replace``): if the write stops halfway (a full disk, a
      Ctrl+C), the old file is still there, whole.
    - If ``path`` is a link, the file it points to is written, and the link stays.
    """
    target = path.resolve()
    try:
        mode = stat.S_IMODE(target.stat().st_mode)
    except FileNotFoundError:
        mode = 0o600
    descriptor, temporary = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:  # mkstemp creates it 0600
            file.write(text)
            file.flush()
            os.fsync(file.fileno())  # on the disk before it takes the old file's place
        os.chmod(temporary, mode)
        os.replace(temporary, target)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
