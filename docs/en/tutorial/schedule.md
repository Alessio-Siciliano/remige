---
title: A weekly summary
---

# A weekly summary

**At the end of this chapter** every Monday at 8 whoever runs the newsletter receives an email
with the week's numbers. Nobody presses a button: a third process, the **scheduler**, starts
it on time.

## Who starts it

Until now every piece of work started because of someone: a request to the API, a link
opened, an email waiting in the queue. The summary has nobody: it starts because it's Monday
at 8. That's what the scheduler is for: a list of **tasks**, each with its time, and a process
that looks at the clock every minute and starts the tasks that are due.

## Turning on the scheduler

One more module in `bootstrap/app.py`:

<!-- test: file bootstrap/app.py -->
```python title="bootstrap/app.py" hl_lines="11 27"
"""Qui nasce l'applicazione: il comando remige, il server web e i worker usano questa `app`."""

from providers.app_provider import AppProvider
from remige import (
    Application,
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
    SecurityProvider,  # the signed links
    EventsProvider,  # the events, and who reacts to them
    MailProvider,  # the emails
    QueueProvider,  # the queue the emails leave from
    ScheduleProvider,  # the tasks that start on time
    AppProvider,  # il tuo: i servizi e i comandi del progetto
]

app = Application(providers=ENABLED_PROVIDERS)
```

## Who receives it

The address of the team is a setting of the project, like `APP_URL` in chapter 5. One line in
`.env`:

```text title=".env"
TEAM_EMAIL=team@example.com
```

## The task

A task is a class with a `handle` method, like a listener without the event. Create the
folder `app/tasks` and in it the file:

<!-- test: file app/tasks/send_weekly_summary.py -->
```python title="app/tasks/send_weekly_summary.py"
"""The week's numbers, by email to whoever runs the newsletter."""

from datetime import UTC, datetime, timedelta

from remige import Config
from remige.modules.database import Connection
from remige.modules.mail import Mailer, Message


class SendWeeklySummary:
    def __init__(self, db: Connection, mailer: Mailer, config: Config) -> None:
        self.db = db
        self.mailer = mailer
        self.team = config.require("TEAM_EMAIL")  # (1)!

    def handle(self) -> None:  # (2)!
        week_ago = datetime.now(UTC) - timedelta(days=7)
        new = self.db.table("subscribers").where("confirmed_at", ">=", week_ago).count()
        confirmed = self.db.table("subscribers").where_not_null("confirmed_at").count()
        waiting = self.db.table("subscribers").where_null("confirmed_at").count()
        self.mailer.queue(
            Message(
                to=self.team,
                subject="The newsletter this week",
                text=(
                    f"New subscribers this week: {new}\n"
                    f"Confirmed subscribers in all: {confirmed}\n"
                    f"Still to confirm: {waiting}"
                ),
            )
        )
```

1.  `require` instead of `get_str`: the summary has no sensible default address. If
    `TEAM_EMAIL` is missing, the task fails with a message that names the setting, instead of
    sending the numbers to a made-up address.
2.  What the scheduler calls, at the time of the task. Like a service, the class asks for its
    dependencies in the constructor: the container creates it at every run.

- The three numbers are three queries on the table of chapter 3. `confirmed_at` is saved in
  UTC (chapter 5), so the week is counted in UTC too.
- The task doesn't send the email: it puts it in the queue, as everywhere else. It takes a
  few milliseconds, and the worker of chapter 6 does the sending, with its retries.

!!! tip "Long work: a job"

    The tasks of the same minute run one after another. If one day the summary had to read
    thousands of rows, schedule a [job](../digging-deeper/queues.md) instead
    (`schedule.job(...)`): the scheduler only puts it in the queue, and a worker runs it. See
    [Writing the tasks](../digging-deeper/scheduling.md#1-writing-the-tasks).

## When

The list of tasks goes in a `schedule` method of the provider, next to the `listen` of
chapter 7:

<!-- test: file providers/app_provider.py -->
```python title="providers/app_provider.py" hl_lines="6 8 32-34"
"""Il provider dell'applicazione: i servizi e i comandi del progetto."""

from app.events.subscription_confirmed import SubscriptionConfirmed
from app.listeners.log_new_subscriber import LogNewSubscriber
from app.listeners.send_welcome_email import SendWelcomeEmail
from app.tasks.send_weekly_summary import SendWeeklySummary
from remige import ServiceProvider
from remige.modules.schedule import Schedule


class AppProvider(ServiceProvider):
    # what happens after an event: the event, and its listeners in order
    listen = {
        SubscriptionConfirmed: [SendWelcomeEmail, LogNewSubscriber],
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
```

The line reads as it is written:

- `call(SendWeeklySummary)`: the task, the class above;
- `weekly_on("monday", "08:00")`: every Monday at 8, on the server's clock;
- `without_overlapping()`: never twice. If by mistake two schedulers were running (two copies
  of the application, or a forgotten terminal), only one of them would send the summary.

`without_overlapping()` keeps its lock in the database, in a table of the scheduler.
`remige schedule:table` writes its migration:

```text
$ remige schedule:table
Creato: database/migrations/2026_12_14_110000_create_scheduled_tasks_table.py
Ora: remige migrate
```

The file is ready, there is nothing to add:

<!-- test: file database/migrations/2026_12_14_110000_create_scheduled_tasks_table.py -->
```python title="database/migrations/2026_12_14_110000_create_scheduled_tasks_table.py"
"""Migrazione: la tabella delle attività pianificate (remige schedule:table)."""

from remige.modules.database import Connection, Migration


class CreateScheduledTasksTable(Migration):
    def up(self, db: Connection) -> None:
        # una riga per attività: il suo stato e il lucchetto di without_overlapping()
        with self.schema.create("scheduled_tasks") as table:
            table.string("task_key").primary()  # chi è: cosa fa e quando, uguale su ogni server
            table.string("title")  # il nome leggibile
            table.string("expression")  # l'orario, in formato cron
            table.big_integer("created_at")  # quando è comparsa la prima volta
            table.big_integer("last_due_at").nullable()  # l'ultima volta che toccava a lei
            table.big_integer("last_run_at").nullable()  # l'ultima volta che è partita
            table.string("last_status").nullable()  # in corso, fatta o fallita
            table.integer("last_duration_ms").nullable()  # quanto è durata
            table.text("last_error").nullable()  # perché è fallita
            table.string("locked_by").nullable()  # chi la sta eseguendo (without_overlapping)
            table.big_integer("locked_until").nullable()  # fino a quando il lucchetto è chiuso

    def down(self, db: Connection) -> None:
        with self.schema.table("scheduled_tasks") as table:
            table.drop_if_exists()
```

One row per task: how its last run went, and the lock. It's also how, in the chapter on health
checks, `remige health` will tell whether the scheduler is really running.

```text
$ remige migrate
Eseguita: 2026_12_14_110000_create_scheduled_tasks_table
```

## Seeing the list

```text
$ remige schedule:list
Quando     Prossima          Attività
0 8 * * 1  2026-12-21 08:00  SendWeeklySummary   (without_overlapping)
```

("Quando" means "When", "Prossima" "Next", "Attività" "Task".) The time is written as a cron
expression, `0 8 * * 1`: minute 0, hour 8, any day of the month, any month, day of the week 1,
Monday. The next run is the one to check: here, next Monday at 8.

## Three processes

The scheduler is one more command, in a third terminal, next to the API and the worker:

```bash
remige schedule:work
```

```text
Scheduler avviato: controllo le attività all'inizio di ogni minuto. Ctrl+C per fermarlo.
```

("Scheduler avviato: controllo le attività all'inizio di ogni minuto" means "Scheduler
started: I check the tasks at the start of every minute".) It stays on, and on Monday at 8 it
writes:

```text
2026-12-21 08:00:00  SendWeeklySummary                        in corso
2026-12-21 08:00:00  SendWeeklySummary                        fatta (20 ms)
```

The email is in the queue: the worker sends it, and with `MAIL_DRIVER=log` it appears in the
worker's terminal. To see what happens without waiting for Monday, there are the tests.

!!! info "The time is the server's"

    `08:00` is 8 on the clock of the computer that runs the scheduler. On your computer it's
    your time; servers in the cloud are often in UTC, one or two hours behind Italy.
    `SCHEDULE_TIMEZONE=Europe/Rome` in `.env` gives the tasks the Italian time, wherever the
    server is. See [Time zone](../digging-deeper/scheduling.md#4-time-zone).

## The tests

The tests of the summary need the fake mailer of chapter 5. Two test files using it are a
good reason to move it to `tests/conftest.py`, where every test can ask for it. In the same
file, the team's address for the tests:

<!-- test: file tests/conftest.py -->
```python title="tests/conftest.py" hl_lines="13 31 48-52"
"""Un'applicazione nuova per ogni test, con gli stessi moduli di bootstrap/app.py."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from bootstrap.app import ENABLED_PROVIDERS
from main import create_api
from remige import Application, Config
from remige.modules.database import Migrator
from remige.modules.mail import FakeMailer, Mailer


@pytest.fixture
def app(tmp_path: Path) -> Iterator[Application]:
    # Le impostazioni dei test, al posto di .env: valgono per i moduli che attivi.
    config = Config(
        {
            "APP_ENV": "testing",
            "APP_KEY": "chiave-solo-per-i-test-lunga-almeno-32-caratteri",
            "HASH_SCRYPT_N": "1024",  # password veloci da calcolare: solo nei test
            # un database nuovo per ogni test, in un file: lo vedono tutte le connessioni del
            # test (le richieste all'API e i comandi aprono ognuno la sua)
            "DATABASE_URL": f"sqlite:///{tmp_path / 'database.sqlite3'}",
            "MAIL_DRIVER": "log",  # niente email vere
            "STORAGE_DRIVER": "memory",  # niente file su disco
            "CACHE_DRIVER": "memory",
            "QUEUE_DRIVER": "sync",  # i job partono subito
            "TEAM_EMAIL": "team@example.com",  # who receives the weekly summary
        }
    )
    application = Application(providers=ENABLED_PROVIDERS, config=config)
    yield application
    application.shutdown()


@pytest.fixture
def client(app: Application) -> Iterator[TestClient]:
    """L'API, con l'applicazione e il database di questo test."""
    with app.scope():
        app.resolve(Migrator).migrate()  # le tabelle del progetto, dalle migrazioni
    with TestClient(create_api(app)) as client:
        yield client


@pytest.fixture
def mailer(app: Application) -> Iterator[FakeMailer]:
    """The emails stay here, instead of leaving."""
    with app.override(Mailer, FakeMailer(sender="newsletter@example.com")) as fake:
        yield fake
```

In `tests/test_confirmations.py` delete the fixture, and the imports only it used. The tests
don't change: they ask for `mailer` as before, and pytest finds it in `conftest.py`.

<!-- test: file tests/test_confirmations.py -->
```python title="tests/test_confirmations.py"
from fastapi.testclient import TestClient

from remige import Application
from remige.modules.database import Connection
from remige.modules.mail import FakeMailer, Message


def link_in(email: Message) -> str:
    return next(word for word in (email.text or "").split() if word.startswith("http"))


def confirmed_at(app: Application) -> object:
    with app.scope():
        return app.resolve(Connection).table("subscribers").value("confirmed_at")


def test_the_link_in_the_email_confirms(app: Application, client: TestClient, mailer: FakeMailer) -> None:
    client.post("/subscribers", json={"email": "ada@example.com"})

    [email] = mailer.assert_queued(to="ada@example.com", subject="Confirm your subscription")
    response = client.get(link_in(email))

    assert response.status_code == 200
    assert confirmed_at(app) is not None


def test_a_changed_link_confirms_nothing(app: Application, client: TestClient, mailer: FakeMailer) -> None:
    client.post("/subscribers", json={"email": "ada@example.com"})
    [email] = mailer.assert_queued(to="ada@example.com")

    response = client.get(link_in(email).replace("token=", "token=x"))  # the token changed

    assert response.status_code == 400
    assert confirmed_at(app) is None


def test_subscribing_again_sends_no_other_email(client: TestClient, mailer: FakeMailer) -> None:
    client.post("/subscribers", json={"email": "ada@example.com"})
    client.post("/subscribers", json={"email": "ada@example.com"})

    mailer.assert_queued(to="ada@example.com", times=1)


def test_whoever_confirms_is_welcomed(client: TestClient, mailer: FakeMailer) -> None:
    client.post("/subscribers", json={"email": "ada@example.com", "name": "Ada"})
    [email] = mailer.assert_queued(subject="Confirm your subscription")

    client.get(link_in(email))

    [welcome] = mailer.assert_queued(to="ada@example.com", subject="Welcome to the newsletter")
    assert welcome.text is not None and welcome.text.startswith("Hi Ada,")


def test_the_link_opened_twice_welcomes_once(client: TestClient, mailer: FakeMailer) -> None:
    client.post("/subscribers", json={"email": "ada@example.com"})
    [email] = mailer.assert_queued(subject="Confirm your subscription")

    client.get(link_in(email))
    client.get(link_in(email))

    mailer.assert_queued(subject="Welcome to the newsletter", times=1)
```

The new tests: when the summary leaves, and what it says.

<!-- test: file tests/test_weekly_summary.py -->
```python title="tests/test_weekly_summary.py"
from datetime import UTC, datetime, timedelta

from remige import Application
from remige.modules.database import Connection, Migrator
from remige.modules.mail import FakeMailer
from remige.modules.schedule import Schedule

MONDAY_8 = datetime(2026, 12, 14, 8, 0)


def test_the_summary_leaves_on_monday_at_8(app: Application) -> None:
    schedule = app.resolve(Schedule)

    assert [task.title for task in schedule.due(MONDAY_8)] == ["SendWeeklySummary"]  # (1)!
    assert schedule.due(MONDAY_8.replace(hour=9)) == []
    assert schedule.due(MONDAY_8 + timedelta(days=1)) == []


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

    [task] = app.resolve(Schedule).due(MONDAY_8)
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
| `app/tasks/send_weekly_summary.py` | counts the week's subscribers and queues the email |
| `providers/app_provider.py` | says when: every Monday at 8, never twice |
| `database/migrations/..._create_scheduled_tasks_table.py` | the scheduler's table: the last runs and the locks |
| `tests/conftest.py` | the fake mailer, now for every test, and `TEAM_EMAIL` |
| `.env` | `TEAM_EMAIL` |

The newsletter now runs as three processes: the API, the worker and the scheduler. How to keep
the scheduler running in production is in the deployment chapter, and in
[Running the scheduler](../digging-deeper/scheduling.md#6-running-the-scheduler-schedulerun-or-schedulework).
Everything about the scheduler is in [Task scheduling](../digging-deeper/scheduling.md).

Next: [the subscriber count](cache.md), kept in the cache.
