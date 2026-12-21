"""Sample jobs, events and listeners: in a module, as in a project, so the worker finds them again."""

from __future__ import annotations

import asyncio
import sys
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
class EmailsARefusedAddress(Job):
    """Sends an email that the SMTP server refuses: the test fakes ``smtplib.SMTP``."""

    to: str
    tries = 1

    def handle(self) -> None:
        from remige.modules.mail import Message, SmtpTransport

        SmtpTransport("smtp.example.com").send(
            Message(to=self.to, subject="Welcome", text="Hi", sender="noreply@shop.com")
        )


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
class Exits(Job):
    """A job that ends the process: for the worker it's an error like any other."""

    tries = 2

    def handle(self) -> None:
        sys.exit(3)

    def failed(self, error: BaseException) -> None:
        LOG.append(f"failed: {type(error).__name__}")


@dataclass
class Cancelled(Job):
    async def handle(self) -> None:
        raise asyncio.CancelledError


@dataclass
class BrokenShouldRetry(Job):
    tries = 3

    def handle(self) -> None:
        raise RuntimeError("first error")

    def should_retry(self, error: BaseException) -> bool:
        raise RuntimeError("should_retry is broken")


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


# -- events and listeners -------------------------------------------------------------------


class UserEvent:
    """The base of the user events: a listener on it receives them all."""


@dataclass(frozen=True)
class UserRegistered(UserEvent):
    user_id: int
    email: str


@dataclass(frozen=True)
class UserDeleted(UserEvent):
    user_id: int


class RecordStat:
    def __init__(self, db: Connection) -> None:
        self.db = db

    def handle(self, event: UserRegistered) -> None:
        self.db.execute("INSERT INTO stats (name) VALUES (?)", (f"registered {event.user_id}",))
        LOG.append(f"stat {event.user_id}")


class SendEmail:
    after_commit = True

    def handle(self, event: UserRegistered) -> None:
        LOG.append(f"mail to {event.email}")


class SendEmailAsync:
    after_commit = True

    async def handle(self, event: UserRegistered) -> None:
        LOG.append(f"mail async to {event.email}")


class Audit:
    def handle(self, event: UserEvent) -> None:
        LOG.append(f"audit {type(event).__name__}")


class Queued:
    queued = True
    tries = 2
    backoff = 7
    queue = "mail"

    def handle(self, event: UserRegistered) -> None:
        LOG.append(f"queued {event.email}")

    def failed(self, event: UserRegistered, error: BaseException) -> None:
        LOG.append(f"queued failed {event.email}: {error}")


class QueuedAsync:
    queued = True

    async def handle(self, event: UserRegistered) -> None:
        raise RuntimeError("async listener broken")

    async def failed(self, event: UserRegistered, error: BaseException) -> None:
        LOG.append(f"queued async failed: {error}")


class QueuedPlain:
    queued = True

    def handle(self, event: UserRegistered) -> None:
        raise RuntimeError("no failed method")


@dataclass
class VariousParameters(Job):
    def handle(self, *args: Any, untyped=4, **kwargs: Any) -> None:  # type: ignore[no-untyped-def]
        LOG.append(f"various {untyped}")
