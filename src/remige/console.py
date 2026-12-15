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
import logging
import os
import sys
from collections.abc import Awaitable
from typing import TYPE_CHECKING, Any, ClassVar, NoReturn

from . import _trace
from .exceptions import RemigeError

if TYPE_CHECKING:
    from .application import Application
    from .config import Config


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
        #: ``True`` per il comando ``remige``: l'aiuto mostra anche ``--app``.
        self.app_option = False
        #: ``True`` per il comando ``remige``: un comando ``async`` chiude i servizi dell'app
        #: (``app.shutdown_async()``) nel suo event loop, prima che si chiuda.
        self.shutdown_async = False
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

        ``0`` se va a buon fine (o con ``--help`` e ``--version``), ``2`` per un comando o
        argomenti non validi (convenzione di ``argparse``), altrimenti il valore di ``handle``.
        Senza comando mostra l'aiuto.
        """
        argv = list(sys.argv[1:] if argv is None else argv)
        if argv and not argv[0].startswith("-") and argv[0] not in self.commands:
            return self._unknown(argv[0])
        parser = self._parser()
        try:
            args = parser.parse_args(argv)
        except SystemExit as exc:  # --help, --version o argomenti non validi: argparse esce da solo
            return exc.code if isinstance(exc.code, int) else 0

        command_cls: type[Command] | None = self.commands.get(args.command) if args.command else None
        if command_cls is None:
            parser.print_help()
            return 0

        # Il comando gira in uno scope isolato: costruttore e handle vedono gli stessi servizi scoped.
        if inspect.iscoroutinefunction(command_cls.handle):
            import asyncio  # solo qui: asyncio pesa ~50 ms e serve solo ai comandi async

            result = asyncio.run(self._run_async(command_cls, args))
        else:
            result = self.app.run_in_context(self._handle, command_cls, args)
        return result if isinstance(result, int) else 0

    async def _run_async(self, command_cls: type[Command], args: argparse.Namespace) -> Any:
        try:
            return await self.app.run_in_context_async(self._handle_async, command_cls, args)
        finally:
            if self.shutdown_async:
                # nello stesso event loop del comando: i pool async sono legati a lui
                await self.app.shutdown_async()

    def _handle(self, command_cls: type[Command], args: argparse.Namespace) -> Any:
        return self.app.resolve(command_cls).handle(args)

    async def _handle_async(self, command_cls: type[Command], args: argparse.Namespace) -> Any:
        result = self.app.resolve(command_cls).handle(args)
        return await result if inspect.isawaitable(result) else result

    @property
    def _program(self) -> str:
        """Il nome del programma, per l'uso e i suggerimenti (es. ``remige``)."""
        return (self.prog or os.path.basename(sys.argv[0]) or "remige").split()[0]

    def _unknown(self, name: str) -> int:
        import difflib

        print(f"Comando '{name}' sconosciuto.", file=sys.stderr)
        similar = difflib.get_close_matches(name, self.commands, n=3, cutoff=0.6)
        if similar:
            print(f"Forse cercavi: {', '.join(similar)}", file=sys.stderr)
        print(f"I comandi disponibili: {self._program} --help", file=sys.stderr)
        return 2

    def _parser(self) -> argparse.ArgumentParser:
        from . import __version__

        prog = self.prog or self._program
        parser = _Parser(
            prog=prog,
            usage=f"{prog} <comando> [argomenti] [opzioni]",
            description=f"Remige {__version__}: i comandi dell'applicazione.",
            epilog=self._command_list(),
        )
        parser.add_argument(
            "-V",
            "--version",
            action="version",
            version=f"Remige {__version__}",
            help="mostra la versione ed esce",
        )
        if self.app_option:
            parser.add_argument(
                "--app",
                metavar="MODULO:VARIABILE",
                help="l'applicazione da usare (default: bootstrap/app.py, app.py o main.py)",
            )
        subparsers = parser.add_subparsers(dest="command", metavar="<comando>", help=argparse.SUPPRESS)
        for name, command in sorted(self.commands.items()):
            sub = subparsers.add_parser(name, prog=f"{self._program} {name}", description=command.help)
            command.configure(sub)
        return parser

    def _command_list(self) -> str:
        """I comandi, raggruppati per prefisso (``db:``, ``make:``, ``migrate``...)."""
        import shutil
        import textwrap

        if not self.commands:
            return "Nessun comando registrato."
        groups: dict[str, list[str]] = {}
        for name in sorted(self.commands):  # "migrate" e "migrate:status" insieme, nel gruppo migrate
            groups.setdefault(name.split(":")[0], []).append(name)
        # un comando da solo e senza prefisso (es. "serve") va tra i generali
        general = [prefix for prefix, names in groups.items() if names == [prefix]]
        ordered = [("generali", general)] if general else []
        ordered += [(prefix, names) for prefix, names in groups.items() if prefix not in general]
        width = max(len(name) for name in self.commands) + 4
        columns = max(60, min(shutil.get_terminal_size().columns, 100))
        lines = ["comandi:"]
        for title, names in ordered:
            lines.append(f" {title}")
            for name in names:
                help_text = self.commands[name].help or ""
                wrapped = textwrap.wrap(help_text, columns - width - 2) or [""]
                lines.append(f"  {name:<{width}}{wrapped[0]}".rstrip())
                lines.extend(f"  {'':<{width}}{rest}" for rest in wrapped[1:])
        lines += ["", f"Aiuto su un comando: {self._program} <comando> --help"]
        return "\n".join(lines)


class _Formatter(argparse.RawDescriptionHelpFormatter):
    """L'aiuto in italiano: ``uso:`` invece di ``usage:``; descrizione ed elenco così come sono."""

    def add_usage(self, usage: Any, actions: Any, groups: Any, prefix: str | None = None) -> None:
        super().add_usage(usage, actions, groups, "uso: " if prefix is None else prefix)


#: i messaggi d'errore di argparse più comuni, in italiano.
_ERRORS: tuple[tuple[str, str], ...] = (
    ("the following arguments are required", "mancano gli argomenti"),
    ("unrecognized arguments", "argomenti non riconosciuti"),
    ("not allowed with argument", "non va con"),
    ("expected one argument", "serve un valore"),
    ("invalid choice", "valore non valido"),
    ("choose from", "valori possibili"),
    ("invalid int value", "non è un numero intero"),
    ("invalid float value", "non è un numero"),
    ("argument ", "l'opzione "),
)


class _Parser(argparse.ArgumentParser):
    """Un ``ArgumentParser`` in italiano: titoli, ``-h`` ed errori."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs.setdefault("formatter_class", _Formatter)
        kwargs["add_help"] = False
        super().__init__(*args, **kwargs)
        self._positionals.title = "argomenti"
        self._optionals.title = "opzioni"
        self.add_argument(
            "-h", "--help", action="help", default=argparse.SUPPRESS, help="mostra questo aiuto ed esce"
        )

    def error(self, message: str) -> NoReturn:
        for english, italian in _ERRORS:
            message = message.replace(english, italian)
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: errore: {message}\n")


def production_confirmed(config: Config) -> bool:
    """Fuori dalla produzione non chiede nulla; con ``APP_ENV=production`` chiede conferma.

    Senza un terminale (un deploy automatico) non può chiedere: rifiuta, e serve ``--force``.
    """
    if config.get_str("APP_ENV", "local").lower() != "production":
        return True
    if not sys.stdin.isatty():
        print("Siamo in produzione (APP_ENV=production): usa --force per procedere.")
        return False
    risposta = input("Siamo in produzione (APP_ENV=production). Procedere? [s/N] ")
    return risposta.strip().lower() in ("s", "si", "sì", "y", "yes")


#: dove ``remige`` cerca l'applicazione, se non è indicata con ``--app`` o ``REMIGE_APP``.
APP_CANDIDATES: tuple[str, ...] = ("bootstrap.app:app", "app:app", "main:app")


def main(argv: list[str] | None = None) -> int:
    """Il comando ``remige``: carica l'applicazione ed esegue il comando richiesto.

    L'applicazione è, in ordine:

    1. quella indicata con ``remige --app modulo:variabile ...``;
    2. quella nella variabile d'ambiente ``REMIGE_APP`` (stesso formato);
    3. la prima trovata tra ``bootstrap/app.py``, ``app.py`` e ``main.py`` nella cartella
       corrente, in una variabile ``app``.

    Se non c'è, ``remige`` non ne inventa una: fuori da un progetto funzionano solo
    ``remige new`` (crea un progetto, quindi non carica nessuna applicazione), ``--help`` e
    ``--version``; ogni altro comando dà :class:`ApplicationNotFound`.

    Un comando che fallisce scrive nel log ``ERROR Comando X fallito: ...`` ed esce con exit
    code ``1``: senza traceback per un errore di Remige (il messaggio dice cosa fare), con il
    traceback per ogni altro. Un errore prima che l'applicazione esista (non trovata, un ``.env``
    sbagliato) è un messaggio ``Errore: ...`` sullo standard error: il log non è ancora acceso.

    Alla fine, anche dopo un errore, chiude i servizi dell'applicazione (``app.shutdown()``):
    il pool del database, la connessione SMTP tenuta aperta da ``MAIL_KEEPALIVE``...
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

    if args[:1] == ["new"]:  # crea un progetto: non c'è (e non serve) un'applicazione da caricare
        return NewCommand.main(args[1:])

    try:
        try:
            app = load_app(target)
        except ApplicationNotFound:
            if args not in ([], ["-h"], ["--help"], ["--version"]):
                raise
            # fuori da un progetto: l'aiuto mostra solo `new`, senza nessun modulo
            app = Application(config=Config({}))
        app.console.prog = "remige"
        app.console.app_option = True
        app.console.shutdown_async = True
        if NewCommand.name not in app.console.commands:
            app.console.add(NewCommand)  # per vederlo in remige --help
        try:
            # ogni comando è una storia nel log (trace_id): i job che mette in coda la continuano
            with _trace.traced():
                try:
                    return app.console.run(args)
                except Exception as exc:  # noqa: BLE001 - un comando che fallisce: nel log, ed exit 1
                    return _failed(args, exc)
        finally:
            app.shutdown()  # dopo un comando async non resta niente da chiudere
    except RemigeError as exc:  # prima che l'applicazione esista: il log non è ancora acceso
        print(f"Errore: {exc}", file=sys.stderr)
        return 1


def _failed(args: list[str], exc: Exception) -> int:
    """Scrive nel log che il comando è fallito; se il log non va sul terminale, dice dove guardare.

    Un errore di Remige ha un messaggio che spiega cosa fare: niente traceback. Ogni altro
    errore (un bug, il database...) ha il traceback, per trovare il punto. Se nessun canale
    scrive la riga (``LOG_CHANNELS=null``, o canali da ``CRITICAL``), il messaggio va sullo
    standard error: un comando fallito non resta mai senza spiegazione.
    """
    from .modules.log import REMIGE_LOGGER, describe_error, where_errors_go

    name = next((arg for arg in args if not arg.startswith("-")), "?")
    trace = not isinstance(exc, RemigeError) and exc
    logging.getLogger(REMIGE_LOGGER).error(
        "Comando %s fallito: %s",
        name,
        describe_error(exc),
        exc_info=trace,
        extra={"event.name": "remige.command.failed", "remige.command.name": name},
    )
    on_console, files = where_errors_go()
    if logging.getLogger().handlers:  # il tuo logging: Remige non sa dove scrive
        print("Comando fallito: i dettagli sono nel log.", file=sys.stderr)
    elif on_console:
        pass  # la riga è già sul terminale
    elif files:
        print(f"Comando fallito: i dettagli sono nel log ({', '.join(files)}).", file=sys.stderr)
    else:
        print(f"Comando fallito: {describe_error(exc)}", file=sys.stderr)
    return 1


class ApplicationNotFound(RemigeError):
    """Nella cartella corrente non c'è un'applicazione di Remige (es. non è un progetto)."""


def load_app(target: str | None = None) -> Application:
    """Trova l'applicazione per il comando ``remige`` (vedi :func:`main`).

    Raises:
        ApplicationNotFound: se non c'è in nessuno dei posti in cui la cerca.
    """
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

    places = ", ".join(f"{candidate.split(':')[0].replace('.', '/')}.py" for candidate in APP_CANDIDATES)
    raise ApplicationNotFound(
        f"Nessuna applicazione trovata in questa cartella (cercate: {places}, con una variabile "
        "`app`).\nCrea un progetto con `remige new`, o indica la tua applicazione con "
        "`remige --app modulo:app`."
    )
