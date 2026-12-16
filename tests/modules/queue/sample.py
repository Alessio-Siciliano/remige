"""Sample jobs, events and listeners: in a module, as in a project, so the worker finds them again."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import Any, ClassVar

from remige.modules.database import Connection
from remige.modules.queue import Job

#: what the jobs and the listeners did, to check it in the tests.
LOG: list[str] = []


class Level(Enum):
    LOW = 1
    HIGH = 2


@dataclass
class Address:
    city: str
    zip_code: str


@dataclass
class Greet(Job):
    name: str

    def handle(self) -> None:
        LOG.append(f"hello {self.name}")


@dataclass
class CountUsers(Job):
    label: str
    queue = "report"

    def handle(self, db: Connection) -> None:
        LOG.append(f"{self.label}: {db.fetch_value('SELECT count(*) FROM users')}")


@dataclass
class GreetAsync(Job):
    name: str

    async def handle(self) -> None:
        LOG.append(f"hello async {self.name}")


@dataclass
class Fails(Job):
    reason: str
    tries = 3
    backoff: ClassVar[Any] = [5, 30]

    def handle(self) -> None:
        raise RuntimeError(self.reason)

    def failed(self, error: BaseException) -> None:
        LOG.append(f"failed: {error}")


@dataclass
class BadData(Job):
    """Trying again is no use: should_retry() tells the worker."""

    value: str
    tries = 3

    def handle(self) -> None:
        raise ValueError(f"invalid value: {self.value}")

    def should_retry(self, error: BaseException) -> bool:
        return not isinstance(error, ValueError)

    def failed(self, error: BaseException) -> None:
        LOG.append(f"failed at once: {error}")


@dataclass
class FailsAsync(Job):
    async def handle(self) -> None:
        raise RuntimeError("async broken")

    async def failed(self, error: BaseException) -> None:
        LOG.append(f"failed async: {error}")


@dataclass
class BrokenFailed(Job):
    def handle(self) -> None:
        raise RuntimeError("first error")

    def failed(self, error: BaseException) -> None:
        raise RuntimeError("failed is broken too")


@dataclass
class AllTypes(Job):
    when: date
    level: Level
    address: Address
    tags: list[str] = field(default_factory=list)

    def handle(self) -> None:
        LOG.append(f"{self.when} {self.level.name} {self.address.city} {self.tags}")


@dataclass
class Untyped(Job):
    def handle(self, service) -> None:  # type: ignore[no-untyped-def]
        LOG.append("never")


@dataclass
class WithDefault(Job):
    def handle(self, times: int = 2) -> None:
        LOG.append(f"times {times}")


# -- eventi e listener -----------------------------------------------------------------------


class EventoUtente:
    """La base degli eventi degli utenti: un listener su questa li riceve tutti."""


@dataclass(frozen=True)
class UtenteRegistrato(EventoUtente):
    utente_id: int
    email: str


@dataclass(frozen=True)
class UtenteEliminato(EventoUtente):
    utente_id: int


class ScriviStatistica:
    def __init__(self, db: Connection) -> None:
        self.db = db

    def handle(self, evento: UtenteRegistrato) -> None:
        self.db.execute("INSERT INTO stats (nome) VALUES (?)", (f"registrato {evento.utente_id}",))
        LOG.append(f"statistica {evento.utente_id}")


class MandaMail:
    after_commit = True

    def handle(self, evento: UtenteRegistrato) -> None:
        LOG.append(f"mail a {evento.email}")


class MandaMailAsync:
    after_commit = True

    async def handle(self, evento: UtenteRegistrato) -> None:
        LOG.append(f"mail async a {evento.email}")


class Audit:
    def handle(self, evento: EventoUtente) -> None:
        LOG.append(f"audit {type(evento).__name__}")


class InCoda:
    queued = True
    tries = 2
    backoff = 7
    queue = "mail"

    def handle(self, evento: UtenteRegistrato) -> None:
        LOG.append(f"in coda {evento.email}")

    def failed(self, evento: UtenteRegistrato, error: BaseException) -> None:
        LOG.append(f"in coda fallito {evento.email}: {error}")


class InCodaAsync:
    queued = True

    async def handle(self, evento: UtenteRegistrato) -> None:
        raise RuntimeError("listener async rotto")

    async def failed(self, evento: UtenteRegistrato, error: BaseException) -> None:
        LOG.append(f"in coda async fallito: {error}")


class InCodaSemplice:
    queued = True

    def handle(self, evento: UtenteRegistrato) -> None:
        raise RuntimeError("senza failed")


@dataclass
class VariousParameters(Job):
    def handle(self, *args: Any, untyped=4, **kwargs: Any) -> None:  # type: ignore[no-untyped-def]
        LOG.append(f"various {untyped}")
