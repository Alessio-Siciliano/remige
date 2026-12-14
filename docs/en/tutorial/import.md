---
title: Importing subscribers
---

# Importing subscribers

**At the end of this chapter** `remige subscribers:import` brings in the list of a newsletter
that already existed, from a CSV file, and says which lines it couldn't import.

## Why a command

The list arrives once, as a file of a few thousand lines exported from the old service. It's
not something for the API: nobody uploads it from a form, and a request shouldn't take minutes.
It's work for a person at a terminal, or for a script: a **command**, run with `remige` like
`migrate`, in the same project and with the same services as the API.

The command reads the file from the **storage**, not with `open()`. On your computer the
storage is the `storage/` folder of the project. In production the application runs in a
container, where there is no file of yours on disk: there the storage can be a bucket in the
cloud, and the same command reads the file you uploaded to it.

## Turning on the storage

One more module in `bootstrap/app.py`:

<!-- test: file bootstrap/app.py -->
```python title="bootstrap/app.py" hl_lines="14 31"
"""Qui nasce l'applicazione: il comando remige, il server web e i worker usano questa `app`."""

from providers.app_provider import AppProvider
from remige import (
    Application,
    CacheProvider,
    DatabaseProvider,
    EventsProvider,
    LogProvider,
    MailProvider,
    QueueProvider,
    ScheduleProvider,
    SecurityProvider,
    StorageProvider,
)

# I moduli attivi. Nessun modulo di Remige è acceso da solo: per usarne uno (database, mail,
# cache, coda, scheduler...) aggiungi qui il suo provider, come spiega la guida del modulo:
# https://alessio-siciliano.github.io/remige/it/digging-deeper/modules/
# I provider dei moduli vanno prima di AppProvider: se due registrano lo stesso servizio vince
# l'ultimo, così AppProvider può sostituirne uno con il tuo.
ENABLED_PROVIDERS = [
    LogProvider,  # the log: in development the emails are written here
    DatabaseProvider,  # il database di DATABASE_URL (SQLite)
    CacheProvider,  # the cache: CACHE_DRIVER=database, shared by every process
    SecurityProvider,  # the signed links
    EventsProvider,  # the events, and who reacts to them
    MailProvider,  # the emails
    QueueProvider,  # the queue the emails leave from
    ScheduleProvider,  # the tasks that start on time
    StorageProvider,  # the files: the CSV to import, in storage/
    AppProvider,  # il tuo: i servizi e i comandi del progetto
]

app = Application(providers=ENABLED_PROVIDERS)
```

No new setting: by default the storage is the `storage/` folder (`STORAGE_ROOT`), on disk
(`STORAGE_DRIVER=local`). The `.gitignore` of `remige new` already leaves it out of git: the
files of the application's data don't go in the repository.

## The file

The old service exports one line per subscriber, with the column names in the first line:

```text title="storage/imports/old-newsletter.csv"
email,name
ada@example.com,Ada
bob@example.com,Bob
not-an-email,Eve
```

## One form for every address

The import must save the addresses as the API does, without spaces and in lowercase: otherwise
`Ada@Example.com` from the file and `ada@example.com` from the API would be two subscribers.
The rule leaves `subscribe` and becomes a function, used by both:

<!-- test: file app/services/subscriptions.py -->
```python title="app/services/subscriptions.py" hl_lines="15-17 28"
"""Subscribing to the newsletter."""

from datetime import UTC, datetime

from remige import transactional
from remige.modules.database import Connection, UniqueViolation

from .confirmations import Confirmations


class AlreadySubscribed(Exception):
    """The address is already on the list."""


def normalize(email: str) -> str:
    """One form for every address: without spaces around it, in lowercase."""
    return email.strip().lower()


class Subscriptions:
    def __init__(self, db: Connection, confirmations: Confirmations) -> None:
        self.db = db
        self.confirmations = confirmations

    @transactional(Connection)
    def subscribe(self, email: str, name: str | None = None) -> int:
        """Adds a subscriber, waiting for confirmation, and returns their id."""
        email = normalize(email)
        try:
            subscriber_id = int(
                self.db.table("subscribers").insert_get_id(
                    {"email": email, "name": name, "created_at": datetime.now(UTC)}
                )
            )
        except UniqueViolation as error:
            raise AlreadySubscribed(email) from error
        self.confirmations.send(subscriber_id, email)  # leaves after the commit
        return subscriber_id
```

## The service

The work is in a service, like everything else; the command will only call it.

<!-- test: file app/services/subscriber_import.py -->
```python title="app/services/subscriber_import.py"
"""Subscribers from a CSV file: the list of a newsletter that already existed."""

import csv
import io
from dataclasses import dataclass, field
from datetime import UTC, datetime

from remige import transactional
from remige.modules.database import Connection
from remige.modules.storage import Storage

from .subscriber_count import SubscriberCount
from .subscriptions import normalize


@dataclass
class ImportResult:
    imported: int = 0
    already_subscribed: int = 0
    invalid: list[tuple[int, str]] = field(default_factory=list)  # (line, what was written)


class SubscriberImport:
    def __init__(self, db: Connection, storage: Storage, count: SubscriberCount) -> None:
        self.db = db
        self.storage = storage
        self.count = count

    def run(self, path: str) -> ImportResult:
        """Imports the file at `path`, in the storage, and says how it went."""
        result = ImportResult()
        rows = csv.DictReader(io.StringIO(self.storage.get_text(path)))  # (1)!
        if "email" not in (rows.fieldnames or []):
            raise ValueError("the file needs an 'email' column")
        subscribers: dict[str, str | None] = {}  # email → name, once per address
        for line, row in enumerate(rows, start=2):  # line 1 is the header
            email = normalize(row["email"] or "")
            if email.count("@") != 1 or "." not in email.split("@")[1]:
                result.invalid.append((line, row["email"] or ""))
            else:
                subscribers.setdefault(email, (row.get("name") or "").strip() or None)
        result.imported = self.save(subscribers)
        result.already_subscribed = len(subscribers) - result.imported
        if result.imported:
            self.count.forget()  # (2)!
        return result

    @transactional(Connection)
    def save(self, subscribers: dict[str, str | None]) -> int:
        """Saves the addresses that aren't there yet, already confirmed; returns how many."""
        existing = set(self.db.table("subscribers").where_in("email", list(subscribers)).pluck("email"))
        now = datetime.now(UTC)
        new = [
            {"email": email, "name": name, "confirmed_at": now, "created_at": now}  # (3)!
            for email, name in subscribers.items()
            if email not in existing
        ]
        if new:
            self.db.table("subscribers").insert(new)
        return len(new)
```

1.  `get_text` reads the file from the storage, as text. If the file isn't there, it raises
    `FileNotFoundError`: the command turns it into a message. `csv.DictReader` gives each line
    as a dictionary, with the names of the first line as keys.
2.  New confirmed subscribers change the number of chapter 9: the cache forgets it. `save` is
    `@transactional`, so here the commit has already happened.
3.  Already confirmed: they confirmed on the old newsletter, so they get no confirmation
    email.

The rules, in order:

- a line without a valid address doesn't stop the import: it's reported, with its number, so
  you can fix the file;
- an address twice in the file is imported once;
- whoever is already subscribed stays as they are, even if still waiting for confirmation;
- the new subscribers are saved in a single transaction: all of them, or none if something
  goes wrong halfway.

## The command

A command is a class with a `name`, a `help` and a `handle` method. Create the folder
`app/commands` and in it the file:

<!-- test: file app/commands/import_subscribers.py -->
```python title="app/commands/import_subscribers.py"
"""remige subscribers:import FILE"""

import argparse

from app.services.subscriber_import import SubscriberImport
from remige import Command


class ImportSubscribersCommand(Command):
    name = "subscribers:import"
    help = "Imports confirmed subscribers from a CSV file in the storage"

    def __init__(self, importer: SubscriberImport) -> None:
        self.importer = importer

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("path", metavar="FILE", help="the CSV file, in the storage: imports/old.csv")

    def handle(self, args: argparse.Namespace) -> int:
        try:
            result = self.importer.run(args.path)
        except FileNotFoundError:
            print(f"Nothing imported: '{args.path}' isn't in the storage.")
            return 1  # (1)!
        except ValueError as error:
            print(f"Nothing imported: {error}.")
            return 1
        print(f"Imported: {result.imported}")
        print(f"Already subscribed: {result.already_subscribed}")
        for line, written in result.invalid:
            print(f"Line {line}, not an email: {written!r}")
        return 0
```

1.  The exit code: 0 when it went well, anything else when it didn't. A script, or a
    Kubernetes Job, finds out from here that the import failed.

- `configure` describes the arguments, with the `argparse` of the standard library: here one,
  the path of the file in the storage.
- Like a service, the command asks for its dependencies in the constructor.
- `print` writes in the terminal: a command talks to whoever launched it.

## Registering it

The commands of the project are added in the `boot` of the provider:

<!-- test: file providers/app_provider.py -->
```python title="providers/app_provider.py" hl_lines="3 29"
"""Il provider dell'applicazione: i servizi e i comandi del progetto."""

from app.commands.import_subscribers import ImportSubscribersCommand
from app.events.subscription_confirmed import SubscriptionConfirmed
from app.listeners.forget_subscriber_count import ForgetSubscriberCount
from app.listeners.log_new_subscriber import LogNewSubscriber
from app.listeners.send_welcome_email import SendWelcomeEmail
from app.tasks.send_weekly_summary import SendWeeklySummary
from remige import ServiceProvider
from remige.modules.schedule import Schedule


class AppProvider(ServiceProvider):
    # what happens after an event: the event, and its listeners in order
    listen = {
        SubscriptionConfirmed: [SendWelcomeEmail, LogNewSubscriber, ForgetSubscriberCount],
    }

    def register(self) -> None:
        """Registra i servizi nel container.

        Le classi concrete non vanno registrate: Remige le costruisce da solo, con le
        dipendenze del costruttore. Qui servono le interfacce e i servizi condivisi.
        """
        # self.app.singleton(Pagamenti, PagamentiConCarta)

    def boot(self) -> None:
        """Chiamato quando tutti i provider hanno registrato i loro servizi."""
        self.app.console.add(ImportSubscribersCommand)  # remige subscribers:import FILE

    # Con i moduli eventi e scheduler attivi, qui vanno anche gli eventi (listen = {...}) e le
    # attività pianificate (def schedule(self, schedule): ...): lo spiegano le loro guide.

    def schedule(self, schedule: Schedule) -> None:
        """The tasks that start by themselves, at their time."""
        schedule.call(SendWeeklySummary).weekly_on("monday", "08:00").without_overlapping()
        schedule.command("cache:prune").hourly()  # deletes the expired values from the table
```

The command is in the list, next to the ones of the modules, in a group named after its
prefix:

```text
$ remige --help
...
 subscribers
  subscribers:import    Imports confirmed subscribers from a CSV file in the
                        storage
```

## Running it

```text
$ remige subscribers:import imports/old-newsletter.csv
Imported: 2
Already subscribed: 0
Line 4, not an email: 'not-an-email'
```

Running it again is safe: whoever is already there isn't imported twice.

```text
$ remige subscribers:import imports/old-newsletter.csv
Imported: 0
Already subscribed: 2
Line 4, not an email: 'not-an-email'
$ remige subscribers:import imports/missing.csv
Nothing imported: 'imports/missing.csv' isn't in the storage.
```

`remige subscribers:import --help` shows the argument, with its description.

## The tests

<!-- test: file tests/test_import_subscribers.py -->
```python title="tests/test_import_subscribers.py"
import pytest
from fastapi.testclient import TestClient

from remige import Application
from remige.modules.storage import Storage


def subscribers(client: TestClient) -> object:
    return client.get("/subscribers/count").json()["subscribers"]


def test_the_valid_addresses_are_imported(
    app: Application, client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    app.resolve(Storage).put(  # (1)!
        "imports/old.csv",
        "email,name\nada@example.com,Ada\n Bob@Example.com ,\nnot-an-email,Eve\nada@example.com,Ada\n",
    )

    assert app.console.run(["subscribers:import", "imports/old.csv"]) == 0  # (2)!

    assert capsys.readouterr().out.splitlines() == [
        "Imported: 2",
        "Already subscribed: 0",
        "Line 4, not an email: 'not-an-email'",
    ]
    assert subscribers(client) == 2  # already confirmed


def test_whoever_is_already_there_stays_as_they_are(
    app: Application, client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    client.post("/subscribers", json={"email": "ada@example.com"})  # waiting for confirmation
    assert subscribers(client) == 0  # and the number is now in the cache
    app.resolve(Storage).put("imports/old.csv", "email\nada@example.com\nbob@example.com\n")

    app.console.run(["subscribers:import", "imports/old.csv"])

    assert capsys.readouterr().out.splitlines() == ["Imported: 1", "Already subscribed: 1"]
    assert subscribers(client) == 1  # Bob; Ada still has to confirm


def test_a_missing_file_imports_nothing(app: Application, capsys: pytest.CaptureFixture[str]) -> None:
    assert app.console.run(["subscribers:import", "imports/old.csv"]) == 1
    assert capsys.readouterr().out == "Nothing imported: 'imports/old.csv' isn't in the storage.\n"
```

1.  `tests/conftest.py` has `STORAGE_DRIVER=memory`: the file exists only in memory, for this
    test. The service reads it through `Storage`, without knowing the difference.
2.  `app.console.run` runs the command as `remige` does, and returns its exit code. pytest's
    `capsys` collects what it printed.

```bash
pytest
```

## What you have

| File | What it does |
|---|---|
| `app/services/subscriber_import.py` | reads the CSV from the storage and saves the new subscribers |
| `app/commands/import_subscribers.py` | `remige subscribers:import FILE` |
| `app/services/subscriptions.py` | `normalize`, the same form for the API and the import |
| `providers/app_provider.py` | registers the command |
| `bootstrap/app.py` | the storage |

All four kinds of process of the newsletter are there now: the API, the worker, the scheduler
and the commands. Everything about commands is in [Class-based CLI](../basics/console.md), and
about files in [Storage](../digging-deeper/storage.md).

Next: [logs and health checks](health.md), to know how the application is doing once it runs on a server.
