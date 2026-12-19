---
title: "Testing an application"
---

Remige is built to be tested. Dependencies live in the constructor, so a service can be tested
even **without the container**, by passing it fake objects by hand. When you need the whole
application, `app.override()` replaces a service just for the duration of a block.

The examples use [pytest](https://docs.pytest.org/), but they apply to any tool.

## Without the container

The simplest way: build the service by hand.

```python
from remige.modules.mail import FakeMailer


def test_welcome_sends_the_email() -> None:
    mailer = FakeMailer()  # a Mailer that keeps emails instead of sending them
    Welcome(mailer).send("ada@example.com", "Ada")   # no Application
    mailer.assert_sent(to="ada@example.com", subject="Welcome!")
```

This is fine for a service's logic. When scopes, transactions or many dependencies come into
play, the real application is the better choice.

## An application for tests

A fixture creates an application with a hand-written
[`Config`](../getting-started/configuration.md#a-config-written-by-hand): no `.env`, no real
emails, and the only file is the database, in pytest's temporary folder (`tmp_path`).

```python title="tests/conftest.py"
from pathlib import Path

import pytest

from bootstrap.app import ENABLED_PROVIDERS
from remige import Application, Config


@pytest.fixture
def app(tmp_path: Path) -> Application:
    config = Config(
        {
            "APP_ENV": "testing",
            "DATABASE_URL": f"sqlite:///{tmp_path / 'database.sqlite3'}",
            "MAIL_DRIVER": "log",
            "STORAGE_ROOT": str(tmp_path / "storage"),
        }
    )
    application = Application(providers=ENABLED_PROVIDERS, config=config)
    yield application
    application.shutdown()
```

Every test gets a new application: singletons, cache and storage files do not leak from one
test to the next. The providers are the same as in `bootstrap/app.py` (`ENABLED_PROVIDERS`), so
the tests have the same modules as the application; the settings of a module that isn't enabled
are simply ignored. A project created with [`remige new`](../getting-started/installation.md#creating-a-project-remige-new)
already has this fixture, in `tests/conftest.py`.

## Replacing a service: `override`

`app.override(Type, obj)` replaces a service **only inside the `with` block**: whoever asks for
it (even indirectly, through autowiring) receives the fake object. On exit the real one comes
back.

```python
from remige.modules.mail import FakeMailer, Mailer


def test_sign_up_sends_the_email(app: Application) -> None:
    fake = FakeMailer()
    with app.override(Mailer, fake), app.scope():
        app.resolve(SignUp).register("ada@example.com")
    assert fake.sent_to("ada@example.com")
```

- The object keeps the original service's scope: an `override` of `Connection` applies to the
  scope, and `@transactional` keeps working.
- Remige does not close it and does not cache it: it belongs to the test.
- If the type is not a `Protocol`, the object must be an instance of it (`TypeError` otherwise).
- `with app.override(...) as fake:` returns the object, handy for creating it on the fly.

## Fakes for the included modules

| Module | For tests | What you check |
|---|---|---|
| Mail | `FakeMailer` | `sent`, `queued`, `sent_to(address)`, `assert_sent(...)`, `assert_queued(...)` ([details](../digging-deeper/mail.md#in-tests)) |
| Storage | `STORAGE_ROOT` in `tmp_path`: real files, in a new folder for every test | `files(...)`, `path(...).read_text()` ([details](../digging-deeper/storage.md#in-tests)) |
| Cache | `MemoryCache(clock=...)`; `DatabaseCache` on SQLite for `add` and locks across processes | time passing, without waiting ([details](../digging-deeper/cache.md#in-tests)) |
| Log | `app.override(logging.Logger, logging.getLogger("test"))` + `caplog` | the lines written ([details](../digging-deeper/logging.md#in-tests)) |
| Database | a SQLite file in `tmp_path` | the rows, with `fetch_all` |
| Events | `app.override(Events, FakeEvents())` | `assert_dispatched(...)` ([details](../digging-deeper/events.md#10-in-tests-fakeevents)) |
| Queue | `app.override(Queue, FakeQueue())` | `assert_pushed(...)` ([details](../digging-deeper/queues.md#9-in-tests-fakequeue)) |
| Scheduler | `app.resolve(Schedule).due(datetime(...))` | which tasks run at that time ([details](../digging-deeper/scheduling.md#10-in-tests)) |
| Health | `app.resolve(Health).run()` | `report.ready`: the app starts and its services answer ([details](../digging-deeper/health.md#9-in-tests)) |
| Security | any `APP_KEY` and `HASH_SCRYPT_N=1024`; `Signer(..., clock=...)` | fast passwords, links that expire without waiting ([details](../digging-deeper/security.md#8-in-tests)) |

## The database in tests

The database is a SQLite file in the test's temporary folder: every test starts with a new,
empty database, and every connection of the test sees the same one (the test's own, the API
requests', the commands'). Inside the scope create the tables with the migrations, then test
the code.

```python
from remige.modules.database import Connection, Migrator


def test_catalog(app: Application) -> None:
    with app.scope():
        app.resolve(Migrator).migrate()          # the project's tables
        catalog = app.resolve(Catalog)
        catalog.add("Pencil", 120)
        assert catalog.all() == [{"name": "Pencil", "price": 120}]
```

For starting data use a [seeder](../database/seeding.md#7-in-tests):

```python
from remige.modules.database import SeederRunner

with app.scope():
    app.resolve(Migrator).migrate()
    app.resolve(SeederRunner).seed("CatalogSeeder")
```

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Real PostgreSQL only where needed</span>


Keep everyday tests on SQLite: they are fast and need no server. Put the tests for
PostgreSQL-specific SQL aside (for example in `tests/integration`, with a pytest marker) and
run them against a real database, in CI or when needed.

</div>
</div>

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">Why not `sqlite:///:memory:`</span>


With `:memory:` every **connection** gets its own empty database. Every API request and
every command opens its own connection, so they wouldn't see the tables the test created.

</div>
</div>

## A web API, with FastAPI

Only if your project has one: Remige doesn't need a web framework, and works the same way in
commands, workers and scripts. With `--fastapi`, `remige new` builds the API in a function,
`create_api(application)`: the application runs it with the app from `bootstrap/app.py`, the
tests with theirs. The `client` fixture in `tests/conftest.py` runs the migrations and gives
you FastAPI's `TestClient`:

```python title="tests/conftest.py"
@pytest.fixture
def client(app: Application) -> Iterator[TestClient]:
    with app.scope():
        app.resolve(Migrator).migrate()  # the project's tables, from the migrations
    with TestClient(create_api(app)) as client:
        yield client
```

Every request goes through `RemigeMiddleware`, with its own scope, and uses the test's
database. With another ASGI framework the idea is the same: build the web app with the test's
application, and call it with that framework's test client.

```python
def test_add_a_product(app: Application, client: TestClient) -> None:
    response = client.post("/products", json={"name": "Pencil", "price": 120})
    assert response.status_code == 201
    with app.scope():  # what the API saved, read straight from the database
        assert app.resolve(Connection).table("products").count() == 1
```

## Commands

A command is a class like any other: you build it with its dependencies and call `handle()`.

```python
import argparse


def test_add_product(app: Application, capsys: pytest.CaptureFixture[str]) -> None:
    with app.scope():
        app.resolve(Migrator).migrate()
        command = app.resolve(AddProductCommand)
        code = command.handle(argparse.Namespace(name="Pencil", price=120))
    assert code == 0
    assert "Pencil: 1.20 €" in capsys.readouterr().out
```

To test argument parsing too there is `app.console.run(["catalog:add", "Pencil", "--price",
"120"])`, which returns the exit code. It opens **its own** scope, like `remige`, and sees the
test's database because it's a file.

## Async code

With [pytest-asyncio](https://pytest-asyncio.readthedocs.io/) `async def` tests use
`scope_async()`:

```python
import pytest


@pytest.mark.asyncio
async def test_catalog_async(app: Application) -> None:
    async with app.scope_async():
        products = await app.resolve(AsyncCatalog).all()
    assert products == []
```
