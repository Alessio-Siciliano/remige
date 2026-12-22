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


# -- names that look like Remige's settings, but aren't ---------------------------------------

#: every setting Remige reads (``tests/test_config.py`` checks the list against the code).
_KNOWN_SETTINGS = frozenset(
    {
        "APP_ENV", "APP_KEY", "APP_NAME", "APP_PREVIOUS_KEYS",
        "CACHE_DRIVER", "CACHE_TABLE", "CACHE_TTL",
        "DATABASE_URL", "DB_POOL", "DB_POOL_MAX", "DB_POOL_MIN", "DB_POOL_TIMEOUT",
        "EVENTS_PATH", "EXPORTS_PATH", "IMPORTS_PATH", "JOBS_PATH", "LISTENERS_PATH",
        "MIGRATIONS_PATH", "MIGRATIONS_TABLE", "SCHEMA_PATH", "SEEDERS_PATH", "STUBS_PATH",
        "HASH_SCRYPT_N",
        "HEALTH_MAIL", "HEALTH_QUEUE_MAX_WAIT", "HEALTH_SCHEDULE_MAX_DELAY", "HEALTH_TIMEOUT",
        "HEALTH_TOKEN",
        "LOG_CHANNELS", "LOG_FILE", "LOG_FORMAT", "LOG_LEVEL", "LOG_NAME", "LOG_RETENTION_DAYS",
        "MAIL_DRIVER", "MAIL_FAILOVER", "MAIL_FROM", "MAIL_PATH", "MAIL_QUEUE", "MAIL_REPLY_TO",
        "MAIL_TEMPLATES", "MAIL_TO_OVERRIDE",
        "QUEUE_DRIVER", "QUEUE_FAILED_TABLE", "QUEUE_NAME", "QUEUE_RETRY_AFTER", "QUEUE_TABLE",
        "SCHEDULE_TABLE", "SCHEDULE_TIMEZONE",
        "STORAGE_ROOT",
    }
)  # fmt: skip
#: the settings of an SMTP server: ``MAIL_HOST``, and ``MAIL_BACKUP_HOST`` for a server of
#: ``MAIL_FAILOVER`` named ``backup``.
_SMTP_SETTINGS = (
    "HOST", "PORT", "USERNAME", "PASSWORD", "STARTTLS", "SSL", "TIMEOUT", "INSECURE_LOGIN", "KEEPALIVE",
)  # fmt: skip
#: a name with one of these prefixes looks like a Remige setting.
_PREFIXES = (
    "APP_", "LOG_", "MAIL_", "DB_", "DATABASE_", "CACHE_",
    "QUEUE_", "STORAGE_", "SCHEDULE_", "HEALTH_", "HASH_",
)  # fmt: skip


def _misspelled_settings(config: Config) -> list[tuple[str, str]]:
    """The names with a Remige prefix that Remige doesn't read, each with the close name it does.

    A name with no close one is left alone: it is a setting of the application
    (``APP_SUPPORT_EMAIL``), not a mistake.
    """
    failover = [
        name.strip().upper() for name in config.get_str("MAIL_FAILOVER", "").split(",") if name.strip()
    ]
    known = _KNOWN_SETTINGS | {
        f"MAIL_{server}{field}"
        for server in ["", *(f"{name}_" for name in failover)]
        for field in _SMTP_SETTINGS
    }
    unknown = sorted(name for name in config._values if name.startswith(_PREFIXES) and name not in known)
    if not unknown:
        return []  # the usual case: difflib isn't even loaded, so `import remige` stays as fast
    import difflib

    found = []
    for name in unknown:
        close = difflib.get_close_matches(name, known, n=1, cutoff=0.8)
        if close:
            found.append((name, close[0]))
    return found
