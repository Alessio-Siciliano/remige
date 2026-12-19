---
title: A weekly summary
---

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
```python title="bootstrap/app.py" hl_lines="10 25"
"""The application is created here: the remige command, the web server and the workers use this `app`."""

from providers.app_provider import AppProvider
from remige import (
    Application,
    DatabaseProvider,
    EventsProvider,
    MailProvider,
    QueueProvider,
    ScheduleProvider,
    SecurityProvider,
)

# The modules turned on. No Remige module is on by default: to use one (database, mail,
# cache, queue, scheduler...) add its provider here, as the modules guide explains:
# https://alessio-siciliano.github.io/remige/digging-deeper/modules/
# Module providers go before AppProvider: if two register the same service the last one wins,
# so AppProvider can replace one with your own.
ENABLED_PROVIDERS = [
    DatabaseProvider,  # the database of DATABASE_URL (SQLite)
    SecurityProvider,  # the signed links
    EventsProvider,  # the events, and who reacts to them
    MailProvider,  # the emails
    QueueProvider,  # the queue the emails leave from
    ScheduleProvider,  # the tasks that start on time
    AppProvider,  # yours: the project's services and commands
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
        self.team = config.require("TEAM_EMAIL")  # (1)

    def handle(self) -> None:  # (2)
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

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Long work: a job</span>


The tasks of the same minute run one after another. If one day the summary had to read
thousands of rows, schedule a [job](../digging-deeper/queues.md) instead
(`schedule.job(...)`): the scheduler only puts it in the queue, and a worker runs it. See
[Writing the tasks](../digging-deeper/scheduling.md#1-writing-the-tasks).

</div>
</div>

## When

The list of tasks goes in a `schedule` method of the provider, next to the `listen` of
chapter 7:

<!-- test: file providers/app_provider.py -->
```python title="providers/app_provider.py" hl_lines="6 8 32-34"
"""The application provider: the project's services and commands."""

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
        """Registers the services in the container.

        Concrete classes don't need registering: Remige builds them on its own, with the
        dependencies of their constructor. Register interfaces and shared services here.
        """
        # self.app.singleton(Payments, CardPayments)

    def boot(self) -> None:
        """Called once every provider has registered its services."""
        # self.app.console.add(ReportCommand)

    # With the events and scheduler modules turned on, the events (listen = {...}) and the
    # scheduled tasks (def schedule(self, schedule): ...) go here too: their guides explain how.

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
Created: database/migrations/2026_12_14_110000_create_scheduled_tasks_table.py
Next: remige migrate
```

The file is ready, there is nothing to add:

<!-- test: file database/migrations/2026_12_14_110000_create_scheduled_tasks_table.py -->
```python title="database/migrations/2026_12_14_110000_create_scheduled_tasks_table.py"
"""Migration: the scheduled tasks table (remige schedule:table)."""

from remige.modules.database import Connection, Migration


class CreateScheduledTasksTable(Migration):
    def up(self, db: Connection) -> None:
        # one row per task: its state and the lock of without_overlapping()
        with self.schema.create("scheduled_tasks") as table:
            table.string("task_key").primary()  # which task: what it does and when, the same on every server
            table.string("title")  # the readable name
            table.string("expression")  # the schedule, in cron format
            table.big_integer("created_at")  # when it first appeared
            table.big_integer("last_due_at").nullable()  # the last time it was due
            table.big_integer("last_run_at").nullable()  # the last time it started
            table.string("last_status").nullable()  # running, done or failed
            table.integer("last_duration_ms").nullable()  # how long it took
            table.text("last_error").nullable()  # why it failed
            table.string("locked_by").nullable()  # who is running it (without_overlapping)
            table.big_integer("locked_until").nullable()  # until when the lock is held

    def down(self, db: Connection) -> None:
        with self.schema.table("scheduled_tasks") as table:
            table.drop_if_exists()
```

One row per task: how its last run went, and the lock. It's also how, in the chapter on health
checks, `remige health` will tell whether the scheduler is really running.

```text
$ remige migrate
Migrated: 2026_12_14_110000_create_scheduled_tasks_table
```

## Seeing the list

```text
$ remige schedule:list
Schedule   Next              Task
0 8 * * 1  2026-12-21 08:00  SendWeeklySummary   (without_overlapping)
```

The time is written as a cron expression, `0 8 * * 1`: minute 0, hour 8, any day of the month,
any month, day of the week 1, Monday. The next run is the one to check: here, next Monday at 8.

## Three processes

The scheduler is one more command, in a third terminal, next to the API and the worker:

```bash
remige schedule:work
```

```text
2026-12-18 17:40:02,118 INFO     remige.schedule: Scheduler started: checking the tasks at the start of every minute. Ctrl+C to stop it.
```

It stays on, and on Monday at 8 it writes:

```text
2026-12-21 08:00:00,003 DEBUG    remige.schedule: Task SendWeeklySummary: running
2026-12-21 08:00:00,023 INFO     remige.schedule: Task SendWeeklySummary: done in 20 ms
```

The email is in the queue: the worker sends it, and with `MAIL_DRIVER=log` it appears in the
worker's terminal. To see what happens without waiting for Monday, there are the tests.

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">The time is the server's</span>


`08:00` is 8 on the clock of the computer that runs the scheduler. On your computer it's
your time; servers in the cloud are often in UTC, one or two hours behind Italy.
`SCHEDULE_TIMEZONE=Europe/Rome` in `.env` gives the tasks the Italian time, wherever the
server is. See [Time zone](../digging-deeper/scheduling.md#4-time-zone).

</div>
</div>

## The tests

The tests of the summary need the fake mailer of chapter 5. Two test files using it are a
good reason to move it to `tests/conftest.py`, where every test can ask for it. In the same
file, the team's address for the tests:

<!-- test: file tests/conftest.py -->
```python title="tests/conftest.py" hl_lines="13 31 48-52"
"""A fresh application for each test, with the same modules as bootstrap/app.py."""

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
    # The test settings, instead of .env: they apply to the modules you turn on.
    config = Config(
        {
            "APP_ENV": "testing",
            "APP_KEY": "a-key-only-for-tests-at-least-32-characters-long",
            "HASH_SCRYPT_N": "1024",  # passwords that are quick to hash: only in tests
            # a fresh database for each test, in a file: every connection of the test sees it
            # (API requests and commands each open their own)
            "DATABASE_URL": f"sqlite:///{tmp_path / 'database.sqlite3'}",
            "MAIL_DRIVER": "log",  # no real emails
            "STORAGE_ROOT": str(tmp_path / "storage"),  # an empty folder for every test
            "CACHE_DRIVER": "memory",
            "QUEUE_DRIVER": "sync",  # jobs run right away
            "TEAM_EMAIL": "team@example.com",  # who receives the weekly summary
        }
    )
    application = Application(providers=ENABLED_PROVIDERS, config=config)
    yield application
    application.shutdown()


@pytest.fixture
def client(app: Application) -> Iterator[TestClient]:
    """The API, with the application and the database of this test."""
    with app.scope():
        app.resolve(Migrator).migrate()  # the project's tables, from the migrations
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

    assert [task.title for task in schedule.due(MONDAY_8)] == ["SendWeeklySummary"]  # (1)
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
    task.run(app)  # (2)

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
