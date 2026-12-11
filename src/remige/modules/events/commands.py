"""I comandi degli eventi: ``event:list``, ``make:event``, ``make:listener``."""

from __future__ import annotations

import argparse
from pathlib import Path

from ...config import Config
from ...console import Command
from .._generate import make_class_file, module_of
from .events import Events, iter_listener_names

STUBS = Path(__file__).parent / "stubs"


class EventListCommand(Command):
    name = "event:list"
    help = "Elenca gli eventi e i loro listener"

    def __init__(self, events: Events) -> None:
        self.events = events

    def handle(self, args: argparse.Namespace) -> int:
        listeners = self.events.listeners()
        if not listeners:
            print("Nessun evento collegato: aggiungi il dizionario `listen` a un provider.")
            return 0
        for event in sorted(listeners, key=lambda cls: cls.__qualname__):
            print(event.__qualname__)
            for name in iter_listener_names(listeners[event]):
                print(f"  → {name}")
        return 0


class MakeEventCommand(Command):
    name = "make:event"
    help = "Crea il file di un nuovo evento"

    def __init__(self, config: Config) -> None:
        self.config = config

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("nome", help="il nome della classe, es. UtenteRegistrato")
        parser.add_argument("--path", metavar="CARTELLA", help="cartella degli eventi (default: EVENTS_PATH)")

    def handle(self, args: argparse.Namespace) -> int:
        folder = Path(args.path) if args.path else self.config.get_path("EVENTS_PATH", "app/events")
        try:
            file = make_class_file(folder, args.nome, STUBS / "event.stub", {}, "evento", _stubs(self.config))
        except ValueError as exc:
            print(exc)
            return 1
        print(f"Creato: {file}")
        return 0


class MakeListenerCommand(Command):
    name = "make:listener"
    help = "Crea il file di un nuovo listener"

    def __init__(self, config: Config) -> None:
        self.config = config

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("nome", help="il nome della classe, es. InviaMailDiBenvenuto")
        parser.add_argument("--event", metavar="EVENTO", help="l'evento che ascolta, es. UtenteRegistrato")
        parser.add_argument(
            "--path", metavar="CARTELLA", help="cartella dei listener (default: LISTENERS_PATH)"
        )

    def handle(self, args: argparse.Namespace) -> int:
        folder = Path(args.path) if args.path else self.config.get_path("LISTENERS_PATH", "app/listeners")
        if args.event:
            events = self.config.get_path("EVENTS_PATH", "app/events")
            values = {
                "event": args.event,
                "imports": f"from {module_of(events, args.event)} import {args.event}\n",
            }
        else:
            values = {"event": "object", "imports": ""}
        try:
            file = make_class_file(
                folder, args.nome, STUBS / "listener.stub", values, "listener", _stubs(self.config)
            )
        except ValueError as exc:
            print(exc)
            return 1
        print(f"Creato: {file}")
        if args.event:
            print(f"Collegalo nel `listen` di un provider: {args.event}: [{args.nome}]")
        return 0


def _stubs(config: Config) -> Path:
    return config.get_path("STUBS_PATH", "stubs")


#: i comandi degli eventi, registrati da :class:`EventsProvider`.
EVENT_COMMANDS: tuple[type[Command], ...] = (EventListCommand, MakeEventCommand, MakeListenerCommand)
