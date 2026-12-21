"""The event commands: ``event:list``, ``make:event``, ``make:listener``."""

from __future__ import annotations

import argparse
from pathlib import Path

from ...config import Config
from ...console import Command
from .._generate import is_class_name, make_class_file, module_of
from .events import Events, iter_listener_names

STUBS = Path(__file__).parent / "stubs"


class EventListCommand(Command):
    name = "event:list"
    help = "List the events and their listeners"

    def __init__(self, events: Events) -> None:
        self.events = events

    def handle(self, args: argparse.Namespace) -> int:
        listeners = self.events.listeners()
        if not listeners:
            print("No events bound: add a `listen` dictionary to a provider.")
            return 0
        for event in sorted(listeners, key=lambda cls: cls.__qualname__):
            print(event.__qualname__)
            for name in iter_listener_names(listeners[event]):
                print(f"  → {name}")
        return 0


class MakeEventCommand(Command):
    name = "make:event"
    help = "Create the file of a new event"

    def __init__(self, config: Config) -> None:
        self.config = config

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("name", help="the name of the class, e.g. UserRegistered")
        parser.add_argument("--path", metavar="FOLDER", help="folder of the events (default: EVENTS_PATH)")

    def handle(self, args: argparse.Namespace) -> int:
        folder = Path(args.path) if args.path else self.config.get_path("EVENTS_PATH", "app/events")
        try:
            file = make_class_file(folder, args.name, STUBS / "event.stub", {}, "event", _stubs(self.config))
        except ValueError as exc:
            print(f"Error: {exc}")
            return 1
        print(f"Created: {file}")
        return 0


class MakeListenerCommand(Command):
    name = "make:listener"
    help = "Create the file of a new listener"

    def __init__(self, config: Config) -> None:
        self.config = config

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("name", help="the name of the class, e.g. SendWelcomeEmail")
        parser.add_argument("--event", metavar="EVENT", help="the event it listens to, e.g. UserRegistered")
        parser.add_argument(
            "--path", metavar="FOLDER", help="folder of the listeners (default: LISTENERS_PATH)"
        )

    def handle(self, args: argparse.Namespace) -> int:
        folder = Path(args.path) if args.path else self.config.get_path("LISTENERS_PATH", "app/listeners")
        if args.event and not is_class_name(args.event):
            print(f"Error: invalid --event {args.event!r}: use the event's class name, e.g. UserRegistered.")
            return 1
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
                folder, args.name, STUBS / "listener.stub", values, "listener", _stubs(self.config)
            )
        except ValueError as exc:
            print(f"Error: {exc}")
            return 1
        print(f"Created: {file}")
        if args.event:
            print(f"Next: add it to the `listen` dictionary of a provider: {args.event}: [{args.name}]")
        return 0


def _stubs(config: Config) -> Path:
    return config.get_path("STUBS_PATH", "stubs")


#: the event commands, registered by :class:`EventsProvider`.
EVENT_COMMANDS: tuple[type[Command], ...] = (EventListCommand, MakeEventCommand, MakeListenerCommand)
