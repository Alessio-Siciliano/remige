# Testing an application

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
[`Config`](../getting-started/configuration.md#a-config-written-by-hand): no `.env`, no files on
disk, no real emails.

```python title="tests/conftest.py"
import pytest

from bootstrap.app import ENABLED_PROVIDERS
from remige import Application, Config


@pytest.fixture
def app() -> Application:
    config = Config(
        {
            "APP_ENV": "testing",
            "DATABASE_URL": "sqlite:///:memory:",
            "MAIL_DRIVER": "log",
            "STORAGE_DRIVER": "memory",
        }
    )
    application = Application(providers=ENABLED_PROVIDERS, config=config)
    yield application
    application.shutdown()
```

Every test gets a new application: singletons, cache and in-memory storage do not leak from one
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
| Storage | `MemoryStorage`, or `STORAGE_DRIVER=memory` | `get_text(...)`, `files(...)` |
| Cache | `MemoryCache(clock=...)`; `DatabaseCache` on SQLite for `add` and locks across processes | time passing, without waiting ([details](../digging-deeper/cache.md#in-tests)) |
| Log | `app.override(logging.Logger, logging.getLogger("test"))` + `caplog` | the lines written ([details](../digging-deeper/logging.md#in-tests)) |
| Database | `sqlite:///:memory:` | the rows, with `fetch_all` |
| Events | `app.override(Events, FakeEvents())` | `assert_dispatched(...)` ([details](../digging-deeper/events.md#10-in-tests-fakeevents)) |
| Queue | `app.override(Queue, FakeQueue())` | `assert_pushed(...)` ([details](../digging-deeper/queues.md#9-in-tests-fakequeue)) |
| Scheduler | `app.resolve(Schedule).due(datetime(...))` | which tasks run at that time ([details](../digging-deeper/scheduling.md#10-in-tests)) |
| Health | `app.resolve(Health).run()` | `report.ready`: the app starts and its services answer ([details](../digging-deeper/health.md#9-in-tests)) |
| Security | any `APP_KEY` and `HASH_SCRYPT_N=1024`; `Signer(..., clock=...)` | fast passwords, links that expire without waiting ([details](../digging-deeper/security.md#8-in-tests)) |

## The database in tests

With `DATABASE_URL=sqlite:///:memory:` every connection has a new, empty database: every scope
starts from scratch. Inside the scope create the tables with the migrations, then test the code.

```python
from remige.modules.database import Connection, Migrator


def test_catalog(app: Application) -> None:
    with app.scope():
        app.resolve(Migrator).migrate()          # the project's tables
        catalog = app.resolve(Catalog)
        catalog.add("Pencil", 120)
        assert catalog.all() == [{"name": "Pencil", "price": 120}]
```

The scope keeps a single connection open, so the in-memory database lives for the whole test.
For starting data use a [seeder](../database/seeding.md#7-in-tests):

```python
from remige.modules.database import SeederRunner

with app.scope():
    app.resolve(Migrator).migrate()
    app.resolve(SeederRunner).seed("CatalogSeeder")
```

!!! tip "Real PostgreSQL only where needed"

    Keep everyday tests on in-memory SQLite: they are fast and need no server. Put the tests for
    PostgreSQL-specific SQL aside (for example in `tests/integration`, with a pytest marker) and
    run them against a real database, in CI or when needed.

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
"120"])`, which returns the exit code. It opens **its own** scope, like `remige`: use a file
database (for example `sqlite:///{tmp_path}/test.db` with the `tmp_path` fixture), because an
in-memory one would vanish with the test's connection.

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
