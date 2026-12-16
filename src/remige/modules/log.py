"""Log: always on, configured by the settings.

Ask for a ``logging.Logger`` in the constructor, without turning anything on::

    class Orders:
        def __init__(self, log: logging.Logger) -> None:
            self.log = log

        def confirm(self, number: int) -> None:
            self.log.info("Order %s confirmed", number)

It's the standard library's ``logging``: no new API to learn.

When the ``Application`` is created, it connects the application's logger and Remige's
(``remige`` and its children: ``remige.mail``, ``remige.queue``, ...) to an output. So an email
of ``MAIL_DRIVER=log`` or the error of a job show up even in a brand new project.

If Python's logging is already configured (``logging.basicConfig()``, a ``dictConfig`` on the root
logger, pytest), Remige's output keeps quiet and the lines go to that configuration, only once.

An error nobody handles ends up in the log too: ``CRITICAL`` if it stops the program, ``ERROR``
if it stops only a thread (:func:`install_error_hooks`).

Settings:

    ``LOG_NAME``            name of the application's logger (default: ``APP_NAME``, or ``app``)
    ``LOG_LEVEL``           ``DEBUG``, ``INFO``, ``WARNING``, ``ERROR``, ``CRITICAL`` (default:
                            ``DEBUG``, or ``INFO`` with ``APP_ENV=production``)
    ``LOG_CHANNELS``        where the log goes: ``console``, ``file``, ``daily``, ``null``,
                            separated by commas, each with its own minimum level if needed
                            (``daily:WARNING``). Default: ``console``, or ``file`` if
                            ``LOG_FILE`` is set
    ``LOG_FILE``            the file of ``file``; for ``daily`` the name the dated ones come from
    ``LOG_RETENTION_DAYS``  ``daily``: how many days to keep, today included (default: 14)
    ``LOG_FORMAT``          ``text`` (default: date, level, name, message), ``json`` (a JSON
                            line with the OpenTelemetry fields), or a ``logging`` format
                            (``%(levelname)s %(message)s``)
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import threading
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from types import TracebackType
from typing import Any, TextIO

from .. import _trace
from ..config import Config
from ..exceptions import ConfigError
from ..provider import ServiceProvider

#: the ``text`` format, the default one.
DEFAULT_FORMAT = "%(asctime)s %(levelname)-8s %(name)s: %(message)s"

#: Remige's logger: the modules write to its children (``remige.mail``, ``remige.queue``, ...).
REMIGE_LOGGER = "remige"

#: the channels you can write in ``LOG_CHANNELS``.
CHANNELS = ("console", "file", "daily", "null")

#: how many days ``daily`` keeps without ``LOG_RETENTION_DAYS``.
DEFAULT_RETENTION_DAYS = 14

_LEVELS = "DEBUG, INFO, WARNING, ERROR, CRITICAL"

#: the name of the outputs Remige connects: it recognizes them when they must be replaced.
_HANDLER_NAME = "remige"


class LogProvider(ServiceProvider):
    """No longer needed: the log is always on. It stays so that the projects listing it keep working."""


def configure_logging(config: Config) -> logging.Logger:
    """Connects the log to the ``LOG_*`` settings and returns the application's logger.

    The ``Application`` calls it when it's created. The application's logger and Remige's get the
    same channels (``LOG_CHANNELS``). A wrong setting stops the startup with a :class:`ConfigError`.
    """
    # every setting is checked before opening a file: an error leaves no file open
    channels = _channels(config)
    formatter = _formatter(config)
    handlers = [_handler(channel, formatter, config) for channel in channels]
    # the logger lets through what the "chattiest" channel needs; each channel filters its own
    level = min(channel.level for channel in channels)
    app_logger = logging.getLogger(config.get("LOG_NAME") or config.get("APP_NAME") or "app")
    for logger in (logging.getLogger(REMIGE_LOGGER), app_logger):
        _attach(logger, handlers)
        logger.setLevel(level)
        # the lines go on to the root logger: if someone configured it, they go there
        logger.propagate = True
    install_error_hooks()
    return app_logger


def install_error_hooks() -> None:
    """Sends the errors nobody handles to the log, instead of Python's bare traceback.

    Python calls ``sys.excepthook`` when an exception rises to the top without anyone stopping
    it, and ``threading.excepthook`` when that happens in a thread: if the worker, the web server
    or one of your ``except`` handled it, they don't fire. Remige's hooks write the line to the
    ``remige`` logger, with the traceback, only once.

    A hook set by others (e.g. Sentry) stays as it is: Remige replaces only Python's own.
    """
    if sys.excepthook in (sys.__excepthook__, _unhandled):
        sys.excepthook = _unhandled
    if threading.excepthook in (threading.__excepthook__, _unhandled_in_thread):
        threading.excepthook = _unhandled_in_thread


def _unhandled(kind: type[BaseException], error: BaseException, traceback: TracebackType | None) -> None:
    """The ``sys.excepthook`` hook: the program stops, so ``CRITICAL``."""
    if issubclass(kind, KeyboardInterrupt):  # Ctrl+C isn't an error: as before
        sys.__excepthook__(kind, error, traceback)
        return
    logging.getLogger(REMIGE_LOGGER).critical(
        "Unhandled error, the program stops: %s",
        describe_error(error),
        exc_info=(kind, error, traceback),
        extra={"event.name": "remige.error.unhandled"},
    )


def _unhandled_in_thread(args: threading.ExceptHookArgs) -> None:
    """The ``threading.excepthook`` hook: only the thread stops, so ``ERROR``."""
    if issubclass(args.exc_type, SystemExit):  # a thread exiting with sys.exit(): like Python, nothing
        return
    name = args.thread.name if args.thread is not None else "?"
    error = args.exc_value if args.exc_value is not None else args.exc_type()
    logging.getLogger(REMIGE_LOGGER).error(
        'Unhandled error in thread "%s": %s',
        name,
        describe_error(error),
        exc_info=(args.exc_type, error, args.exc_traceback),
        extra={"event.name": "remige.error.unhandled"},
    )


def describe_error(error: BaseException) -> str:
    """``Type: message``; for Remige's errors only the message, which already says what to do."""
    from ..exceptions import RemigeError

    if isinstance(error, RemigeError):
        return str(error)
    message = str(error)
    return f"{type(error).__name__}: {message}" if message else type(error).__name__


def _with_trace(record: logging.LogRecord) -> bool:
    """Adds to the line the ``trace_id`` and ``span_id`` of the current unit of work (or ``""``).

    So the ``json`` format and a format of yours (``%(trace_id)s``) can use them. It drops nothing.
    """
    if not hasattr(record, "trace_id"):
        trace = _trace.current()
        record.trace_id = trace.trace_id if trace else ""
        record.span_id = trace.span_id if trace else ""
    return True


def _unless_configured(record: logging.LogRecord) -> bool:
    """The filter of Remige's output: it writes only if nobody configured the root logger.

    It's checked on every line, not once: a ``logging.basicConfig()`` called after creating the
    ``Application`` takes the place of Remige's output.
    """
    return not logging.getLogger().handlers


def where_errors_go() -> tuple[bool, list[str]]:
    """Where an ``ERROR`` line of the ``remige`` logger ends up now, according to Remige's channels.

    Returns whether it goes to the terminal and to which files (as written in ``LOG_FILE``; for
    ``daily`` today's file). ``remige`` uses it to tell whoever ran a command where to look.
    """
    logger = logging.getLogger(REMIGE_LOGGER)
    if not logger.isEnabledFor(logging.ERROR):
        return False, []
    handlers = [h for h in logger.handlers if h.get_name() == _HANDLER_NAME and h.level <= logging.ERROR]
    console = any(isinstance(h, _StdoutHandler) for h in handlers)
    return console, [h.path for h in handlers if isinstance(h, _FileHandler)]


@dataclass(frozen=True)
class _Channel:
    """A channel of ``LOG_CHANNELS``: the name and the minimum level of the lines it writes."""

    name: str
    level: int


def _channels(config: Config) -> list[_Channel]:
    """``LOG_CHANNELS``, fully checked: names, levels, ``LOG_FILE`` and ``LOG_RETENTION_DAYS``.

    Without ``LOG_CHANNELS`` the log goes to the terminal, or to ``LOG_FILE`` if it's set: as
    before channels existed.
    """
    default = _level(config)
    written = config.get_str("LOG_CHANNELS", "").strip()
    if not written:
        written = "file" if config.get("LOG_FILE") else "console"
    channels: list[_Channel] = []
    for part in (piece.strip() for piece in written.split(",")):
        if not part:
            continue  # "console," or "console,,daily": an extra comma does no harm
        name, colon, level_name = (text.strip() for text in part.partition(":"))
        name = name.lower()
        if name not in CHANNELS:
            raise ConfigError(f"LOG_CHANNELS: invalid channel '{name}'. Allowed: {', '.join(CHANNELS)}.")
        if any(channel.name == name for channel in channels):
            raise ConfigError(f"LOG_CHANNELS: the channel {name} appears twice.")
        level = default
        if colon:
            level = _parse_level(level_name, f"LOG_CHANNELS: invalid level '{level_name}' for {name}.")
        channels.append(_Channel(name, level))
    names = [channel.name for channel in channels]
    if "null" in names and len(names) > 1:
        raise ConfigError("LOG_CHANNELS: null turns the log off, it can't go with other channels.")
    for name in ("file", "daily"):
        if name in names and not config.get("LOG_FILE"):
            raise ConfigError(
                f"LOG_CHANNELS contains {name}: set LOG_FILE, the file to write to "
                "(e.g. LOG_FILE=storage/logs/app.log)."
            )
    if _retention_days(config) < 1:
        raise ConfigError("LOG_RETENTION_DAYS must be at least 1 (today's file).")
    return channels


def _level(config: Config) -> int:
    """``LOG_LEVEL``; without it, ``DEBUG`` in development (you see everything) and ``INFO`` in production."""
    production = config.get_str("APP_ENV", "local").lower() == "production"
    # an empty line in the .env (LOG_LEVEL=) counts as not written, as for every LOG_ setting
    name = config.get("LOG_LEVEL") or ("INFO" if production else "DEBUG")
    return _parse_level(name, f"Invalid LOG_LEVEL '{name.upper()}'.")


def _parse_level(name: str, error: str) -> int:
    """The level called ``name`` (upper or lower case); otherwise ``error``."""
    level = logging.getLevelNamesMapping().get(name.strip().upper())
    if level is None:
        raise ConfigError(f"{error} Allowed: {_LEVELS}.")
    return level


def _retention_days(config: Config) -> int:
    return config.get_int("LOG_RETENTION_DAYS", DEFAULT_RETENTION_DAYS)


def _formatter(config: Config) -> logging.Formatter:
    """``LOG_FORMAT``: ``text``, ``json`` or a ``logging`` format; otherwise a ``ConfigError``.

    A format of yours must have at least one ``logging`` field (``%(message)s``): without one,
    every line of the log would be the same text, and it's almost always a typo (``jsn``).
    """
    written = config.get("LOG_FORMAT") or "text"
    if written.strip().lower() == "text":
        return logging.Formatter(DEFAULT_FORMAT)
    if written.strip().lower() == "json":
        return _JsonFormatter(
            {
                "service.name": config.get("LOG_NAME") or config.get("APP_NAME") or "app",
                "deployment.environment.name": config.get("APP_ENV") or "local",
            }
        )
    error = (
        f"Invalid LOG_FORMAT '{written}'. Allowed: text, json, or a logging format "
        "(e.g. %(levelname)s %(message)s)."
    )
    if "%(" not in written:
        raise ConfigError(error)
    try:
        return logging.Formatter(written, validate=True)
    except ValueError:  # e.g. "%(levelname" without the closing part
        raise ConfigError(error) from None


#: the fields every ``LogRecord`` already has, and the ones Remige adds (``trace_id``,
#: ``span_id``): whatever isn't here was added by ``extra``.
_RECORD_FIELDS = frozenset(
    logging.LogRecord("", 0, "", 0, "", None, None).__dict__.keys()
    | {"message", "asctime", "trace_id", "span_id"}
)


class _JsonFormatter(logging.Formatter):
    """One JSON line for every line of the log, with the OpenTelemetry field names.

    ::

        {"timestamp": "2026-12-15T08:00:03.412+01:00", "severity_text": "ERROR",
         "severity_number": 17, "body": "Command newsletter:send failed: ...",
         "attributes": {"logger": "remige", "exception.type": "...", ...},
         "resource": {"service.name": "shop", "deployment.environment.name": "production",
                      "process.pid": 4211}}

    The fields passed with ``extra`` (``log.info("...", extra={"order_id": 42})``) go in
    ``attributes``. A value JSON doesn't know (a date, a ``Decimal``) becomes text.
    """

    def __init__(self, resource: dict[str, str]) -> None:
        super().__init__()
        self._resource = resource

    def format(self, record: logging.LogRecord) -> str:
        attributes: dict[str, Any] = {
            "logger": record.name,
            "code.function.name": record.funcName,
            "code.file.path": record.pathname,
            "code.line.number": record.lineno,
            "thread.name": record.threadName,
        }
        attributes.update((key, value) for key, value in record.__dict__.items() if key not in _RECORD_FIELDS)
        if record.exc_info and record.exc_info[1] is not None:
            error = record.exc_info[1]
            attributes["exception.type"] = _type_name(type(error))
            attributes["exception.message"] = str(error)
            attributes["exception.stacktrace"] = self.formatException(record.exc_info)
        if record.stack_info:
            attributes["code.stacktrace"] = record.stack_info
        moment = datetime.fromtimestamp(record.created).astimezone()  # with the time zone: +01:00, or +00:00
        line = {
            "timestamp": moment.isoformat(timespec="milliseconds"),
            "severity_text": record.levelname,
            "severity_number": _severity_number(record.levelno),
            "body": record.getMessage(),
            "attributes": attributes,
            "resource": {**self._resource, "process.pid": record.process},
        }
        # outside a unit of work (a script, the startup) the line has no trace
        if trace_id := getattr(record, "trace_id", ""):
            line["trace_id"] = trace_id
            line["span_id"] = getattr(record, "span_id", "")
        return json.dumps(line, ensure_ascii=False, default=str)


def _type_name(kind: type[BaseException]) -> str:
    """The full name of the error type, as OpenTelemetry wants it: ``ValueError``, ``remige.X``."""
    return kind.__qualname__ if kind.__module__ == "builtins" else f"{kind.__module__}.{kind.__qualname__}"


def _severity_number(level: int) -> int:
    """The OpenTelemetry severity number: DEBUG 5, INFO 9, WARNING 13, ERROR 17, CRITICAL 21.

    A level of yours (e.g. 25, between INFO and WARNING) takes the number of the Python level below it.
    """
    for threshold, number in (
        (logging.CRITICAL, 21),
        (logging.ERROR, 17),
        (logging.WARNING, 13),
        (logging.INFO, 9),
    ):
        if level >= threshold:
            return number
    return 5


def _handler(channel: _Channel, formatter: logging.Formatter, config: Config) -> logging.Handler:
    """The output of a channel, with its level and the format of ``LOG_FORMAT``."""
    handler: logging.Handler
    if channel.name == "console":
        handler = _StdoutHandler()
    elif channel.name == "file":
        handler = _FileHandler(_log_file(config))
    elif channel.name == "daily":
        handler = _DailyFileHandler(_log_file(config), _retention_days(config))
    else:  # null: the lines go nowhere (without it, Python would print them on stderr)
        handler = logging.NullHandler()
    handler.setLevel(channel.level)
    handler.setFormatter(formatter)
    handler.addFilter(_with_trace)
    handler.addFilter(_unless_configured)
    handler.set_name(_HANDLER_NAME)
    return handler


def _log_file(config: Config) -> str:
    """``LOG_FILE``, after creating its folder if it's missing (e.g. ``storage/logs``)."""
    path = config.get_str("LOG_FILE", "")
    folder = Path(path).parent
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ConfigError(f"LOG_FILE: can't create the folder '{folder}': {exc.strerror}.") from None
    return path


class _FileHandler(logging.FileHandler):
    """The ``file`` channel: always the same file. It remembers the path as written in ``LOG_FILE``."""

    def __init__(self, path: str) -> None:
        super().__init__(path, encoding="utf-8")
        self._written = path

    @property
    def path(self) -> str:
        """The file it writes to, as whoever wrote ``LOG_FILE`` would read it."""
        return self._written


class _DailyFileHandler(_FileHandler):
    """The ``daily`` channel: one file per day, with the date in the name, deleting the oldest.

    ``LOG_FILE=storage/logs/app.log`` writes to ``storage/logs/app-2026-12-15.log``. The next day
    it opens ``app-2026-12-16.log``: no file is renamed, so several processes (web server,
    worker, scheduler) can write together without stepping on each other's toes. A day without
    lines doesn't create the file.

    It keeps ``retention_days`` days, today included: older files are deleted at startup and when
    the day changes. Only the files with the right name (``app-YYYY-MM-DD.log``): the other files
    in the folder stay.
    """

    def __init__(self, path: str, retention_days: int) -> None:
        self._base = Path(path)
        self._days = retention_days
        self._day = date.today()
        self._pattern = re.compile(
            rf"{re.escape(self._base.stem)}-(\d{{4}}-\d\d-\d\d){re.escape(self._base.suffix)}"
        )
        logging.FileHandler.__init__(self, self._dated(self._day), encoding="utf-8", delay=True)
        self._prune()

    @property
    def path(self) -> str:
        return self._dated(self._day)

    def emit(self, record: logging.LogRecord) -> None:
        day = date.fromtimestamp(record.created)
        if day > self._day:  # never backwards: a late line from a thread stays in today's file
            self._day = day
            if self.stream is not None:
                self.stream.close()
                self.stream = None  # FileHandler reopens it on the next line
            self.baseFilename = os.path.abspath(self._dated(day))
            self._prune()
        super().emit(record)

    def _dated(self, day: date) -> str:
        return str(self._base.with_name(f"{self._base.stem}-{day.isoformat()}{self._base.suffix}"))

    def _prune(self) -> None:
        oldest = self._day - timedelta(days=self._days - 1)
        for file in self._base.parent.iterdir():
            found = self._pattern.fullmatch(file.name)
            if found and _day_of(found[1]) < oldest:
                file.unlink(missing_ok=True)  # another process may have deleted it already


def _day_of(text: str) -> date:
    """The date in the name of a ``daily`` file; an impossible date (2026-13-45) is left alone."""
    try:
        return date.fromisoformat(text)
    except ValueError:
        return date.max


class _StdoutHandler(logging.StreamHandler[TextIO]):
    """Writes to the current standard output, not to the one it had when it was created.

    If someone replaces ``sys.stdout`` (a server redirecting it, the tests), the lines follow. It's
    what Python does with ``logging.lastResort`` for the standard error.
    """

    def __init__(self) -> None:
        super().__init__(sys.stdout)

    @property
    def stream(self) -> TextIO:
        return sys.stdout

    @stream.setter
    def stream(self, value: TextIO) -> None:
        pass  # always follows sys.stdout


def _attach(logger: logging.Logger, handlers: list[logging.Handler]) -> None:
    """Puts ``handlers`` on ``logger`` in place of the ones Remige put there before.

    Another ``Application`` in the same process (the tests, a command run from code) doesn't
    double the lines.
    """
    for old in [h for h in logger.handlers if h.get_name() == _HANDLER_NAME]:
        logger.removeHandler(old)
        old.close()
    for handler in handlers:
        logger.addHandler(handler)
