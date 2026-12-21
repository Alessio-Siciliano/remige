"""The CLI: class-based commands (argparse, DI in the constructor, one scope per command), the help
and the ``remige`` command, which finds the application and runs the commands."""

from __future__ import annotations

import argparse
import asyncio
import subprocess
import sys
from collections.abc import Callable, Iterator
from datetime import date
from pathlib import Path

import pytest

import remige
from remige import Application, Command, Config
from remige.console import ApplicationNotFound, load_app, main, production_confirmed
from remige.modules.database import DatabaseProvider
from remige.modules.log import _configure_logging

from .helpers import FakeResource, unconfigured_logging


class Connection(FakeResource):
    pass


class Recorder:
    """Collects what the commands do, to check it in the tests."""

    def __init__(self) -> None:
        self.lines: list[str] = []


class GreetCommand(Command):
    name = "greet"
    help = "Greet someone"

    def __init__(self, recorder: Recorder, db: Connection) -> None:
        self.recorder = recorder
        self.db = db

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("name")
        parser.add_argument("--times", type=int, default=1)

    def handle(self, args: argparse.Namespace) -> int:
        self.recorder.lines.extend([f"hello {args.name}"] * args.times)
        return 0


class FailsCommand(Command):
    name = "fails"

    def handle(self, args: argparse.Namespace) -> int:
        return 3


class AsyncCommand(Command):
    name = "async"

    def __init__(self, recorder: Recorder) -> None:
        self.recorder = recorder

    async def handle(self, args: argparse.Namespace) -> None:
        await asyncio.sleep(0)
        self.recorder.lines.append("async")


class NoName(Command):
    pass


class NoHandle(Command):
    name = "no-handle"


class SameNameAsNoHandle(Command):
    name = "no-handle"


@pytest.fixture
def recorder() -> Recorder:
    return Recorder()


@pytest.fixture
def app(app: Application, recorder: Recorder) -> Application:
    """The shared empty ``Application``, with the recorder, the scoped connection and the test commands."""
    app.instance(Recorder, recorder)
    app.scoped(Connection)
    app.console.add(GreetCommand, FailsCommand, AsyncCommand)
    return app


@pytest.fixture
def run(app: Application, capsys: pytest.CaptureFixture[str]) -> Callable[..., int]:
    """Runs the console with the given arguments; ``capsys`` keeps stdout and stderr out."""

    def _run(*argv: str) -> int:
        return app.console.run(list(argv))

    return _run


def test_command_with_arguments_and_options(run: Callable[..., int], recorder: Recorder) -> None:
    assert run("greet", "Ada", "--times", "2") == 0
    assert recorder.lines == ["hello Ada", "hello Ada"]


def test_command_runs_inside_a_scope(run: Callable[..., int]) -> None:
    run("greet", "Ada")
    assert FakeResource.closed == [1]  # the scoped connection is closed at the end of the command


def test_exit_code_returned_by_handle(run: Callable[..., int]) -> None:
    assert run("fails") == 3


def test_async_command(run: Callable[..., int], recorder: Recorder) -> None:
    assert run("async") == 0
    assert recorder.lines == ["async"]


@pytest.mark.parametrize(
    "argv",
    [("missing",), ("greet",)],  # unknown command; `greet` without `name`
    ids=["unknown-command", "missing-argument"],
)
def test_unknown_command_or_missing_arguments_return_2(
    run: Callable[..., int], argv: tuple[str, ...]
) -> None:
    assert run(*argv) == 2


@pytest.mark.parametrize(
    "argv", [("--help",), (), ("greet", "--help")], ids=["help", "empty", "command-help"]
)
def test_help_returns_0(run: Callable[..., int], argv: tuple[str, ...]) -> None:
    assert run(*argv) == 0


def test_command_without_name_is_rejected(app: Application) -> None:
    with pytest.raises(TypeError):
        app.console.add(NoName)


def test_command_without_handle() -> None:
    with pytest.raises(NotImplementedError):
        NoHandle().handle(argparse.Namespace())


def test_two_commands_with_the_same_name(app: Application) -> None:
    app.console.add(NoHandle)
    app.console.add(NoHandle)  # the same class twice is allowed
    with pytest.raises(ValueError):
        app.console.add(SameNameAsNoHandle)


# -- the help ---------------------------------------------------------------------------------


class MigrateCommand(Command):
    name = "migrate"
    help = "Run the migrations"

    def handle(self, args: argparse.Namespace) -> None:
        pass


class MigrateStatusCommand(MigrateCommand):
    name = "migrate:status"
    help = "Show the migrations " + "that ran and that are still to run, " * 6


def _help(app: Application, capsys: pytest.CaptureFixture[str], *argv: str) -> str:
    assert app.console.run(list(argv)) == 0
    return capsys.readouterr().out


def test_help_with_grouped_commands(app: Application, capsys: pytest.CaptureFixture[str]) -> None:
    app.console.add(MigrateCommand, MigrateStatusCommand)
    app.console.prog = "remige"
    output = _help(app, capsys, "--help")
    assert output.startswith("usage: remige <command> [arguments] [options]\n\nRemige ")
    assert "  -h, --help " in output and "  -V, --version " in output
    assert "--app" not in output  # only for the remige command
    lines = output[output.index("commands:") :].splitlines()
    # commands without a prefix under "general", "migrate" in its own group; long descriptions wrap
    assert lines[:4] == [
        "commands:",
        " general",
        "  async",
        "  fails",
    ]
    assert lines[lines.index(" migrate") + 1].startswith("  migrate           Run the migrations")
    assert lines[lines.index(" migrate") + 3].startswith("                    ")
    assert lines[-1] == "Help on a command: remige <command> --help"
    assert _help(app, capsys) == output  # without a command: the help


def test_help_without_commands(capsys: pytest.CaptureFixture[str]) -> None:
    from remige import Application as App

    assert "No commands registered." in _help(App(), capsys, "--help")


def test_version(app: Application, capsys: pytest.CaptureFixture[str]) -> None:
    from remige import __version__

    assert _help(app, capsys, "--version") == f"Remige {__version__}\n"
    assert _help(app, capsys, "-V") == f"Remige {__version__}\n"


def test_help_of_a_command(app: Application, capsys: pytest.CaptureFixture[str]) -> None:
    app.console.prog = "remige"
    output = _help(app, capsys, "greet", "--help")
    assert output.startswith("usage: remige greet [-h] [--times TIMES] name\n\nGreet someone\n")
    assert "arguments:\n  name" in output and "options:\n  -h, --help" in output


def test_unknown_command_with_suggestion(app: Application, capsys: pytest.CaptureFixture[str]) -> None:
    app.console.prog = "remige"
    assert app.console.run(["greett"]) == 2
    assert capsys.readouterr().err == (
        "Unknown command 'greett'.\nDid you mean: greet\nAvailable commands: remige --help\n"
    )
    assert app.console.run(["xyz"]) == 2
    assert "Did you mean" not in capsys.readouterr().err


def test_argparse_errors(app: Application, capsys: pytest.CaptureFixture[str]) -> None:
    app.console.prog = "remige"
    assert app.console.run(["greet"]) == 2
    assert capsys.readouterr().err.endswith(
        "remige greet: error: the following arguments are required: name\n"
    )
    assert app.console.run(["greet", "Ada", "--times", "x"]) == 2
    assert "argument --times: invalid int value: 'x'" in capsys.readouterr().err
    assert app.console.run(["greet", "Ada", "extra"]) == 2
    assert "error: unrecognized arguments: extra" in capsys.readouterr().err


def test_program_name_from_argv(
    app: Application, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sys.argv", ["/usr/bin/my-cli"])
    assert app.console.run(["xyz"]) == 2
    assert "Available commands: my-cli --help" in capsys.readouterr().err


APP_PY = """
from remige import Application, Command, Config


class Hello(Command):
    name = "hello"

    def handle(self, args):
        print("hello from {where}")
        return 3


app = Application(config=Config({{}}))
app.console.add(Hello)
"""

MIGRATION = """
from remige.modules.database import Connection, Migration


class CreateUsers(Migration):
    def up(self, db: Connection) -> None:
        db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY)")

    def down(self, db: Connection) -> None:
        db.execute("DROP TABLE users")
"""


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """An empty project folder as the current folder; its modules are forgotten afterwards."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("REMIGE_APP", raising=False)
    monkeypatch.setattr(sys, "path", list(sys.path))
    before = set(sys.modules)
    yield tmp_path
    for name in set(sys.modules) - before:
        if name.split(".")[0] in ("app", "main", "bootstrap", "project"):
            del sys.modules[name]


def test_finds_bootstrap_app(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (project / "bootstrap").mkdir()
    (project / "bootstrap" / "__init__.py").write_text("")
    (project / "bootstrap" / "app.py").write_text(APP_PY.format(where="bootstrap"))
    assert main(["hello"]) == 3
    assert capsys.readouterr().out == "hello from bootstrap\n"


@pytest.mark.parametrize("file", ["app.py", "main.py"])
def test_finds_app_py_and_main_py(project: Path, capsys: pytest.CaptureFixture[str], file: str) -> None:
    (project / file).write_text(APP_PY.format(where=file))
    assert main(["hello"]) == 3
    assert capsys.readouterr().out == f"hello from {file}\n"


@pytest.mark.parametrize("how", ["--app", "--app=", "REMIGE_APP"])
def test_named_application(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    (project / "project.py").write_text(APP_PY.format(where="project").replace("app", "my_app"))
    if how == "--app":
        argv = ["--app", "project:my_app", "hello"]
    elif how == "--app=":
        argv = ["--app=project:my_app", "hello"]
    else:
        monkeypatch.setenv("REMIGE_APP", "project:my_app")
        argv = ["hello"]
    assert main(argv) == 3
    assert capsys.readouterr().out == "hello from project\n"


@pytest.mark.parametrize(
    ("target", "message"),
    [("does_not_exist:app", "not found"), ("project:other", "is not a Remige Application")],
)
def test_wrong_named_application(
    project: Path, capsys: pytest.CaptureFixture[str], target: str, message: str
) -> None:
    (project / "project.py").write_text(APP_PY.format(where="project"))
    assert main(["--app", target, "hello"]) == 1
    assert message in capsys.readouterr().err


def test_a_main_py_without_application_is_skipped(project: Path) -> None:
    (project / "main.py").write_text("app = 'not an Application'\n")
    with pytest.raises(ApplicationNotFound):
        load_app()


def test_a_real_error_in_the_app_file_is_not_hidden(project: Path) -> None:
    (project / "app.py").write_text("import module_that_does_not_exist\n")
    with pytest.raises(ModuleNotFoundError, match="module_that_does_not_exist"):
        load_app()


DB_APP_PY = """
from remige import Application, DatabaseProvider

app = Application(providers=[DatabaseProvider])
"""


def test_outside_a_project_no_command(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Without an application remige doesn't make one up: even with a .env, migrate doesn't run."""
    (project / ".env").write_text(f"DATABASE_URL=sqlite:///{project / 'db.sqlite3'}\n")
    assert main(["migrate"]) == 1
    error = capsys.readouterr().err
    assert error.startswith("Error: No application found in this folder")
    assert "bootstrap/app.py, app.py, main.py" in error
    assert "remige new" in error and "remige --app module:app" in error
    assert not (project / "db.sqlite3").exists()


@pytest.mark.parametrize("arguments", [[], ["--help"], ["-h"]])
def test_outside_a_project_the_help_shows_only_new(
    project: Path, capsys: pytest.CaptureFixture[str], arguments: list[str]
) -> None:
    assert main(arguments) == 0
    output = capsys.readouterr().out
    assert "new    Create a new project" in output
    assert "migrate" not in output


def test_outside_a_project_the_version(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--version"]) == 0
    assert remige.__version__ in capsys.readouterr().out


def test_with_an_app_that_enables_the_database_migrate_works(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / ".env").write_text(f"DATABASE_URL=sqlite:///{project / 'db.sqlite3'}\n")
    (project / "app.py").write_text(DB_APP_PY)
    (project / "database" / "migrations").mkdir(parents=True)
    (project / "database" / "migrations" / "2026_01_01_000000_create_users.py").write_text(MIGRATION)
    assert any(isinstance(p, DatabaseProvider) for p in load_app().providers)
    assert main(["migrate"]) == 0
    assert "Migrated: 2026_01_01_000000_create_users" in capsys.readouterr().out
    assert main(["migrate:status"]) == 0
    assert "batch 1" in capsys.readouterr().out


def test_remige_errors_are_messages_without_traceback(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / ".env").write_text("DATABASE_URL=mysql://db/app\n")  # no driver: ConfigError at startup
    (project / "app.py").write_text(DB_APP_PY)
    assert main(["migrate"]) == 1
    error = capsys.readouterr().err
    assert error.startswith("Error: ") and "mysql" in error


def test_help_shows_the_name_remige(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (project / "app.py").write_text(DB_APP_PY)
    assert main(["--help"]) == 0
    output = capsys.readouterr().out
    assert output.startswith("usage: remige <command> [arguments] [options]\n")
    assert "--app MODULE:VARIABLE" in output  # only for the remige command
    assert "migrate:fresh" in output
    assert output.endswith("Help on a command: remige <command> --help\n")


def test_python_m_remige(project: Path) -> None:
    (project / "app.py").write_text(DB_APP_PY)
    result = subprocess.run(
        [sys.executable, "-m", "remige", "--help"], capture_output=True, text=True, check=True, cwd=project
    )
    assert "make:migration" in result.stdout


def test_load_app_returns_an_application(project: Path) -> None:
    (project / "app.py").write_text(DB_APP_PY)
    assert isinstance(load_app(), Application)


APP_WITH_RESOURCES = """
import asyncio

from remige import Application, Command, Config


class Resource:
    def close(self) -> None:
        print("closed")


class AsyncResource:
    def __init__(self) -> None:
        self.loop = asyncio.get_running_loop()

    async def aclose(self) -> None:
        # in the same event loop it was created in, like an async database pool
        print("closed async", asyncio.get_running_loop() is self.loop)


class Use(Command):
    name = "use"

    def __init__(self, resource: Resource) -> None:
        pass

    def handle(self, args):
        print("done")


class UseAsync(Command):
    name = "use-async"

    def __init__(self, app: Application) -> None:
        self.app = app

    async def handle(self, args):
        self.app.resolve(AsyncResource)  # created inside the command's event loop
        print("done")


class Crash(Command):
    name = "crash"

    def __init__(self, resource: Resource) -> None:
        pass

    def handle(self, args):
        raise RuntimeError("broken")


app = Application(config=Config({}))
app.singleton(Resource)
app.singleton(AsyncResource)
app.console.add(Use, UseAsync, Crash)
"""


def test_remige_closes_the_services_at_the_end(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (project / "app.py").write_text(APP_WITH_RESOURCES)
    assert main(["use"]) == 0
    assert capsys.readouterr().out == "done\nclosed\n"


def test_remige_closes_async_services_in_the_command_loop(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / "app.py").write_text(APP_WITH_RESOURCES)
    assert main(["use-async"]) == 0
    assert capsys.readouterr().out == "done\nclosed async True\n"


def test_remige_closes_the_services_even_after_an_error(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / "app.py").write_text(APP_WITH_RESOURCES)
    assert main(["crash"]) == 1
    assert capsys.readouterr().out.endswith("closed\n")


def test_a_failing_command_logs_with_the_traceback(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (project / "app.py").write_text(APP_WITH_RESOURCES)
    with unconfigured_logging():  # as outside pytest: Remige's own output
        assert main(["crash"]) == 1
    output = capsys.readouterr()
    lines = output.out.splitlines()
    assert lines[0].endswith(" ERROR    remige: Command crash failed: RuntimeError: broken")
    assert lines[1] == "Traceback (most recent call last):"  # an arbitrary error: the spot is needed
    assert lines[-1] == "closed"
    assert output.err == ""  # the log already goes to the terminal: nothing to add


FAILING_APP = """
from remige import Application, Command, Config
from remige.exceptions import ConfigError


class Configure(Command):
    name = "configure"

    def handle(self, args):
        raise ConfigError("SERVICE_URL is missing: add it to .env.")


app = Application(config=Config({{"LOG_FILE": {file!r}, "LOG_FORMAT": "%(levelname)s %(message)s"}}))
app.console.add(Configure)
"""


def test_with_a_log_file_the_terminal_says_where_to_look(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file = project / "app.log"
    (project / "app.py").write_text(FAILING_APP.format(file=str(file)))
    try:
        with unconfigured_logging():
            assert main(["configure"]) == 1
    finally:
        _configure_logging(Config({}))  # the log goes back to standard output, for the other tests
    assert capsys.readouterr() == ("", f"Command failed: the details are in the log ({file}).\n")
    # a Remige error already explains what to do: no traceback
    assert file.read_text() == "ERROR Command configure failed: SERVICE_URL is missing: add it to .env.\n"


APP_WITH_CHANNELS = """
from remige import Application, Command, Config


class Crash(Command):
    name = "crash"

    def handle(self, args):
        raise RuntimeError("broken")


app = Application(config=Config({{"LOG_CHANNELS": {channels!r}, "LOG_FILE": "logs/app.log"}}))
app.console.add(Crash)
"""


def test_with_daily_the_terminal_names_today_s_file(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / "app.py").write_text(APP_WITH_CHANNELS.format(channels="daily"))
    try:
        with unconfigured_logging():
            assert main(["crash"]) == 1
    finally:
        _configure_logging(Config({}))
    today = f"logs/app-{date.today().isoformat()}.log"
    assert capsys.readouterr() == ("", f"Command failed: the details are in the log ({today}).\n")
    assert "Command crash failed: RuntimeError: broken" in (project / today).read_text()


def test_with_the_log_off_the_error_goes_to_standard_error(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / "app.py").write_text(APP_WITH_CHANNELS.format(channels="null"))
    with unconfigured_logging():
        assert main(["crash"]) == 1
    # no channel writes the line: the message isn't lost
    assert capsys.readouterr() == ("", "Command failed: RuntimeError: broken\n")


def test_with_your_own_logging_the_terminal_says_to_check_the_log(
    project: Path, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    (project / "app.py").write_text(APP_WITH_RESOURCES)  # pytest has configured the root logger
    assert main(["crash"]) == 1
    assert capsys.readouterr().err == "Command failed: the details are in the log.\n"
    [record] = [r for r in caplog.records if r.levelname == "ERROR"]
    assert record.getMessage() == "Command crash failed: RuntimeError: broken" and record.exc_info
    assert record.__dict__["event.name"] == "remige.command.failed"
    assert record.__dict__["remige.command.name"] == "crash"


def test_ctrl_c_in_a_command_is_not_an_error(project: Path) -> None:
    (project / "app.py").write_text(
        "from remige import Application, Command, Config\n"
        "class Stop(Command):\n"
        "    name = 'stop'\n"
        "    def handle(self, args):\n"
        "        raise KeyboardInterrupt\n"
        "app = Application(config=Config({}))\n"
        "app.console.add(Stop)\n"
    )
    with pytest.raises(KeyboardInterrupt):
        main(["stop"])


def test_console_run_closes_nothing(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """``app.console.run`` (e.g. in tests) leaves the services open: only ``remige`` closes them."""
    (project / "app.py").write_text(APP_WITH_RESOURCES)
    from remige.console import load_app

    app = load_app()
    assert app.console.run(["use"]) == 0
    assert app.console.run(["use-async"]) == 0
    assert capsys.readouterr().out == "done\ndone\n"


@pytest.mark.parametrize(("answer", "confirmed"), [("y", True), ("YES", True), ("sì", False), ("", False)])
def test_production_asks_for_y_or_yes(monkeypatch: pytest.MonkeyPatch, answer: str, confirmed: bool) -> None:
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _prompt: answer)
    assert production_confirmed(Config({"APP_ENV": "production"})) is confirmed
