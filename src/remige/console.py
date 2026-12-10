"""CLI a classi: ogni comando è una sottoclasse di :class:`Command`.

Ogni comando viene eseguito dentro uno scope isolato, e le sue dipendenze si
dichiarano nel costruttore come per qualsiasi servizio::

    class ReportUtentiCommand(Command):
        name = "report:utenti"
        help = "Mostra quanti utenti si sono registrati negli ultimi giorni"

        def __init__(self, utenti: UtenteRepository) -> None:
            self.utenti = utenti

        @classmethod
        def configure(cls, parser: argparse.ArgumentParser) -> None:
            parser.add_argument("--giorni", type=int, default=7)

        def handle(self, args: argparse.Namespace) -> int:
            print(self.utenti.registrati_negli_ultimi(args.giorni))
            return 0

    app.console.add(ReportUtentiCommand)   # di solito nel boot() di un provider

e si eseguono con il comando ``remige``, installato con il pacchetto, che trova la tua
applicazione in ``bootstrap/app.py``; vedi :func:`main`::

    remige report:utenti --giorni 30
    remige migrate
    remige make:migration create_users_table
"""

from __future__ import annotations

import argparse
import inspect
import os
import sys
from collections.abc import Awaitable
from typing import TYPE_CHECKING, Any, ClassVar

if TYPE_CHECKING:
    from .application import Application


class Command:
    """Classe base dei comandi CLI.

    Attributi di classe:
        name: il nome con cui si invoca il comando (es. ``"report:utenti"``).
        help: la descrizione mostrata da ``--help``.

    Ridefinisci :meth:`handle` (anche ``async def``) e, per opzioni e argomenti,
    :meth:`configure`. Il valore restituito da ``handle`` è l'exit code: ``None``
    vale ``0``.
    """

    name: ClassVar[str]
    help: ClassVar[str] = ""

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        """Dichiara argomenti e opzioni del comando con ``argparse``."""

    def handle(self, args: argparse.Namespace) -> int | None | Awaitable[int | None]:
        """Esegue il comando. Le dipendenze arrivano dal costruttore."""
        raise NotImplementedError(f"{type(self).__name__} deve implementare handle().")


class ConsoleApp:
    """Gestore della CLI dell'applicazione."""

    def __init__(self, app: Application, prog: str | None = None) -> None:
        self.app = app
        self.prog = prog
        self.commands: dict[str, type[Command]] = {}

    def add(self, *commands: type[Command]) -> None:
        """Registra uno o più comandi."""
        for command in commands:
            name = getattr(command, "name", None)
            if not name:
                raise TypeError(f"Il comando {command.__qualname__} deve definire l'attributo `name`.")
            if name in self.commands and self.commands[name] is not command:
                raise ValueError(f"Esiste già un comando chiamato '{name}'.")
            self.commands[name] = command

    def run(self, argv: list[str] | None = None) -> int:
        """Esegue il comando richiesto e restituisce l'exit code.

        ``0`` se va a buon fine (o con ``--help``), ``2`` per un comando o argomenti
        non validi (convenzione di ``argparse``), altrimenti il valore di ``handle``.
        """
        parser = self._parser()
        try:
            args = parser.parse_args(sys.argv[1:] if argv is None else argv)
        except SystemExit as exc:  # --help o argomenti non validi: argparse esce da solo
            return exc.code if isinstance(exc.code, int) else 0

        command_cls: type[Command] | None = self.commands.get(args.command) if args.command else None
        if command_cls is None:
            parser.print_help()
            return 0

        # Il comando gira in uno scope isolato: costruttore e handle vedono gli stessi servizi scoped.
        if inspect.iscoroutinefunction(command_cls.handle):
            import asyncio  # solo qui: asyncio pesa ~50 ms e serve solo ai comandi async

            result = asyncio.run(self.app.run_in_context_async(self._handle_async, command_cls, args))
        else:
            result = self.app.run_in_context(self._handle, command_cls, args)
        return result if isinstance(result, int) else 0

    def _handle(self, command_cls: type[Command], args: argparse.Namespace) -> Any:
        return self.app.resolve(command_cls).handle(args)

    async def _handle_async(self, command_cls: type[Command], args: argparse.Namespace) -> Any:
        result = self.app.resolve(command_cls).handle(args)
        return await result if inspect.isawaitable(result) else result

    def _parser(self) -> argparse.ArgumentParser:
        parser = argparse.ArgumentParser(prog=self.prog)
        subparsers = parser.add_subparsers(dest="command", title="comandi", metavar="<comando>")
        for name, command in sorted(self.commands.items()):
            sub = subparsers.add_parser(name, help=command.help, description=command.help)
            command.configure(sub)
        return parser


#: dove ``remige`` cerca l'applicazione, se non è indicata con ``--app`` o ``REMIGE_APP``.
APP_CANDIDATES: tuple[str, ...] = ("bootstrap.app:app", "app:app", "main:app")


def main(argv: list[str] | None = None) -> int:
    """Il comando ``remige``: carica l'applicazione ed esegue il comando richiesto.

    L'applicazione è, in ordine:

    1. quella indicata con ``remige --app modulo:variabile ...``;
    2. quella nella variabile d'ambiente ``REMIGE_APP`` (stesso formato);
    3. la prima trovata tra ``bootstrap/app.py``, ``app.py`` e ``main.py`` nella cartella
       corrente, in una variabile ``app``;
    4. altrimenti un'``Application`` con i moduli inclusi (``DEFAULT_PROVIDERS``) e le
       impostazioni di ``.env``: basta per ``remige migrate`` anche senza codice.

    Un errore di Remige (impostazioni, migrazioni, ...) viene mostrato come messaggio,
    senza traceback, con exit code ``1``.
    """
    from .exceptions import RemigeError

    args = list(sys.argv[1:] if argv is None else argv)
    target = os.environ.get("REMIGE_APP")
    if args[:1] == ["--app"] and len(args) >= 2:
        target, args = args[1], args[2:]
    elif args and args[0].startswith("--app="):
        target, args = args[0].removeprefix("--app="), args[1:]

    try:
        app = load_app(target)
        app.console.prog = "remige [--app modulo:variabile]"
        return app.console.run(args)
    except RemigeError as exc:
        print(f"Errore: {exc}", file=sys.stderr)
        return 1


def load_app(target: str | None = None) -> Application:
    """Trova l'applicazione per il comando ``remige`` (vedi :func:`main`)."""
    import importlib

    from .application import Application
    from .exceptions import ConfigError

    cwd = os.getcwd()
    if cwd not in sys.path:
        sys.path.insert(0, cwd)  # i moduli del progetto stanno nella cartella corrente

    if target is not None:
        module_name, _, attr = target.partition(":")
        try:
            module = importlib.import_module(module_name)
        except ModuleNotFoundError as exc:
            raise ConfigError(f"Applicazione '{target}' non trovata: {exc}.") from None
        app = getattr(module, attr or "app", None)
        if not isinstance(app, Application):
            raise ConfigError(f"'{target}' non è un'Application di Remige.")
        return app

    for candidate in APP_CANDIDATES:
        module_name, _, attr = candidate.partition(":")
        try:
            module = importlib.import_module(module_name)
        except ModuleNotFoundError as exc:
            if exc.name is not None and module_name.startswith(exc.name):
                continue  # il file non c'è: si prova il prossimo
            raise  # il file c'è ma importa qualcosa che manca: è un errore vero
        app = getattr(module, attr, None)
        if isinstance(app, Application):
            return app

    from .modules import DEFAULT_PROVIDERS

    return Application(providers=DEFAULT_PROVIDERS)
