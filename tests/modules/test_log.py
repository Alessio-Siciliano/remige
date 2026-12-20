"""Log tests: always on, configured by the settings, and stepping aside when needed."""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import threading
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from remige import Application, Config, ConfigError, LogProvider, MailProvider
from remige.modules import log as modules_log
from remige.modules.log import configure_logging
from remige.modules.mail import Mailer, Message

from ..helpers import log_lines, unconfigured_logging


@pytest.fixture(autouse=True)
def log_as_before() -> Iterator[None]:
    """Each test configures the log its own way: afterwards, back to the default one."""
    yield
    configure_logging(Config({}))


def email(app: Application) -> None:
    app.resolve(Mailer).send(Message(to="ada@example.com", subject="Hello", text="The link: http://x"))


def test_the_logger_is_asked_for_without_turning_anything_on(capsys: pytest.CaptureFixture[str]) -> None:
    with unconfigured_logging():
        app = Application(config=Config({"APP_NAME": "shop"}))
        log = app.resolve(logging.Logger)
        log.info("Order %s confirmed", 42)

    assert log.name == "shop"
    output = capsys.readouterr()
    assert re.fullmatch(r"\d{4}-\d\d-\d\d [\d:,]+ INFO     shop: Order 42 confirmed\n", output.out)
    assert output.err == ""


def test_without_log_provider_the_email_shows_up(capsys: pytest.CaptureFixture[str]) -> None:
    with unconfigured_logging():
        app = Application(providers=[MailProvider], config=Config({"MAIL_FROM": "noreply@example.com"}))
        email(app)

    lines = capsys.readouterr().out.splitlines()
    assert re.fullmatch(r"[\d:, -]+ INFO     app: Email \(not sent, MAIL_DRIVER=log\)", lines[0])
    assert "  To:         ada@example.com" in lines
    assert lines[-1] == "The link: http://x"


def test_remige_lines_have_level_and_name_too(capsys: pytest.CaptureFixture[str]) -> None:
    with unconfigured_logging():
        Application(config=Config({"LOG_FORMAT": "%(levelname)s %(name)s: %(message)s"}))
        logging.getLogger("remige.queue").warning("Job SendMail: failed (1/3), retrying in 60 s: timeout")
        logging.getLogger("remige.mail").info("Email saved to storage/mail/1.eml")

    assert capsys.readouterr() == (
        "WARNING remige.queue: Job SendMail: failed (1/3), retrying in 60 s: timeout\n"
        "INFO remige.mail: Email saved to storage/mail/1.eml\n",
        "",
    )


def test_if_logging_is_already_configured_the_lines_go_there_once(
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    # pytest configured the root logger, as logging.basicConfig() would
    app = Application(config=Config({"APP_NAME": "shop"}))

    app.resolve(logging.Logger).info("from the application")
    logging.getLogger("remige.queue").warning("from Remige")

    assert capsys.readouterr().out == ""  # Remige's output keeps quiet
    assert [(r.name, r.getMessage()) for r in caplog.records] == [
        ("shop", "from the application"),
        ("remige.queue", "from Remige"),
    ]


def test_logging_configured_later_takes_remige_s_place(capsys: pytest.CaptureFixture[str]) -> None:
    lines: list[str] = []

    class Mine(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            lines.append(f"mine: {record.getMessage()}")

    with unconfigured_logging():
        app = Application(config=Config({}))
        logging.getLogger().addHandler(Mine())  # like a basicConfig() after the Application
        app.resolve(logging.Logger).warning("only once")

    assert lines == ["mine: only once"]
    assert capsys.readouterr().out == ""


def test_log_level_and_log_file_apply_to_remige_too(tmp_path: Path) -> None:
    log_file = tmp_path / "app.log"
    config = Config(
        {"LOG_LEVEL": "error", "LOG_FILE": str(log_file), "LOG_FORMAT": "%(levelname)s %(message)s"}
    )
    with unconfigured_logging():
        app = Application(config=config)
        app.resolve(logging.Logger).warning("ignored")
        app.resolve(logging.Logger).error("from the application")
        logging.getLogger("remige.queue").warning("ignored")
        logging.getLogger("remige.queue").error("from Remige")
    configure_logging(Config({}))  # closes the file

    assert log_file.read_text(encoding="utf-8") == "ERROR from the application\nERROR from Remige\n"


def test_several_applications_dont_duplicate_the_lines(capsys: pytest.CaptureFixture[str]) -> None:
    with unconfigured_logging():
        Application(config=Config({}))
        app = Application(config=Config({}))
        app.resolve(logging.Logger).info("one")
        logging.getLogger("remige").info("two")

    assert len(capsys.readouterr().out.splitlines()) == 2


def test_a_wrong_level_stops_the_startup(tmp_path: Path) -> None:
    log_file = tmp_path / "app.log"
    config = Config({"LOG_LEVEL": "chatty", "LOG_FILE": str(log_file)})
    with pytest.raises(ConfigError, match="Invalid LOG_LEVEL 'CHATTY'. Allowed: DEBUG, INFO"):
        Application(config=config)
    assert not log_file.exists()  # the level is checked before opening the file


def test_log_provider_is_still_there_but_not_needed(capsys: pytest.CaptureFixture[str]) -> None:
    with unconfigured_logging():
        app = Application(providers=[LogProvider], config=Config({"LOG_NAME": "shop"}))
        app.resolve(logging.Logger).info("as before")

    assert capsys.readouterr().out.endswith("INFO     shop: as before\n")


@pytest.mark.parametrize(
    ("settings", "level"),
    [
        ({}, logging.DEBUG),  # without APP_ENV you're in development: you see everything
        ({"APP_ENV": "local"}, logging.DEBUG),
        ({"APP_ENV": "testing"}, logging.DEBUG),
        ({"APP_ENV": "production"}, logging.INFO),
        ({"APP_ENV": "Production"}, logging.INFO),
        ({"APP_ENV": "production", "LOG_LEVEL": "debug"}, logging.DEBUG),  # LOG_LEVEL always wins
        ({"APP_ENV": "local", "LOG_LEVEL": "WARNING"}, logging.WARNING),
    ],
)
def test_without_log_level_debug_in_development_and_info_in_production(
    settings: dict[str, str], level: int
) -> None:
    app = Application(config=Config({"APP_NAME": "shop", **settings}))
    assert app.resolve(logging.Logger).level == level
    assert logging.getLogger("remige").level == level


def test_in_development_debug_lines_show_up_too(capsys: pytest.CaptureFixture[str]) -> None:
    with unconfigured_logging():
        app = Application(config=Config({"APP_ENV": "local", "LOG_FORMAT": "%(levelname)s %(message)s"}))
        app.resolve(logging.Logger).debug("detail")
        Application(config=Config({"APP_ENV": "production", "LOG_FORMAT": "%(levelname)s %(message)s"}))
        app.resolve(logging.Logger).debug("hidden in production")
        app.resolve(logging.Logger).info("event")

    assert capsys.readouterr().out == "DEBUG detail\nINFO event\n"


# -- unhandled errors --------------------------------------------------------------------------

SCRIPT = """
from remige import Application, Config

app = Application(config=Config({"LOG_FORMAT": "%(levelname)s %(name)s: %(message)s"}))
raise RuntimeError("service down")
"""


def test_a_script_with_an_unhandled_error_writes_it_to_the_log(tmp_path: Path) -> None:
    # a real process: the hook fires only when the error reaches the top, and here it does
    script = tmp_path / "send.py"
    script.write_text(SCRIPT)
    finished = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, check=False)
    lines = finished.stdout.splitlines()
    assert finished.returncode == 1
    assert lines[0] == "CRITICAL remige: Unhandled error, the program stops: RuntimeError: service down"
    assert lines[1] == "Traceback (most recent call last):" and lines[-1] == "RuntimeError: service down"
    assert finished.stderr == ""  # the traceback only once: in the log, not Python's too


def _breaking_thread() -> None:
    raise ValueError("unreadable line")


def test_a_thread_with_an_unhandled_error_writes_it_to_the_log(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(threading, "excepthook", threading.__excepthook__)  # pytest sets its own
    configure_logging(Config({}))
    with log_lines("remige") as lines:
        thread = threading.Thread(target=_breaking_thread, name="import")
        thread.start()
        thread.join()
    assert lines == ['ERROR Unhandled error in thread "import": ValueError: unreadable line']


def test_the_error_of_a_thread_has_its_event(caplog: pytest.LogCaptureFixture) -> None:
    modules_log._unhandled_in_thread(threading.ExceptHookArgs((KeyError, KeyError("x"), None, None)))
    [record] = caplog.records
    assert record.__dict__["event.name"] == "remige.error.unhandled"


def test_a_thread_exiting_with_sys_exit_is_not_an_error() -> None:
    with log_lines("remige") as lines:
        modules_log._unhandled_in_thread(threading.ExceptHookArgs((SystemExit, SystemExit(), None, None)))
        modules_log._unhandled_in_thread(threading.ExceptHookArgs((KeyError, None, None, None)))
    assert lines == ['ERROR Unhandled error in thread "?": KeyError']


def test_ctrl_c_stays_python_s(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[type[BaseException]] = []
    monkeypatch.setattr(sys, "__excepthook__", lambda kind, error, tb: seen.append(kind))
    with log_lines("remige") as lines:
        modules_log._unhandled(KeyboardInterrupt, KeyboardInterrupt(), None)
    assert seen == [KeyboardInterrupt] and lines == []


def test_a_remige_error_is_only_its_message() -> None:
    assert modules_log.describe_error(ConfigError("APP_KEY is missing.")) == "APP_KEY is missing."
    assert modules_log.describe_error(RuntimeError("down")) == "RuntimeError: down"
    assert modules_log.describe_error(RuntimeError()) == "RuntimeError"


def test_a_hook_set_by_others_stays(monkeypatch: pytest.MonkeyPatch) -> None:
    def mine(*args: object) -> None: ...

    monkeypatch.setattr(sys, "excepthook", mine)
    monkeypatch.setattr(threading, "excepthook", mine)
    Application(config=Config({}))
    assert sys.excepthook is mine and threading.excepthook is mine


def test_python_s_hooks_become_remige_s(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "excepthook", sys.__excepthook__)
    monkeypatch.setattr(threading, "excepthook", threading.__excepthook__)
    Application(config=Config({}))
    Application(config=Config({}))  # a second time: nothing changes
    assert sys.excepthook is modules_log._unhandled
    assert threading.excepthook is modules_log._unhandled_in_thread


def test_the_hook_writes_critical_with_the_traceback(caplog: pytest.LogCaptureFixture) -> None:
    error = RuntimeError("service down")
    try:
        raise error
    except RuntimeError:
        modules_log._unhandled(RuntimeError, error, error.__traceback__)
    [record] = caplog.records
    assert (record.levelname, record.name) == ("CRITICAL", "remige")
    assert record.getMessage() == "Unhandled error, the program stops: RuntimeError: service down"
    assert isinstance(record.exc_info, tuple) and record.exc_info[1] is error
    assert record.__dict__["event.name"] == "remige.error.unhandled"


# -- channels ----------------------------------------------------------------------------------

FORMAT = "%(levelname)s %(name)s: %(message)s"
TODAY = date.today()


def dated(file: Path, day: date = TODAY) -> Path:
    """The ``daily`` file for ``day``: ``app.log`` → ``app-2026-12-15.log``."""
    return file.with_name(f"{file.stem}-{day.isoformat()}{file.suffix}")


def write(app: Application) -> None:
    app.resolve(logging.Logger).debug("detail")
    app.resolve(logging.Logger).info("order confirmed")
    logging.getLogger("remige.mail").warning("slow server")
    logging.getLogger("remige.queue").error("job failed")


def test_console_and_daily_with_their_level(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    file = tmp_path / "logs" / "app.log"  # the folder isn't there: it creates it
    settings = {
        "APP_NAME": "shop",
        "LOG_LEVEL": "INFO",
        "LOG_CHANNELS": "console,daily:WARNING",
        "LOG_FILE": str(file),
        "LOG_FORMAT": FORMAT,
    }
    with unconfigured_logging():
        app = Application(config=Config(settings))
        write(app)
    configure_logging(Config({}))  # closes the file

    assert capsys.readouterr().out == (
        "INFO shop: order confirmed\nWARNING remige.mail: slow server\nERROR remige.queue: job failed\n"
    )
    assert dated(file).read_text() == "WARNING remige.mail: slow server\nERROR remige.queue: job failed\n"
    assert not file.exists()  # daily writes only to the dated files


def test_the_level_of_a_channel_can_be_lower_than_log_level(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file = tmp_path / "app.log"
    settings = {
        "LOG_LEVEL": "WARNING",
        "LOG_CHANNELS": " Console , file:debug ",  # spaces and case don't matter
        "LOG_FILE": str(file),
        "LOG_FORMAT": FORMAT,
    }
    with unconfigured_logging():
        app = Application(config=Config(settings))
        write(app)
    configure_logging(Config({}))

    assert app.resolve(logging.Logger).level == logging.DEBUG  # lets through what file needs
    assert capsys.readouterr().out == "WARNING remige.mail: slow server\nERROR remige.queue: job failed\n"
    assert file.read_text().splitlines() == [
        "DEBUG app: detail",
        "INFO app: order confirmed",
        "WARNING remige.mail: slow server",
        "ERROR remige.queue: job failed",
    ]


def test_empty_settings_count_as_not_written(capsys: pytest.CaptureFixture[str]) -> None:
    empty = {"LOG_CHANNELS": "", "LOG_FILE": "", "LOG_LEVEL": "", "LOG_FORMAT": "", "LOG_RETENTION_DAYS": ""}
    with unconfigured_logging():
        app = Application(config=Config({"APP_NAME": "shop", **empty}))
        app.resolve(logging.Logger).debug("as without the lines")

    # the terminal, DEBUG in development, the usual format, and no file
    assert re.fullmatch(r"[\d:, -]+ DEBUG    shop: as without the lines\n", capsys.readouterr().out)
    assert modules_log.where_errors_go() == (True, [])


def test_null_turns_the_log_off(capsys: pytest.CaptureFixture[str]) -> None:
    with unconfigured_logging():
        app = Application(config=Config({"LOG_CHANNELS": "null"}))
        write(app)
    # nothing, not even on standard error: without an output Python would print the errors there
    assert capsys.readouterr() == ("", "")


def test_an_extra_comma_does_no_harm(capsys: pytest.CaptureFixture[str]) -> None:
    with unconfigured_logging():
        app = Application(config=Config({"LOG_CHANNELS": "console,,", "LOG_FORMAT": FORMAT}))
        app.resolve(logging.Logger).info("once")
    assert capsys.readouterr().out == "INFO app: once\n"


@pytest.mark.parametrize(
    ("settings", "error"),
    [
        (
            {"LOG_CHANNELS": "cosole"},
            "LOG_CHANNELS: invalid channel 'cosole'. Allowed: console, file, daily, null.",
        ),
        ({"LOG_CHANNELS": "console,console:ERROR"}, "LOG_CHANNELS: the channel console appears twice."),
        (
            {"LOG_CHANNELS": "null,console"},
            "LOG_CHANNELS: null turns the log off, it can't go with other channels.",
        ),
        ({"LOG_CHANNELS": "daily"}, "LOG_CHANNELS contains daily: set LOG_FILE, the file to write to"),
        ({"LOG_CHANNELS": "console,file"}, "LOG_CHANNELS contains file: set LOG_FILE"),
        (
            {"LOG_CHANNELS": "console,daily:NOTICE", "LOG_FILE": "app.log"},
            "LOG_CHANNELS: invalid level 'NOTICE' for daily. Allowed: DEBUG, INFO, WARNING, ERROR, CRITICAL.",
        ),
        ({"LOG_CHANNELS": "console:"}, "LOG_CHANNELS: invalid level '' for console."),
        ({"LOG_RETENTION_DAYS": "0"}, "LOG_RETENTION_DAYS must be at least 1 (today's file)."),
        (
            {"LOG_RETENTION_DAYS": "a month"},
            "'LOG_RETENTION_DAYS' must be an integer, not 'a month'.",
        ),
    ],
)
def test_a_wrong_channel_stops_the_startup(settings: dict[str, str], error: str) -> None:
    with pytest.raises(ConfigError, match=re.escape(error)):
        Application(config=Config(settings))


def test_an_error_in_the_channels_leaves_no_file(tmp_path: Path) -> None:
    file = tmp_path / "app.log"
    config = Config({"LOG_CHANNELS": "file,daily:LOTS", "LOG_FILE": str(file)})
    with pytest.raises(ConfigError):
        Application(config=config)
    assert list(tmp_path.iterdir()) == []  # everything is checked before opening a file


def test_an_impossible_folder_stops_the_startup(tmp_path: Path) -> None:
    (tmp_path / "logs").write_text("I'm a file, not a folder")
    config = Config({"LOG_FILE": str(tmp_path / "logs" / "app.log")})
    with pytest.raises(ConfigError, match="LOG_FILE: can't create the folder '.*logs'"):
        Application(config=config)


def test_daily_without_lines_creates_no_file(tmp_path: Path) -> None:
    file = tmp_path / "app.log"
    configure_logging(Config({"LOG_CHANNELS": "daily", "LOG_FILE": str(file)}))
    assert list(tmp_path.iterdir()) == []


def test_daily_keeps_quiet_if_logging_is_already_configured(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    file = tmp_path / "app.log"
    app = Application(config=Config({"LOG_CHANNELS": "daily", "LOG_FILE": str(file)}))
    app.resolve(logging.Logger).warning("goes to pytest")
    assert list(tmp_path.iterdir()) == []
    assert caplog.messages == ["goes to pytest"]


def record_on(day: date, text: str) -> logging.LogRecord:
    record = logging.LogRecord("app", logging.INFO, __file__, 1, text, None, None)
    record.created = datetime.combine(day, datetime.min.time()).timestamp() + 3600
    return record


def test_daily_at_midnight_moves_to_the_next_day_s_file(tmp_path: Path) -> None:
    file = tmp_path / "app.log"
    tomorrow = TODAY + timedelta(days=1)
    handler = modules_log._DailyFileHandler(str(file), 14)
    handler.setFormatter(logging.Formatter("%(message)s"))
    handler.handle(record_on(TODAY, "before midnight"))
    handler.handle(record_on(tomorrow, "after midnight"))
    handler.handle(record_on(TODAY, "late"))  # a slow thread: it doesn't go back to yesterday's file
    handler.close()

    assert dated(file).read_text() == "before midnight\n"
    assert dated(file, tomorrow).read_text() == "after midnight\nlate\n"
    assert handler.path == str(dated(file, tomorrow))


def test_daily_deletes_the_files_older_than_the_days_to_keep(tmp_path: Path) -> None:
    file = tmp_path / "app.log"
    for days_ago in range(5):
        dated(file, TODAY - timedelta(days=days_ago)).write_text("old\n")
    others = ["app.log", "app-2026-13-45.log", "other-2020-01-01.log", "app-2020-01-01.txt"]
    for name in others:
        (tmp_path / name).write_text("not from daily\n")

    handler = modules_log._DailyFileHandler(str(file), 3)  # today, yesterday and the day before
    remaining = sorted(f.name for f in tmp_path.iterdir())
    assert remaining == sorted([*others, *(dated(file, TODAY - timedelta(days=n)).name for n in range(3))])

    handler.setFormatter(logging.Formatter("%(message)s"))
    handler.handle(record_on(TODAY + timedelta(days=1), "tomorrow"))  # the day changes: one more goes
    handler.close()
    assert not dated(file, TODAY - timedelta(days=2)).exists()
    assert dated(file, TODAY - timedelta(days=1)).exists()


@pytest.mark.parametrize(
    ("settings", "where"),
    [
        ({}, (True, [])),
        ({"LOG_CHANNELS": "console:CRITICAL"}, (False, [])),
        ({"LOG_LEVEL": "CRITICAL"}, (False, [])),
        ({"LOG_CHANNELS": "null"}, (False, [])),
        ({"LOG_CHANNELS": "file,daily", "LOG_FILE": "LOG"}, (False, ["LOG", "DAILY"])),
        ({"LOG_CHANNELS": "console:ERROR,file", "LOG_FILE": "LOG"}, (True, ["LOG"])),
    ],
)
def test_where_errors_go(tmp_path: Path, settings: dict[str, str], where: tuple[bool, list[str]]) -> None:
    file = str(tmp_path / "app.log")
    settings = {key: value.replace("LOG", file) for key, value in settings.items()}
    configure_logging(Config(settings))
    expected = [file if f == "LOG" else str(dated(Path(file))) for f in where[1]]
    assert modules_log.where_errors_go() == (where[0], expected)


# -- format ------------------------------------------------------------------------------------


def json_lines(capsys: pytest.CaptureFixture[str]) -> list[dict[str, Any]]:
    return [json.loads(line) for line in capsys.readouterr().out.splitlines()]


def test_in_json_a_line_has_the_opentelemetry_fields(capsys: pytest.CaptureFixture[str]) -> None:
    settings = {"APP_NAME": "shop", "APP_ENV": "production", "LOG_FORMAT": "json"}
    with unconfigured_logging():
        app = Application(config=Config(settings))
        app.resolve(logging.Logger).warning("Low stock: %s pieces", 3)

    [line] = json_lines(capsys)
    assert datetime.fromisoformat(line.pop("timestamp")).utcoffset() is not None  # with the time zone
    attributes = line.pop("attributes")
    assert line == {
        "severity_text": "WARNING",
        "severity_number": 13,
        "body": "Low stock: 3 pieces",
        "resource": {
            "service.name": "shop",
            "deployment.environment.name": "production",
            "process.pid": os.getpid(),
        },
    }
    assert attributes == {
        "logger": "shop",
        "code.function.name": "test_in_json_a_line_has_the_opentelemetry_fields",
        "code.file.path": __file__,
        "code.line.number": attributes["code.line.number"],
        "thread.name": "MainThread",
    }


def test_in_json_the_extra_fields_go_in_the_attributes(capsys: pytest.CaptureFixture[str]) -> None:
    with unconfigured_logging():
        app = Application(config=Config({"LOG_FORMAT": "JSON"}))  # upper or lower case
        app.resolve(logging.Logger).info(
            "Order confirmed", extra={"order_id": 42, "total": 99.9, "day": date(2026, 12, 15)}
        )

    [line] = json_lines(capsys)
    assert line["body"] == "Order confirmed"
    assert line["attributes"]["order_id"] == 42
    assert line["attributes"]["total"] == 99.9
    assert line["attributes"]["day"] == "2026-12-15"  # JSON has no dates: it becomes text
    assert line["resource"]["service.name"] == "app"
    assert line["resource"]["deployment.environment.name"] == "local"


def test_in_json_the_error_and_the_traceback_stay_in_the_same_line(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with unconfigured_logging():
        app = Application(config=Config({"LOG_FORMAT": "json"}))
        try:
            raise ConfigError("APP_KEY is missing.")
        except ConfigError:
            app.resolve(logging.Logger).exception("Startup failed")
        try:
            raise ValueError("unreadable line")
        except ValueError:
            logging.getLogger("remige").critical("Stopped", stack_info=True, exc_info=True)

    error, critical = json_lines(capsys)  # two lines, not one per line of the traceback
    assert (error["severity_text"], error["severity_number"]) == ("ERROR", 17)
    assert error["attributes"]["exception.type"] == "remige.exceptions.ConfigError"
    assert error["attributes"]["exception.message"] == "APP_KEY is missing."
    assert error["attributes"]["exception.stacktrace"].startswith("Traceback (most recent call last):")
    assert critical["severity_number"] == 21
    assert critical["attributes"]["exception.type"] == "ValueError"
    assert critical["attributes"]["code.stacktrace"].startswith("Stack (most recent call last):")


@pytest.mark.parametrize(
    ("level", "number"),
    [
        (logging.DEBUG, 5),
        (5, 5),
        (logging.INFO, 9),
        (25, 9),
        (logging.WARNING, 13),
        (logging.ERROR, 17),
        (60, 21),
    ],
)
def test_the_opentelemetry_severity_number(level: int, number: int) -> None:
    assert modules_log._severity_number(level) == number


def test_text_is_the_default_format(capsys: pytest.CaptureFixture[str]) -> None:
    with unconfigured_logging():
        app = Application(config=Config({"LOG_FORMAT": " Text "}))
        app.resolve(logging.Logger).info("Order confirmed", extra={"order_id": 42})
    # extra doesn't show in the text: who doesn't use JSON notices nothing
    assert re.fullmatch(r"[\d:, -]+ INFO     app: Order confirmed\n", capsys.readouterr().out)


@pytest.mark.parametrize("log_format", ["jsn", "%(levelname"])
def test_a_wrong_format_stops_the_startup(log_format: str) -> None:
    error = f"Invalid LOG_FORMAT '{log_format}'. Allowed: text, json, or a logging format"
    with pytest.raises(ConfigError, match=re.escape(error)):
        Application(config=Config({"LOG_FORMAT": log_format}))
