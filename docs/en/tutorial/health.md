---
title: Logs and health checks
---

# Logs and health checks

**At the end of this chapter** the newsletter says how it's doing. The import leaves a trace
in the **log**; `remige health` checks the database, the storage, the cache, the queue and the
scheduler in one go; and the API answers the questions Kubernetes asks to know whether to send
it traffic.

## The log

The log is always on, without a module: the emails of `MAIL_DRIVER=log` of chapter 5 end up
there, and the listener of chapter 7 writes a line for every new subscriber. On your computer
the lines appear in the terminal; on a server, the platform collects them (Kubernetes, Cloud Run
and Docker read what the process writes), and you read them there, also days later.

The import of chapter 10 tells the result only to whoever launched it, on the terminal. A line
in the log leaves a trace for whoever comes after:

<!-- test: file app/services/subscriber_import.py -->
```python title="app/services/subscriber_import.py" hl_lines="5 25 29 48-52"
"""Subscribers from a CSV file: the list of a newsletter that already existed."""

import csv
import io
import logging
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
    def __init__(self, db: Connection, storage: Storage, count: SubscriberCount, log: logging.Logger) -> None:
        self.db = db
        self.storage = storage
        self.count = count
        self.log = log

    def run(self, path: str) -> ImportResult:
        """Imports the file at `path`, in the storage, and says how it went."""
        result = ImportResult()
        rows = csv.DictReader(io.StringIO(self.storage.get_text(path)))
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
            self.count.forget()
        self.log.info(  # (1)!
            "Import of %s: %d new, %d already subscribed", path, result.imported, result.already_subscribed
        )
        if result.invalid:
            self.log.warning("Import of %s: lines without a valid address: %d", path, len(result.invalid))
        return result

    @transactional(Connection)
    def save(self, subscribers: dict[str, str | None]) -> int:
        """Saves the addresses that aren't there yet, already confirmed; returns how many."""
        existing = set(self.db.table("subscribers").where_in("email", list(subscribers)).pluck("email"))
        now = datetime.now(UTC)
        new = [
            {"email": email, "name": name, "confirmed_at": now, "created_at": now}
            for email, name in subscribers.items()
            if email not in existing
        ]
        if new:
            self.db.table("subscribers").insert(new)
        return len(new)
```

1.  `%s` and `%d` instead of an f-string: the text is built only if the line is really
    written. `info` is for what happened, `warning` for what someone should look at.

```text
$ remige subscribers:import imports/old-newsletter.csv
2026-12-14 14:47:57,938 INFO     Newsletter: Import of imports/old-newsletter.csv: 2 new, 0 already subscribed
2026-12-14 14:47:57,938 WARNING  Newsletter: Import of imports/old-newsletter.csv: lines without a valid address: 1
Imported: 2
Already subscribed: 0
Line 4, not an email: 'not-an-email'
```

How much ends up in the log is decided by `LOG_LEVEL`, in `.env`. Without it, the level follows
`APP_ENV`: `DEBUG` on your computer, so you see everything, and `INFO` with
`APP_ENV=production`. Both write everything above; `WARNING` writes only the problems, a
common choice in production, where the lines are many and someone has to read them. Where the
log goes (the terminal, one file per day) you'll see in the deploy chapter; all the settings are
in [Logging](../digging-deeper/logging.md).

## Turning on the health checks

One more module in `bootstrap/app.py`:

<!-- test: file bootstrap/app.py -->
```python title="bootstrap/app.py" hl_lines="9 31"
"""Qui nasce l'applicazione: il comando remige, il server web e i worker usano questa `app`."""

from providers.app_provider import AppProvider
from remige import (
    Application,
    CacheProvider,
    DatabaseProvider,
    EventsProvider,
    HealthProvider,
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
    DatabaseProvider,  # il database di DATABASE_URL (SQLite)
    CacheProvider,  # the cache: CACHE_DRIVER=database, shared by every process
    SecurityProvider,  # the signed links
    EventsProvider,  # the events, and who reacts to them
    MailProvider,  # the emails
    QueueProvider,  # the queue the emails leave from
    ScheduleProvider,  # the tasks that start on time
    StorageProvider,  # the files: the CSV to import, in storage/
    HealthProvider,  # the health checks: remige health, /health/livez and /health/readyz
    AppProvider,  # il tuo: i servizi e i comandi del progetto
]

app = Application(providers=ENABLED_PROVIDERS)
```

Nothing else to write: Remige checks by itself the modules that are on.

## `remige health`

```text
$ remige health
database   ok            16 ms  risponde (sqlite)
storage    ok            16 ms  scrive e cancella
cache      ok            34 ms  salva e rilegge
queue      ok            33 ms  0 in attesa, nessuno fallito
scheduler  ok            32 ms  2 attività in orario

Stato: tutto ok
```

The messages are Remige's, in Italian: the database "answers", the storage "writes and
deletes", the cache "saves and reads back", the queue has "0 waiting, none failed", the
scheduler has "2 tasks on time" (the summary and `cache:prune`), and "Stato: tutto ok" means
"Status: all ok".

| Check | What it looks at |
|---|---|
| `database` | it answers, and there are no migrations left to run |
| `storage` | it writes and deletes a test file |
| `cache` | it saves, reads back and deletes a key, in the `cache` table |
| `queue` | emails waiting too long, stuck halfway, or failed |
| `scheduler` | every task started when it should have, and the last run went well |

A check can say `ok`, `attenzione` (warning: it works, but look at it) or `FALLITO` (failed).
If you forget `remige migrate` after an update, `database` warns: "risponde, ma 1 migrazione da
eseguire: remige migrate". If the worker is stopped, `queue` warns about the emails waiting.

`remige health` exits with code 1 only when the application **can't work**: the database or
the storage failed. So a deployment script can use it as a yes or no.

## Three questions

Kubernetes, the load balancer and the monitoring don't use a terminal: they ask over HTTP, and
they ask three different things.

| Path | The question | What it looks at | If the answer is no |
|---|---|---|---|
| `/livez` | is the process alive? | nothing: if it answers, it's alive | the container is restarted |
| `/readyz` | can it take requests? | only the critical checks: `database` and `storage` | it gets no traffic, until it's ready again |
| `/healthz` | how is everything? | all the checks | someone is alerted |

`/livez` checks nothing on purpose. If it checked the database, two minutes of database
upgrade would make Kubernetes restart every copy of the API: restarting doesn't fix the
database. Why the queue and the scheduler never take the API out of traffic is explained in
[Three different questions](../digging-deeper/health.md#1-three-different-questions).

## The probes in the API

`health_app` is a small app with the three paths: it's mounted inside the API.

<!-- test: file main.py -->
```python title="main.py" hl_lines="13 64"
"""L'avvio web, con FastAPI: uvicorn main:api --reload"""

from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException
from pydantic import BaseModel

from app.services.confirmations import Confirmations, InvalidLink
from app.services.subscriber_count import SubscriberCount
from app.services.subscriptions import AlreadySubscribed, Subscriptions
from bootstrap.app import app
from remige import Application, Config, resolve
from remige.asgi import RemigeMiddleware, health_app

# Il ponte tra FastAPI e Remige: "per questo parametro, chiedi Config al container".
# Allo stesso modo si chiedono i servizi dell'applicazione.
Impostazioni = Annotated[Config, Depends(lambda: resolve(Config))]
SubscriptionsService = Annotated[Subscriptions, Depends(lambda: resolve(Subscriptions))]
ConfirmationsService = Annotated[Confirmations, Depends(lambda: resolve(Confirmations))]
SubscriberCountService = Annotated[SubscriberCount, Depends(lambda: resolve(SubscriberCount))]

router = APIRouter()  # gli endpoint dell'API


class SubscribeRequest(BaseModel):
    """What the API receives to subscribe."""

    email: str
    name: str | None = None


@router.get("/")
def index(config: Impostazioni) -> dict[str, str]:
    return {"app": config.get_str("APP_NAME", "Newsletter"), "stato": "ok"}


@router.post("/subscribers", status_code=202)
def subscribe(request: SubscribeRequest, subscriptions: SubscriptionsService) -> dict[str, str]:
    try:
        subscriptions.subscribe(request.email, request.name)
    except AlreadySubscribed:
        pass  # the same answer: who is on the list stays private
    return {"message": "Check your inbox to confirm the subscription."}


@router.get("/subscribers/confirm")
def confirm(token: str, confirmations: ConfirmationsService) -> dict[str, str]:
    try:
        confirmations.confirm(token)
    except InvalidLink:
        raise HTTPException(400, "The link isn't valid, or it has expired.") from None
    return {"message": "Subscription confirmed: welcome!"}


@router.get("/subscribers/count")
def count(subscriber_count: SubscriberCountService) -> dict[str, int]:
    return {"subscribers": subscriber_count.get()}


def create_api(application: Application) -> FastAPI:
    """L'API, con uno scope Remige per richiesta: i test la creano con la loro applicazione."""
    api = FastAPI(title="Newsletter")
    api.add_middleware(RemigeMiddleware, application=application)
    api.mount("/health", health_app(application))  # (1)!
    api.include_router(router)
    return api


api = create_api(app)
```

1.  The three paths are `/health/livez`, `/health/readyz` and `/health/healthz`. They don't go
    through the FastAPI endpoints: they answer even if one of them has a problem.

With the API running:

```text
$ curl http://127.0.0.1:8000/health/livez
{"status": "ok"}
$ curl http://127.0.0.1:8000/health/readyz
{"status": "ok", "checks": {"database": {"status": "ok", "detail": "risponde (sqlite)", "duration_ms": 6, "critical": true}, "storage": {"status": "ok", "detail": "scrive e cancella", "duration_ms": 5, "critical": true}}}
```

In production (`APP_ENV=production`) the answers show only `{"status": "ok"}` or `fail`: the
detail names your services and their errors, and it's for whoever has `HEALTH_TOKEN`. See
[What shows in production](../digging-deeper/health.md#what-shows-in-production).

## The worker and the scheduler

The worker and the scheduler have no API to mount the paths on. They get them with an option:

```bash
remige queue:work --health-port 8081
remige schedule:work --health-port 8082
```

There `/livez` means more than "the process answers": the worker's loop is still going round.
A worker stuck on a call that never returns is restarted. The deployment chapter uses these
ports.

## The tests

<!-- test: file tests/test_health.py -->
```python title="tests/test_health.py"
from fastapi.testclient import TestClient

from remige import Application
from remige.modules.health import Health


def test_the_application_is_ready(app: Application, client: TestClient) -> None:
    report = app.resolve(Health).run()  # (1)!

    assert report.status == "ok", report.to_dict()


def test_the_probes_answer(client: TestClient) -> None:
    assert client.get("/health/livez").status_code == 200

    ready = client.get("/health/readyz")
    assert ready.status_code == 200
    assert set(ready.json()["checks"]) == {"database", "storage"}  # (2)!
```

1.  All the checks, as `remige health` runs them. It's a good smoke test: the application
    starts, its modules are configured, its services answer.
2.  `/readyz` looks only at the critical checks. The queue isn't there anyway in the tests:
    `QUEUE_DRIVER=sync` has no table to check.

And one more test for the log of the import, at the end of the file of chapter 10:

<!-- test: file tests/test_import_subscribers.py -->
```python title="tests/test_import_subscribers.py" hl_lines="1 50-61"
import logging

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


def test_the_import_leaves_a_line_in_the_log(
    app: Application, client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    app.resolve(Storage).put("imports/old.csv", "email\nada@example.com\nnot-an-email\n")

    with app.override(logging.Logger, logging.getLogger("test")), caplog.at_level("INFO", logger="test"):
        app.console.run(["subscribers:import", "imports/old.csv"])

    assert caplog.messages == [
        "Import of imports/old.csv: 1 new, 0 already subscribed",
        "Import of imports/old.csv: lines without a valid address: 1",
    ]
```

Remige's logger doesn't pass its lines to pytest. In the test it's replaced, for the
duration of the `with`, by a normal logger, whose lines `caplog` collects.

```bash
pytest
```

## What you have

| File | What it does |
|---|---|
| `bootstrap/app.py` | the health checks |
| `main.py` | `/health/livez`, `/health/readyz`, `/health/healthz` |
| `app/services/subscriber_import.py` | a line in the log for every import |
| `tests/test_health.py` | every check `ok`, and the probes |

Everything about health checks is in [Application health](../digging-deeper/health.md),
including your own checks and the Kubernetes probes step by step.

Next: [going to production](deploy.md).
