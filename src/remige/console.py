"""CLI a decoratori: registra comandi custom da terminale.

Ogni comando viene eseguito dentro uno scope isolato, quindi all'interno di un
comando puoi usare ``@inject``/``@with_db`` esattamente come in una richiesta web.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, TypeVar

if TYPE_CHECKING:
    from .application import Application

F = TypeVar("F", bound=Callable[..., Any])


class ConsoleApp:
    """Gestore della CLI dell'applicazione."""

    def __init__(self, app: Application) -> None:
        self.app = app
        self.commands: dict[str, dict[str, Any]] = {}

    def command(self, name: str, help_text: str = "") -> Callable[[F], F]:
        """Decoratore per registrare un comando CLI.

        Esempio::

            @app.console.command("db:seed", help_text="Popola il database")
            @with_db()
            def seed(db=None):
                ...
        """

        def decorator(func: F) -> F:
            self.commands[name] = {"func": func, "help": help_text}
            return func

        return decorator

    def run(self, argv: list[str] | None = None) -> int:
        """Esegue il comando richiesto. Restituisce un exit code (0 = ok)."""
        argv = list(sys.argv[1:] if argv is None else argv)

        if not argv or argv[0] in ("-h", "--help"):
            self._print_help()
            return 0

        name, rest = argv[0], argv[1:]
        command = self.commands.get(name)
        if command is None:
            print(f"Comando '{name}' non trovato.\n")
            self._print_help()
            return 1

        # Esegue il comando in uno scope isolato: dentro funzionano i decoratori DI.
        result = self.app.run_in_context(command["func"], *rest)
        return result if isinstance(result, int) else 0

    def _print_help(self) -> None:
        if not self.commands:
            print("Nessun comando registrato.")
            return
        print("Comandi disponibili:\n")
        width = max(len(name) for name in self.commands)
        for name, command in sorted(self.commands.items()):
            print(f"  {name:<{width}}  {command['help']}")
