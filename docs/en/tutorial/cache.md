---
title: Counting the subscribers
---

# Counting the subscribers

**At the end of this chapter** the API says how many confirmed subscribers there are. The
number is counted once and then read from the **cache**; when someone confirms, it's counted
again.

## Why a cache

The newsletter's website shows "1,234 readers already" on every page, and asks the API for the
number each time. Counting means a query on the whole `subscribers` table, at every page view.
Yet the number changes rarely: only when someone confirms.

The cache keeps the number aside: the first request counts it, the following ones read it
ready-made. When it changes, the application **forgets** it, and the next request counts again.

## Turning on the cache

One more module in `bootstrap/app.py`:

<!-- test: file bootstrap/app.py -->
```python title="bootstrap/app.py" hl_lines="6 24"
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
    AppProvider,  # il tuo: i servizi e i comandi del progetto
]

app = Application(providers=ENABLED_PROVIDERS)
```

## Where the cache lives

By default the cache lives in the memory of the process. The newsletter has more than one
process (the API, the worker, the scheduler), and in production the API itself runs in several
copies: each would have its own number, and forgetting it in one wouldn't touch the others. So
the cache goes in the database, which every process sees. One line in `.env`:

```text title=".env"
CACHE_DRIVER=database
```

The values live in a table, and `remige cache:table` writes its migration:

```text
$ remige cache:table
Creato: database/migrations/2026_12_14_120000_create_cache_table.py
Ora: remige migrate
```

The file is ready, there is nothing to add:

<!-- test: file database/migrations/2026_12_14_120000_create_cache_table.py -->
```python title="database/migrations/2026_12_14_120000_create_cache_table.py"
"""Migrazione: la tabella della cache (remige cache:table)."""

from remige.modules.database import Connection, Migration


class CreateCacheTable(Migration):
    def up(self, db: Connection) -> None:
        # una riga per chiave: CACHE_DRIVER=database, condivisa da tutti i processi e i pod
        with self.schema.create("cache") as table:
            table.string("key").primary()  # la chiave: trovarla è immediato
            table.long_text("value")  # il valore, come testo JSON
            table.big_integer("expires_at").nullable()  # quando scade, in millisecondi Unix (NULL: mai)

    def down(self, db: Connection) -> None:
        with self.schema.table("cache") as table:
            table.drop_if_exists()
```

One row per key: the value, as JSON text, and when it expires.

```text
$ remige migrate
Eseguita: 2026_12_14_120000_create_cache_table
```

## The service

<!-- test: file app/services/subscriber_count.py -->
```python title="app/services/subscriber_count.py"
"""How many confirmed subscribers there are: counted once, then read from the cache."""

from remige.modules.cache import Cache
from remige.modules.database import Connection

KEY = "subscribers:count"


class SubscriberCount:
    def __init__(self, db: Connection, cache: Cache) -> None:
        self.db = db
        self.cache = cache

    def get(self) -> int:
        return int(self.cache.remember(KEY, self.count, ttl=3600))  # (1)!

    def count(self) -> int:
        """The query, run only when the cache doesn't have the number."""
        return self.db.table("subscribers").where_not_null("confirmed_at").count()

    def forget(self) -> None:
        """The number has changed: the next get() counts again."""
        self.cache.delete(KEY)
```

1.  `remember` reads the key; if it's missing, it calls `self.count`, saves the result and
    returns it. `ttl=3600` is a safety net: if one day the table changed without going through
    a confirmation, the number would fix itself within an hour.

- `KEY` is the name of the value in the cache. Keys are written like a path, from the general
  to the specific: `subscribers:count`.
- `forget` deletes the key. The service that reads the number is also the one that knows how
  to forget it: nobody else needs to know the key.

## The endpoint

<!-- test: file main.py -->
```python title="main.py" hl_lines="9 20 55-57"
"""L'avvio web, con FastAPI: uvicorn main:api --reload"""

from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException
from pydantic import BaseModel

from app.services.confirmations import Confirmations, InvalidLink
from app.services.subscriber_count import SubscriberCount
from app.services.subscriptions import AlreadySubscribed, Subscriptions
from bootstrap.app import app
from remige import Application, Config, resolve
from remige.asgi import RemigeMiddleware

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
    api.include_router(router)
    return api


api = create_api(app)
```

With the API running (`uvicorn main:api --reload`):

```text
$ curl http://127.0.0.1:8000/subscribers/count
{"subscribers":0}
```

The first time the number is counted; then it's in the `cache` table, with the key
`subscribers:count`.

## Forgetting it when it changes

The number changes when someone confirms, and chapter 7 already has an event for that: one
more listener is enough.

```text
$ remige make:listener ForgetSubscriberCount --event SubscriptionConfirmed
Creato: app/listeners/forget_subscriber_count.py
Collegalo nel `listen` di un provider: SubscriptionConfirmed: [ForgetSubscriberCount]
```

<!-- test: file app/listeners/forget_subscriber_count.py -->
```python title="app/listeners/forget_subscriber_count.py"
"""Listener: ForgetSubscriberCount."""

from app.events.subscription_confirmed import SubscriptionConfirmed
from app.services.subscriber_count import SubscriberCount


class ForgetSubscriberCount:
    after_commit = True  # (1)!

    def __init__(self, count: SubscriberCount) -> None:
        self.count = count

    def handle(self, event: SubscriptionConfirmed) -> None:
        self.count.forget()
```

1.  The event is launched inside the transaction of `confirm`, before the commit. Forgetting
    the number right away would be too early: a request arriving in that instant would count
    again without the new subscriber, and the cache would keep the old number for an hour.
    With `after_commit = True` the listener waits for the commit, when the new number is
    really in the table.

In the provider, the listener joins the other two. In `schedule` there's one more line too:

<!-- test: file providers/app_provider.py -->
```python title="providers/app_provider.py" hl_lines="4 15 36"
"""Il provider dell'applicazione: i servizi e i comandi del progetto."""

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
        # self.app.console.add(ReportCommand)

    # Con i moduli eventi e scheduler attivi, qui vanno anche gli eventi (listen = {...}) e le
    # attività pianificate (def schedule(self, schedule): ...): lo spiegano le loro guide.

    def schedule(self, schedule: Schedule) -> None:
        """The tasks that start by themselves, at their time."""
        schedule.call(SendWeeklySummary).weekly_on("monday", "08:00").without_overlapping()
        schedule.command("cache:prune").hourly()  # deletes the expired values from the table
```

An expired value is no longer read, but its row stays in the table: reading never writes.
`cache:prune` deletes the expired rows, and the scheduler of chapter 8 runs it every hour.

```text
$ remige event:list
SubscriptionConfirmed
  → SendWelcomeEmail
  → LogNewSubscriber
  → ForgetSubscriberCount   (after_commit)
```

## The tests

`tests/conftest.py` keeps `CACHE_DRIVER=memory`: every test has a new, empty cache, with
nothing to prepare. The new tests:

<!-- test: file tests/test_subscriber_count.py -->
```python title="tests/test_subscriber_count.py"
from datetime import UTC, datetime

from fastapi.testclient import TestClient

from remige import Application
from remige.modules.database import Connection
from remige.modules.mail import FakeMailer
from tests.test_confirmations import link_in


def subscribers(client: TestClient) -> object:
    return client.get("/subscribers/count").json()["subscribers"]


def test_at_first_nobody(client: TestClient) -> None:
    assert subscribers(client) == 0


def test_the_number_comes_from_the_cache(app: Application, client: TestClient) -> None:
    assert subscribers(client) == 0  # counted, and kept in the cache
    with app.scope():  # a confirmed subscriber written straight to the table, without the event
        db = app.resolve(Connection)
        db.table("subscribers").insert({"email": "ada@example.com", "confirmed_at": datetime.now(UTC)})
        db.commit()

    assert subscribers(client) == 0  # (1)!


def test_a_confirmation_updates_the_number(client: TestClient, mailer: FakeMailer) -> None:
    assert subscribers(client) == 0
    client.post("/subscribers", json={"email": "ada@example.com"})
    assert subscribers(client) == 0  # not confirmed yet

    [email] = mailer.assert_queued(subject="Confirm your subscription")
    client.get(link_in(email))

    assert subscribers(client) == 1  # the listener has forgotten the old number
```

1.  The subscriber is in the table, but the API still says 0: the number comes from the
    cache, and nobody said it changed. It's the proof that the cache works, and also the
    reason why the listener exists.

`link_in` comes from the confirmation tests of chapter 5: a test file can import from another
one, because `tests` is a package.

The summary's tests of chapter 8 need a change: they asked for the only task of Monday at 8,
and now at 8 `cache:prune` starts too. They look for the summary by its title:

<!-- test: file tests/test_weekly_summary.py -->
```python title="tests/test_weekly_summary.py" hl_lines="11-13 17-19 36"
from datetime import UTC, datetime, timedelta

from remige import Application
from remige.modules.database import Connection, Migrator
from remige.modules.mail import FakeMailer
from remige.modules.schedule import Schedule

MONDAY_8 = datetime(2026, 12, 14, 8, 0)


def due_at(app: Application, moment: datetime) -> list[str]:
    """The titles of the tasks that start at that minute."""
    return [task.title for task in app.resolve(Schedule).due(moment)]


def test_the_summary_leaves_on_monday_at_8(app: Application) -> None:
    assert "SendWeeklySummary" in due_at(app, MONDAY_8)  # (1)!
    assert "SendWeeklySummary" not in due_at(app, MONDAY_8.replace(hour=9))
    assert "SendWeeklySummary" not in due_at(app, MONDAY_8 + timedelta(days=1))


def test_the_summary_counts_the_week(app: Application, mailer: FakeMailer) -> None:
    now = datetime.now(UTC)
    with app.scope():
        app.resolve(Migrator).migrate()
        db = app.resolve(Connection)
        db.table("subscribers").insert(
            [
                {"email": "ada@example.com", "confirmed_at": now - timedelta(days=2)},  # this week
                {"email": "bob@example.com", "confirmed_at": now - timedelta(days=30)},  # earlier
                {"email": "eve@example.com", "confirmed_at": None},  # not confirmed yet
            ]
        )
        db.commit()

    [task] = [task for task in app.resolve(Schedule).due(MONDAY_8) if task.title == "SendWeeklySummary"]
    task.run(app)  # (2)!

    [email] = mailer.assert_queued(to="team@example.com", subject="The newsletter this week")
    assert (email.text or "").splitlines() == [
        "New subscribers this week: 1",
        "Confirmed subscribers in all: 2",
        "Still to confirm: 1",
    ]
```

1.  `due` answers the scheduler's question, "what is due at this minute?", for any moment:
    Monday at 8 is checked without waiting for Monday. The title is the name of the class.
2.  Runs the task as the scheduler does, in a scope of its own.

```bash
pytest
```

## What you have

| File | What it does |
|---|---|
| `app/services/subscriber_count.py` | counts the confirmed subscribers once, then reads the cache |
| `main.py` | `GET /subscribers/count` |
| `app/listeners/forget_subscriber_count.py` | forgets the number after a confirmation |
| `providers/app_provider.py` | links the listener, and cleans the cache every hour |
| `database/migrations/..._create_cache_table.py` | the cache's table |
| `.env` | `CACHE_DRIVER=database` |

Everything about the cache is in [Cache](../digging-deeper/cache.md), including `many`,
counters and locks.

Next: [a command](import.md) that imports subscribers from a CSV file.
