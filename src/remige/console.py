"""Class-based CLI: every command is a subclass of :class:`Command`.

Every command runs inside an isolated scope, and declares its dependencies in the
constructor like any other service::

    class UsersReportCommand(Command):
        name = "report:users"
        help = "Show how many users signed up in the last few days"

        def __init__(self, users: UserRepository) -> None:
            self.users = users

        @classmethod
        def configure(cls, parser: argparse.ArgumentParser) -> None:
            parser.add_argument("--days", type=int, default=7)

        def handle(self, args: argparse.Namespace) -> int:
            print(self.users.signed_up_in_the_last(args.days))
            return 0

    app.console.add(UsersReportCommand)   # usually in a provider's boot()

Commands run with the ``remige`` command, installed with the package, which finds your
application in ``bootstrap/app.py``; see :func:`main`::

    remige report:users --days 30
    remige migrate
    remige make:migration create_users_table
"""

from __future__ import annotations

import argparse
import inspect
import logging
import os
import sys
from collections.abc import Awaitable
from typing import TYPE_CHECKING, Any, ClassVar

from . import _trace
from .exceptions import RemigeError

if TYPE_CHECKING:
    from .application import Application
    from .config import Config


class Command:
    """Base class of CLI commands.

    Class attributes:
        name: the name that invokes the command (e.g. ``"report:users"``).
        help: the description shown by ``--help``.

    Override :meth:`handle` (``async def`` works too) and, for options and arguments,
    :meth:`configure`. The value ``handle`` returns is the exit code: ``None``
    means ``0``.
    """

    name: ClassVar[str]
    help: ClassVar[str] = ""

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        """Declare the command's arguments and options with ``argparse``."""

    def handle(self, args: argparse.Namespace) -> int | None | Awaitable[int | None]:
        """Run the command. Dependencies come in through the constructor."""
        raise NotImplementedError(f"{type(self).__name__} must implement handle().")


class ConsoleApp:
    """The application's CLI."""

    def __init__(self, app: Application, prog: str | None = None) -> None:
        self.app = app
        self.prog = prog
        #: ``True`` for the ``remige`` command: the help also shows ``--app``.
        self.app_option = False
        #: ``True`` for the ``remige`` command: an ``async`` command closes the app's services
        #: (``app.shutdown_async()``) in its own event loop, before the loop closes.
        self.shutdown_async = False
        self.commands: dict[str, type[Command]] = {}

    def add(self, *commands: type[Command]) -> None:
        """Register one or more commands."""
        for command in commands:
            name = getattr(command, "name", None)
            if not name:
                raise TypeError(f"The command {command.__qualname__} must define the `name` attribute.")
            if name in self.commands and self.commands[name] is not command:
                raise ValueError(f"A command named '{name}' already exists.")
            self.commands[name] = command

    def run(self, argv: list[str] | None = None) -> int:
        """Run the requested command and return the exit code.

        ``0`` on success (or with ``--help`` and ``--version``), ``2`` for an invalid command
        or arguments (the ``argparse`` convention), otherwise the value of ``handle``.
        Without a command it shows the help.
        """
        argv = list(sys.argv[1:] if argv is None else argv)
        if argv and not argv[0].startswith("-") and argv[0] not in self.commands:
            return self._unknown(argv[0])
        parser = self._parser()
        try:
            args = parser.parse_args(argv)
        except SystemExit as exc:  # --help, --version or invalid arguments: argparse exits by itself
            return exc.code if isinstance(exc.code, int) else 0

        command_cls: type[Command] | None = self.commands.get(args.command) if args.command else None
        if command_cls is None:
            parser.print_help()
            return 0

        # The command runs in an isolated scope: constructor and handle see the same scoped services.
        if inspect.iscoroutinefunction(command_cls.handle):
            import asyncio  # only here: asyncio costs ~50 ms and only async commands need it

            result = asyncio.run(self._run_async(command_cls, args))
        else:
            result = self.app.run_in_context(self._handle, command_cls, args)
        return result if isinstance(result, int) else 0

    async def _run_async(self, command_cls: type[Command], args: argparse.Namespace) -> Any:
        try:
            return await self.app.run_in_context_async(self._handle_async, command_cls, args)
        finally:
            if self.shutdown_async:
                # in the command's own event loop: the async pools are bound to it
                await self.app.shutdown_async()

    def _handle(self, command_cls: type[Command], args: argparse.Namespace) -> Any:
        return self.app.resolve(command_cls).handle(args)

    async def _handle_async(self, command_cls: type[Command], args: argparse.Namespace) -> Any:
        result = self.app.resolve(command_cls).handle(args)
        return await result if inspect.isawaitable(result) else result

    @property
    def _program(self) -> str:
        """The program name, for the usage line and hints (e.g. ``remige``)."""
        return (self.prog or os.path.basename(sys.argv[0]) or "remige").split()[0]

    def _unknown(self, name: str) -> int:
        import difflib

        print(f"Unknown command '{name}'.", file=sys.stderr)
        similar = difflib.get_close_matches(name, self.commands, n=3, cutoff=0.6)
        if similar:
            print(f"Did you mean: {', '.join(similar)}", file=sys.stderr)
        print(f"Available commands: {self._program} --help", file=sys.stderr)
        return 2

    def _parser(self) -> argparse.ArgumentParser:
        from . import __version__

        prog = self.prog or self._program
        parser = _Parser(
            prog=prog,
            usage=f"{prog} <command> [arguments] [options]",
            description=f"Remige {__version__}: the application's commands.",
            epilog=self._command_list(),
        )
        parser.add_argument(
            "-V",
            "--version",
            action="version",
            version=f"Remige {__version__}",
            help="show the version and exit",
        )
        if self.app_option:
            parser.add_argument(
                "--app",
                metavar="MODULE:VARIABLE",
                help="the application to use (default: bootstrap/app.py, app.py or main.py)",
            )
        subparsers = parser.add_subparsers(dest="command", metavar="<command>", help=argparse.SUPPRESS)
        for name, command in sorted(self.commands.items()):
            sub = subparsers.add_parser(name, prog=f"{self._program} {name}", description=command.help)
            command.configure(sub)
        return parser

    def _command_list(self) -> str:
        """The commands, grouped by prefix (``db:``, ``make:``, ``migrate``...)."""
        import shutil
        import textwrap

        if not self.commands:
            return "No commands registered."
        groups: dict[str, list[str]] = {}
        for name in sorted(self.commands):  # "migrate" and "migrate:status" together, in the migrate group
            groups.setdefault(name.split(":")[0], []).append(name)
        # a lone command without a prefix (e.g. "serve") goes under general
        general = [prefix for prefix, names in groups.items() if names == [prefix]]
        ordered = [("general", general)] if general else []
        ordered += [(prefix, names) for prefix, names in groups.items() if prefix not in general]
        width = max(len(name) for name in self.commands) + 4
        columns = max(60, min(shutil.get_terminal_size().columns, 100))
        lines = ["commands:"]
        for title, names in ordered:
            lines.append(f" {title}")
            for name in names:
                help_text = self.commands[name].help or ""
                wrapped = textwrap.wrap(help_text, columns - width - 2) or [""]
                lines.append(f"  {name:<{width}}{wrapped[0]}".rstrip())
                lines.extend(f"  {'':<{width}}{rest}" for rest in wrapped[1:])
        lines += ["", f"Help on a command: {self._program} <command> --help"]
        return "\n".join(lines)


class _Parser(argparse.ArgumentParser):
    """An ``ArgumentParser`` that shows the description and the command list as they are."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs.setdefault("formatter_class", argparse.RawDescriptionHelpFormatter)
        super().__init__(*args, **kwargs)
        self._positionals.title = "arguments"


def production_confirmed(config: Config) -> bool:
    """Outside production it asks nothing; with ``APP_ENV=production`` it asks for confirmation.

    Without a terminal (an automated deploy) it cannot ask: it refuses, and ``--force`` is needed.
    """
    if config.get_str("APP_ENV", "local").lower() != "production":
        return True
    if not sys.stdin.isatty():
        print("This is production (APP_ENV=production): use --force to go ahead.")
        return False
    answer = input("This is production (APP_ENV=production). Go ahead? [y/N] ")
    return answer.strip().lower() in ("y", "yes")


#: where ``remige`` looks for the application, when ``--app`` or ``REMIGE_APP`` doesn't name one.
APP_CANDIDATES: tuple[str, ...] = ("bootstrap.app:app", "app:app", "main:app")


def main(argv: list[str] | None = None) -> int:
    """The ``remige`` command: load the application and run the requested command.

    The application is, in order:

    1. the one named with ``remige --app module:variable ...``;
    2. the one in the ``REMIGE_APP`` environment variable (same format);
    3. the first one found among ``bootstrap/app.py``, ``app.py`` and ``main.py`` in the
       current folder, in an ``app`` variable.

    If there is none, ``remige`` doesn't make one up: outside a project only ``remige new``
    (it creates a project, so it loads no application), ``--help`` and ``--version`` work;
    every other command raises :class:`ApplicationNotFound`.

    A command that fails writes ``ERROR Command X failed: ...`` to the log and exits with
    exit code ``1``: without a traceback for a Remige error (the message says what to do),
    with the traceback for any other. An error before the application exists (not found, a
    wrong ``.env``) is an ``Error: ...`` message on standard error: the log isn't on yet.

    At the end, even after an error, it closes the application's services (``app.shutdown()``):
    the database pool, the SMTP connection kept open by ``MAIL_KEEPALIVE``...
    """
    from .application import Application
    from .config import Config

    args = list(sys.argv[1:] if argv is None else argv)
    target = os.environ.get("REMIGE_APP")
    if args[:1] == ["--app"] and len(args) >= 2:
        target, args = args[1], args[2:]
    elif args and args[0].startswith("--app="):
        target, args = args[0].removeprefix("--app="), args[1:]

    from .scaffold import NewCommand

    if args[:1] == ["new"]:  # creates a project: there is no application to load (and none is needed)
        return NewCommand.main(args[1:])

    try:
        try:
            app = load_app(target)
        except ApplicationNotFound:
            if args not in ([], ["-h"], ["--help"], ["--version"]):
                raise
            # outside a project: the help shows only `new`, without any module
            app = Application(config=Config({}))
        app.console.prog = "remige"
        app.console.app_option = True
        app.console.shutdown_async = True
        if NewCommand.name not in app.console.commands:
            app.console.add(NewCommand)  # so that remige --help shows it
        try:
            # every command is a story in the log (trace_id): the jobs it queues carry it on
            with _trace.traced():
                try:
                    return app.console.run(args)
                except Exception as exc:  # noqa: BLE001 - a failing command: to the log, and exit 1
                    return _failed(args, exc)
        finally:
            app.shutdown()  # after an async command there is nothing left to close
    except RemigeError as exc:  # before the application exists: the log isn't on yet
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _failed(args: list[str], exc: Exception) -> int:
    """Log that the command failed; if the log doesn't go to the terminal, say where to look.

    A Remige error has a message that explains what to do: no traceback. Any other error
    (a bug, the database...) has the traceback, to find the spot. If no channel writes the
    line (``LOG_CHANNELS=null``, or ``CRITICAL`` channels), the message goes to standard
    error: a failed command is never left without an explanation.
    """
    from .modules.log import _REMIGE_LOGGER, _describe_error, _where_errors_go

    name = next((arg for arg in args if not arg.startswith("-")), "?")
    trace = not isinstance(exc, RemigeError) and exc
    logging.getLogger(_REMIGE_LOGGER).error(
        "Command %s failed: %s",
        name,
        _describe_error(exc),
        exc_info=trace,
        extra={"event.name": "remige.command.failed", "remige.command.name": name},
    )
    on_console, files = _where_errors_go()
    if logging.getLogger().handlers:  # your own logging: Remige doesn't know where it writes
        print("Command failed: the details are in the log.", file=sys.stderr)
    elif on_console:
        pass  # the line is already on the terminal
    elif files:
        print(f"Command failed: the details are in the log ({', '.join(files)}).", file=sys.stderr)
    else:
        print(f"Command failed: {_describe_error(exc)}", file=sys.stderr)
    return 1


class ApplicationNotFound(RemigeError):
    """There is no Remige application in the current folder (e.g. it isn't a project)."""


def load_app(target: str | None = None) -> Application:
    """Find the application for the ``remige`` command (see :func:`main`).

    Raises:
        ApplicationNotFound: if it isn't in any of the places it looks.
    """
    import importlib

    from .application import Application
    from .exceptions import ConfigError

    cwd = os.getcwd()
    if cwd not in sys.path:
        sys.path.insert(0, cwd)  # the project's modules are in the current folder

    if target is not None:
        module_name, _, attr = target.partition(":")
        try:
            module = importlib.import_module(module_name)
        except ModuleNotFoundError as exc:
            raise ConfigError(f"Application '{target}' not found: {exc}.") from None
        app = getattr(module, attr or "app", None)
        if not isinstance(app, Application):
            raise ConfigError(f"'{target}' is not a Remige Application.")
        return app

    for candidate in APP_CANDIDATES:
        module_name, _, attr = candidate.partition(":")
        try:
            module = importlib.import_module(module_name)
        except ModuleNotFoundError as exc:
            if exc.name is not None and module_name.startswith(exc.name):
                continue  # the file isn't there: try the next one
            raise  # the file is there but imports something missing: a real error
        app = getattr(module, attr, None)
        if isinstance(app, Application):
            return app

    places = ", ".join(f"{candidate.split(':')[0].replace('.', '/')}.py" for candidate in APP_CANDIDATES)
    raise ApplicationNotFound(
        f"No application found in this folder (looked for: {places}, with an `app` variable)."
        "\nCreate a project with `remige new`, or name your application with "
        "`remige --app module:app`."
    )
