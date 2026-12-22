<p align="center">
  <img src="https://raw.githubusercontent.com/Alessio-Siciliano/remige/main/docs/public/assets/images/logo.svg" alt="Remige" width="520">
</p>

<p align="center">
  Class-based dependency injection with context-isolated scopes.
</p>

<p align="center">
  <a href="https://github.com/Alessio-Siciliano/remige/actions/workflows/ci.yml"><img src="https://github.com/Alessio-Siciliano/remige/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://scorecard.dev/viewer/?uri=github.com/Alessio-Siciliano/remige"><img src="https://api.scorecard.dev/projects/github.com/Alessio-Siciliano/remige/badge" alt="OpenSSF Scorecard"></a>
  <a href="https://codecov.io/gh/Alessio-Siciliano/remige"><img src="https://codecov.io/gh/Alessio-Siciliano/remige/graph/badge.svg" alt="Coverage"></a>
  <a href="https://pypi.org/project/remige/"><img src="https://img.shields.io/pypi/v/remige?label=PyPI" alt="PyPI"></a>
  <a href="https://pypi.org/project/remige/"><img src="https://img.shields.io/pypi/pyversions/remige?label=Python" alt="Python versions"></a>
  <a href="https://pypi.org/project/remige/"><img src="https://img.shields.io/pypi/status/remige?label=Status" alt="Development status"></a>
  <a href="https://alessio-siciliano.github.io/remige/"><img src="https://img.shields.io/badge/docs-English%20%7C%20Italiano-blue" alt="Documentation"></a>
  <a href="https://github.com/Alessio-Siciliano/remige/blob/main/LICENSE"><img src="https://img.shields.io/github/license/Alessio-Siciliano/remige?label=License" alt="License"></a>
  <a href="https://github.com/astral-sh/ruff"><img src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json" alt="Ruff"></a>
  <a href="https://mypy-lang.org/"><img src="https://www.mypy-lang.org/static/mypy_badge.svg" alt="Checked with mypy"></a>
</p>

> **remige** (Italian, *REH-mee-jeh*): a bird's flight feathers, the ones that give the wing its
> thrust. The name stands for lightness, precision and frictionless development: no
> boilerplate, just flight.

---

## Contents

- [What it is](#what-it-is)
- [Why Remige](#why-remige)
- [Installation](#installation)
- [Quickstart](#quickstart)
- [Architecture](#architecture)
- [Services and dependencies](#services-and-dependencies)
- [Scopes (lifetimes)](#scopes-lifetimes)
- [Context isolation](#context-isolation-the-heart-of-remige)
- [Built-in modules](#built-in-modules)
- [Migrations](#migrations)
- [Seeders](#seeders)
- [Transactions](#transactions)
- [Class-based CLI](#class-based-cli)
- [Web integration](#web-integration)
- [Suggested project layout](#suggested-project-layout)
- [Tests](#tests)
- [Roadmap](#roadmap)
- [Contributing](#contributing) · [Security](#security) · [License](#license)

> 📖 **Documentation:** <https://alessio-siciliano.github.io/remige/> (in English and
> [Italian](https://alessio-siciliano.github.io/remige/it/)), with guides, examples and the full
> command reference. The code, its messages and the CLI are in English.

## What it is

Remige brings a batteries-included developer experience to Python: services declare
their dependencies **in the constructor**, the container builds them by reading the **types**,
and *service providers* hold the configuration of each area of the application. Per-request
state lives in a **`contextvar`**, not in a global singleton.

```python
from remige import Application

class Greeting:
    def text(self) -> str:
        return "Hello from Remige!"

class Welcome:
    def __init__(self, greeting: Greeting) -> None:   # dependency declared in the constructor
        self.greeting = greeting

app = Application()
print(app.resolve(Welcome).greeting.text())           # -> Hello from Remige!
```

## Why Remige

- 🪶 **Lightweight, zero dependencies.** Standard library only; optional extras for drivers.
- 🎯 **Real types.** `app.resolve(UserService)` returns a `UserService`: no string keys, no
  `= None` parameters, and mypy/pyright check everything.
- 🧩 **Explicit dependencies.** They are visible in the constructor signature; in tests you can
  pass fakes by hand, without the container.
- 🔒 **True per-request isolation.** `scoped` state lives in a `contextvar`, so **asyncio tasks
  and threads never leak into each other**.
- 🛡️ **Errors instead of bugs.** Circular dependencies and `app_singleton` services capturing a
  `scoped` connection are rejected with a clear message; misconfiguration stops the app at
  startup, not at the first request.
- 🔋 **Batteries included.** Database with migrations, mail, storage, cache and log, ready
  to use, configured from `.env`, each replaceable with your own implementation.
- ⚡ **Async-ready.** Async drivers, `async def` commands, ASGI middleware.

## Installation

```bash
pip install remige
pip install "remige[postgres]"    # with the PostgreSQL driver
pip install "remige[crypto]"      # with data encryption (cryptography)
pip install "remige[mail-templates]"   # with HTML email templates (Jinja2)
pip install "remige[zip-password]"     # with password-protected zip archives (AES-256)
```

Remige is in beta (`0.1.0bN`): the API is the one meant for the 1.0, but a release can still
change it, and every such change is listed under ⚠️ Breaking changes. What each version promises, and how to upgrade: [Versions and compatibility](https://alessio-siciliano.github.io/remige/project/compatibility/).

Requires **Python 3.12+** (tested up to 3.15). Without extras, Remige has no dependencies.

To start a new project, ready to install and test:

```bash
pipx install remige               # once, as a command-line tool (or: uv tool install remige)
remige new shop                   # add --sqlite or --postgres for the database, --fastapi for a web API
```

Details: [Creating a project](https://alessio-siciliano.github.io/remige/getting-started/installation/#creating-a-project-remige-new).

## Quickstart

```python
import sqlite3
from remige import Application, ServiceProvider, transactional

class UserRepository:
    def __init__(self, db: sqlite3.Connection) -> None:
        self.db = db

    def add(self, name: str) -> None:
        self.db.execute("CREATE TABLE IF NOT EXISTS users(name TEXT)")
        self.db.execute("INSERT INTO users(name) VALUES (?)", (name,))

class UserService:
    def __init__(self, users: UserRepository) -> None:
        self.users = users

    @transactional(sqlite3.Connection)   # commit at the end, rollback on exception
    def register(self, name: str) -> None:
        self.users.add(name)

class AppProvider(ServiceProvider):
    def register(self) -> None:
        self.app.scoped(sqlite3.Connection, lambda: sqlite3.connect("app.db"))

app = Application(providers=[AppProvider])

with app.scope():                        # one "request": one connection, closed at the end
    app.resolve(UserService).register("Alice")
```

`UserRepository` and `UserService` need no registration: they are concrete classes, so the
container builds them on its own by resolving their constructors.

## Architecture

<p align="center">
  <img src="https://raw.githubusercontent.com/Alessio-Siciliano/remige/main/docs/public/assets/images/architecture.svg" alt="Remige architecture" width="760">
</p>

- **`Application`** owns the **`Container`**, loads the **`ServiceProvider`s** and runs the
  **CLI**. It is a plain object: several isolated applications can live in the same process.
- The **`Container`** builds services by reading constructor types (*autowiring*).
- Each execution opens a **`Scope`**, made active in the **`contextvar`** of the current context:
  that is where `scoped` instances live.

Details in [Service container](https://alessio-siciliano.github.io/remige/architecture/container/).

## Services and dependencies

```python
app.scoped(DbConnection, open_connection)     # key + factory
app.singleton(Payments, CardPayments)         # abstract interface -> implementation
app.singleton(Settings)                       # the class itself, built by the container
app.instance(Config, loaded_config)           # a ready-made object

service = app.resolve(UserService)            # type: UserService
```

- Unregistered **concrete classes** are built automatically (as `transient`).
- **Abstract classes, `Protocol`s and built-in types** (`str`, `int`, ...) must be registered.
- A **factory** can ask for dependencies through its annotated parameters.
- `Application` and `Container` can be injected too.

**`ServiceProvider`s** group registrations by area: first `register()` on every
provider, then `boot()` on every provider.

```python
class NewsletterProvider(ServiceProvider):
    def register(self) -> None:
        self.app.singleton(Subscribers, DatabaseSubscribers)

    def boot(self) -> None:
        self.app.console.add(SendNewsletterCommand)

app = Application(providers=[AppProvider, NewsletterProvider])
```

## Scopes (lifetimes)

| Scope | Registration | Instance lifetime | Use case |
|---|---|---|---|
| `transient` | `app.transient(...)` | new on every resolution | validators, DTOs, stateless helpers |
| `scoped` | `app.scoped(...)` | one per current context (request/task/command) | DB connections, sessions, unit of work |
| `app_singleton` | `app.singleton(...)` | one per `Application` instance (**not** process-global) | HTTP clients, logger, cache, config |

An `app_singleton` **cannot** depend on a `scoped` service, not even indirectly: it would keep it
alive past the end of the request. The container rejects it with `ScopeMismatchError`.

## Context isolation (the heart of Remige)

A global singleton suffers from coupling between tests and from race conditions with
async/threads. Remige avoids this by binding the **scope** to the execution context through
`contextvars`: every asyncio task and every thread gets **its own** copy, so two concurrent
requests never share the same `scoped` instances.

<p align="center">
  <img src="https://raw.githubusercontent.com/Alessio-Siciliano/remige/main/docs/public/assets/images/scope-lifecycle.svg" alt="Scope lifecycle" width="820">
</p>

Two requests in parallel, each with its own connection:

```python
class Request:
    def __init__(self, db: DbConnection) -> None:
        self.db = db

    async def handle(self) -> None:
        await asyncio.sleep(0.05)                  # yields control to the other request
        assert resolve(DbConnection) is self.db    # same instance within the same scope

async def request() -> None:
    async with app.scope_async():
        await app.resolve(Request).handle()

await asyncio.gather(request(), request())         # different, isolated connections
```

This guarantee is covered by a dedicated test: [`tests/container/test_scope.py`](https://github.com/Alessio-Siciliano/remige/blob/main/tests/container/test_scope.py).

## Built-in modules

Remige ships with database, mail, storage, cache, log, events, queues, a
scheduler, security and health checks, using only the standard library. **None of them is on by
itself**: a module is enabled by adding its provider to the application's providers (in a
project created with `remige new`, the `ENABLED_PROVIDERS` list in `bootstrap/app.py`), and
configured with settings (`.env` file or environment variables). A service that asks for a
module that isn't enabled stops with a message saying which provider to add, and in which file.
Modules are loaded lazily: you only pay for what you use. See
[Enabling modules](https://alessio-siciliano.github.io/remige/digging-deeper/modules/#enabling-modules).

```python
from remige import Application, DatabaseProvider, MailProvider
from remige.modules.database import Connection
from remige.modules.mail import Mailer, Message

class Welcome:
    def __init__(self, db: Connection, mailer: Mailer) -> None:
        self.db = db
        self.mailer = mailer

    def send(self, user_id: int) -> None:
        user = self.db.fetch_one("SELECT name, email FROM users WHERE id = ?", (user_id,))
        self.mailer.send(Message(to=user["email"], subject="Welcome!", text=f"Hi {user['name']}!"))

app = Application(providers=[DatabaseProvider, MailProvider])
```

| Module | Ask for in the constructor | Implementations (chosen by settings) |
|---|---|---|
| `remige.modules.database` | `Connection` | SQL databases: SQLite, PostgreSQL with the `postgres` extra (`DATABASE_URL`) |
| `remige.modules.mail` | `Mailer` | SMTP with failover, log, `.eml` files (`MAIL_DRIVER`): text and HTML, cc/bcc, attachments with the right MIME type, inline images, one-click unsubscribe, queued sending with retries only for temporary errors, `MailSending`/`MailSent` events, `mail:test`; HTML templates with the `mail-templates` extra (`MailTemplates`); `FakeMailer` for tests |
| `remige.modules.storage` | `Storage` | the files in a folder (`STORAGE_ROOT`), with safe paths |
| `remige.modules.archive` | nothing: two functions | `create_archive`/`extract_archive` for `.zip` and `.tar`(`.gz`/`.bz2`/`.xz`): safe extraction (no paths outside, no links, size and file limits against zip bombs, nothing overwritten); AES-256 zip passwords with the `zip-password` extra |
| `remige.modules.cache` | `Cache` | in memory or in a database table shared by every pod (`CACHE_DRIVER`, `CACHE_TTL`, `CACHE_TABLE`): `many`, `remember`, atomic `add`/`increment`, locks, async; `cache:table`, `cache:clear`, `cache:prune` |
| `remige.modules.log` | `logging.Logger`, always on | standard output or file (`LOG_LEVEL`, `LOG_FILE`) |
| `remige.modules.events` | `Events` | events and listeners, also after the commit or in the queue; `FakeEvents` for tests |
| `remige.modules.queue` | `Queue` | jobs run at once or by `remige queue:work` (`QUEUE_DRIVER`); `FakeQueue` for tests |
| `remige.modules.schedule` | `Schedule` | scheduled tasks in the code, run by `remige schedule:run` every minute or `remige schedule:work` |
| `remige.modules.security` | `Hasher`, `Signer`, `Encrypter` | passwords with scrypt, signed and expiring links with HMAC (`APP_KEY`, `remige key:generate`); encryption with the `crypto` extra |
| `remige.modules.health` | `Health` | `remige health` and `/livez`, `/readyz`, `/healthz` for Kubernetes: database, storage, cache, queue, scheduler and your own checks |

Every module is an interface: to use Redis, S3 or another SQL database, register your own
implementation and your services stay unchanged. NoSQL databases (MongoDB, ...) do not go
through the database module, which is for SQL: they have different interfaces and will get
their own modules.

Queries can be written in SQL or with the **query builder**, which quotes names and always
passes values as parameters; rows can come back as your own classes (dataclasses, Pydantic
models, ...). See [Query builder](https://alessio-siciliano.github.io/remige/database/query-builder/).

```python
@dataclass
class User:
    id: int
    name: str

users = db.table("users").select("id", "name").where("active", True).order_by("name").into(User).get()
page = db.table("posts").latest().paginate(page=2, per_page=20)    # page.items, page.total, ...
db.table("posts").where("id", 7).increment("views")
```

With `DB_POOL=true` PostgreSQL connections come from a **pool** (`psycopg_pool`, included in the
`postgres` extra): each request borrows an open connection and gives it back, instead of
connecting every time.

Settings are **checked at startup**: a `DATABASE_URL` without a driver, a missing `MAIL_HOST`
or an invalid `LOG_LEVEL` make `Application(...)` raise a `ConfigError` right away, instead of
failing on a user's first request.

## Migrations

Schema changes live in **versioned files next to your code**, and run from the terminal with
the `remige` command:

```text
$ remige make:migration create_users_table   # -> database/migrations/2026_12_10_153000_create_users_table.py
$ remige migrate
$ remige migrate:rollback
```

```python
from remige.modules.database import Connection, Migration

class CreateUsersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("users") as table:
            table.id()
            table.string("email").unique()
            table.foreign_id("team_id").nullable().references("teams").null_on_delete()
            table.timestamps()

    def down(self, db: Connection) -> None:
        with self.schema.table("users") as table:
            table.drop_if_exists()
```

`self.schema` is the **schema builder**: tables, columns, indexes, keys and `CHECK` constraints in
Python, with the SQL written for your database, so the same migration runs on SQLite (3.35+) and
PostgreSQL (17+). Every change lives in a `with` block: columns can be added, renamed, changed
(`table.text("bio").nullable().change()`) and dropped, and tables renamed or dropped. Partial,
expression and full-text indexes, enums and any database type (`table.custom(...)`) are covered;
on SQLite, changes it has no `ALTER TABLE` for are made by safely rebuilding the table, keeping
data, indexes, triggers and constraints. Raw SQL is always one `db.execute(...)` away. Full guide:
[Schema builder](https://alessio-siciliano.github.io/remige/database/schema/). How the module is organised, and how to add a
database: [Database internals](https://alessio-siciliano.github.io/remige/database/internals/).

| Command | What it does |
|---|---|
| `remige make:migration name` | creates a migration, prefilled from the name (`create_x_table`, `add_y_to_x_table`) |
| `remige migrate [--step] [--seed]` | runs pending migrations in a new batch (then the seeders) |
| `remige migrate --pretend [--output FILE] [--dialect D]` | prints the SQL it would run, or writes it to a ready-to-run file, even for another database |
| `remige migrate:status` | shows which migrations ran, and in which batch |
| `remige migrate:rollback [--step N] [--pretend] [--output FILE]` | undoes the last batch (or the last N migrations) |
| `remige migrate:reset` | undoes every migration |
| `remige migrate:refresh [--step N] [--seed]` | undoes and re-runs |
| `remige migrate:fresh [--seed]` | drops every table and re-runs everything |
| `remige schema:dump [--prune]` | saves the current schema to `database/schema/`; an empty database loads it before the newer migrations |
| `remige schema:import [--table T] [--file F]` | writes a migration from tables that already exist |

Every command accepts `--path` (another folder) and, with `APP_ENV=production`, asks for
confirmation unless `--force` is given. Each migration runs in a **transaction**: if it fails,
its changes are rolled back and the following ones do not run (on SQLite and PostgreSQL this
includes `CREATE`/`ALTER TABLE`). Full guide:
[Migrations](https://alessio-siciliano.github.io/remige/database/migrations/). A step-by-step project is in
[Your first project](https://alessio-siciliano.github.io/remige/getting-started/first-project/).

Data the application always needs (settings, roles, states), loaded **once per database**, go in
a data migration, with `db.insert/update/delete` writing the right placeholders for each driver:

```python
class CreateSettingsTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("settings") as table:
            table.string("key", 100).primary()
            table.text("value").nullable()
        db.insert("settings", [{"key": "site.name", "value": "My shop"}, {"key": "vat", "value": "22"}])

    def down(self, db: Connection) -> None:
        with self.schema.table("settings") as table:
            table.drop_if_exists()
```

### Import and export in SQL

Everything the schema builder writes can be written **for any supported database**, and what
already exists in SQL can be read back into Python:

```text
$ remige db:export                                         # storage/exports/export_<date>_<time>.sql
$ remige db:export backup.sql                              # schema and data, in storage/exports/backup.sql
$ remige db:export --per-table                             # one file per table, in a folder
$ remige db:export prod.sql --dialect postgresql           # ...or for PostgreSQL, from SQLite
$ remige db:import                                         # every .sql in database/imports, all or nothing
$ remige db:import prod.sql                                # just database/imports/prod.sql
$ remige migrate --pretend --output install.sql --dialect postgresql   # install script
$ remige schema:import                                     # existing tables -> a migration
$ remige make:seeder StatesSeeder --from-table states      # table rows -> a seeder
```

Guide: [Import and export](https://alessio-siciliano.github.io/remige/database/import-export/). Adding another SQL database (driver, dialect, table
inspection): [Adding a database](https://alessio-siciliano.github.io/remige/database/new-database/).

## Seeders

Seeders fill the database with initial or sample data. They are classes in
`database/seeders/`, with their dependencies in the constructor like any service, and run in a
**single transaction**: if one fails, nothing is left behind.

```python
# database/seeders/database_seeder.py
from remige.modules.database import Seeder

from .users_seeder import UsersSeeder

class DatabaseSeeder(Seeder):
    def run(self) -> None:
        self.call(UsersSeeder)       # seeders call each other, in order
```

```python
# database/seeders/users_seeder.py
from remige.modules.database import Connection, Seeder

class UsersSeeder(Seeder):
    def __init__(self, db: Connection) -> None:
        self.db = db

    def run(self) -> None:
        self.db.execute("INSERT INTO users (name) VALUES (?)", ("Ada",))
```

```text
$ remige make:seeder UsersSeeder           # -> database/seeders/users_seeder.py
$ remige db:seed                           # runs DatabaseSeeder
$ remige db:seed --class UsersSeeder
$ remige migrate:fresh --seed              # clean database, full of sample data
$ remige make:seeder RolesSeeder --from-table roles   # a seeder with a table's rows
```

Seeders can also load SQL files, one or a whole folder (`self.run_sql_file("cities.sql")`,
`self.run_sql_file("catalog")`, from the seeders folder or `database/imports`), inside the same
transaction.

Guide: [Seeding](https://alessio-siciliano.github.io/remige/database/seeding/).

## Transactions

`@transactional` is Remige's only decorator, because it adds *behaviour* around a method instead
of injecting dependencies: `commit()` at the end, `rollback()` and re-raise on exception. It
also works with async drivers (on `async def` methods), and nested transactions join the outer
one. See [Transactions](https://alessio-siciliano.github.io/remige/database/transactions/).

```python
class AccountService:
    def __init__(self, db: Connection) -> None:
        self.db = db

    @transactional(Connection)
    def transfer(self, source: int, target: int, amount: int) -> None:
        self.db.execute("UPDATE accounts SET balance = balance - ? WHERE id = ?", (amount, source))
        self.db.execute("UPDATE accounts SET balance = balance + ? WHERE id = ?", (amount, target))
```

## Class-based CLI

Every application can add **its own commands** (data imports, reports, cleanups, ...) and run
them with `remige`, next to the built-in ones. Every command is a subclass of `Command`:
arguments and options via `argparse`, dependencies in the constructor, execution inside an
isolated scope. See [Console](https://alessio-siciliano.github.io/remige/basics/console/).

```python
class UsersReportCommand(Command):
    name = "report:users"
    help = "Show how many users signed up recently"

    def __init__(self, users: UserRepository) -> None:
        self.users = users

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--days", type=int, default=7)

    def handle(self, args: argparse.Namespace) -> int:
        print(f"New users: {self.users.signed_up_in_last(args.days)}")
        return 0

app.console.add(UsersReportCommand)
```

The `remige` command finds your application (`--app module:variable`, the `REMIGE_APP`
variable, or an `app` in `bootstrap/app.py`, `app.py` or `main.py`) and runs your commands next to
the built-in ones:

```text
$ remige report:users --days 30
$ remige --help
$ python -m remige --help     # same thing
```

## Web integration

`RemigeMiddleware` opens a scope for every HTTP request, with any ASGI framework (FastAPI,
Starlette, Litestar, ...). See [Web integration](https://alessio-siciliano.github.io/remige/basics/web/), with a complete FastAPI example.

```python
api = FastAPI()
api.add_middleware(RemigeMiddleware, application=app)
```

In `async def` endpoints use `AsyncConnection` (same methods, with `await`) so queries do not
block the event loop; in plain `def` endpoints, which run in a thread, use `Connection`.

## Suggested project layout

A layout for applications built with Remige:

```text
my_project/
├── app/
│   ├── commands/        # CLI commands (Command subclasses)
│   ├── services/        # business logic: classes with constructor dependencies
│   ├── repositories/    # data access
│   └── models/          # models / DTOs
├── database/
│   ├── migrations/      # schema changes (remige make:migration, remige migrate)
│   ├── seeders/         # initial and sample data (remige make:seeder, remige db:seed)
│   └── schema/          # schema snapshot (remige schema:dump), optional
├── providers/           # ServiceProviders: register services in the container
├── bootstrap/
│   └── app.py           # creates the Application with ENABLED_PROVIDERS, the enabled modules
├── storage/             # application files (STORAGE_ROOT)
├── .env                 # settings: DATABASE_URL, MAIL_*, ... (kept out of git)
└── main.py              # web / worker entry point
```

More on each folder in [Directory structure](https://alessio-siciliano.github.io/remige/getting-started/structure/).

## Tests

The suite uses pytest and mirrors the package layout, so you can test one part at a time:

```bash
uv sync --all-extras                     # the exact versions used by CI, with the dev tools
pytest                                   # unit tests: no real services, 100% coverage
pytest tests/modules/database            # one package
pytest --cov                             # with coverage
pytest -m integration tests/integration  # against a real PostgreSQL (REMIGE_TEST_POSTGRES_URL)
```

In your own tests, `app.override()` swaps a service for a fake within a block:

```python
with app.override(Mailer, FakeMailer()), app.scope():
    app.resolve(SignUp).register("ada@example.com")
```

## Roadmap

- [x] **Type-based autowiring**: dependencies resolved from constructor annotations.
- [x] **ASGI integration**: middleware that opens a scope for every HTTP request.
- [x] **`argparse` per command**: typed options and arguments in the CLI.
- [x] **Built-in modules**: database, mail, storage, cache, log, events, queue, scheduler.
- [x] **PostgreSQL driver** as an extra: `pip install "remige[postgres]"`.
- [x] **Migrations**, with batches, rollback, `--pretend` and `schema:dump`.
- [x] **Seeders**: `remige db:seed`, also after `migrate --seed`.
- [x] **Async database connections**: `AsyncConnection` for `async def` endpoints.
- [x] **Test overrides**: swap a service for a fake within a block, then restore it.
- [x] **Connection pooling** for PostgreSQL: `DB_POOL=true`.
- [x] **Schema builder** for migrations and seeders: tables, columns, indexes, keys and
  constraints in Python, for SQLite and PostgreSQL.
- [x] **Query builder**: `db.table("users").where(...).get()`, sync and async, with pagination
  and rows as objects (`into(User)`).
- [x] **Events and listeners**: `events.dispatch(UserRegistered(...))`, listeners linked in a
  provider's `listen` dictionary, also after the commit (`after_commit`) or in the queue
  (`queued`).
- [x] **Queues and jobs**: `queue.push(SendInvoice(order_id=7))`, run by `remige queue:work`,
  with attempts, backoff and failed jobs.
- [x] **Scheduler**: tasks at fixed times written in a provider's `schedule()` method, run by
  `remige schedule:run` (cron, Kubernetes CronJob) or `remige schedule:work`.
- [x] **`remige new`**: a new project with folders, settings, dependencies and a first test,
  optionally with the database, SQLite (`--sqlite`) or PostgreSQL (`--postgres`), and a FastAPI
  app (`--fastapi`).
- [x] **Modules off until enabled**: `ENABLED_PROVIDERS` in `bootstrap/app.py`, with explicit
  errors naming the provider to add and the file.
- [x] **Passwords, signing and encryption**: `Hasher` (scrypt), `Signer` (HMAC, with expiry
  and a required `purpose`) from the standard library, `Encrypter` (AES-GCM) with the `crypto`
  extra; `remige key:generate` with key rotation.
- [x] **Mail for today's email**: text and HTML, cc/bcc, attachments with the right type,
  inline images, one-click unsubscribe, queued sending that retries only temporary errors,
  SMTP failover, `remige mail:test`.
- [ ] **Email templates**: HTML emails from templates (Jinja2) in `resources/mail/`.
- [ ] **Schema builder dialects** for MySQL/MariaDB, then SQL Server.
- [ ] **More optional drivers**: Redis for the cache, MySQL, ...
- [ ] **Async factories**: services created with `await` (e.g. `asyncpg.connect()`).

Details in the [CHANGELOG](https://github.com/Alessio-Siciliano/remige/blob/main/CHANGELOG.md).

## Contributing

Pull requests are welcome: see [CONTRIBUTING.md](https://github.com/Alessio-Siciliano/remige/blob/main/CONTRIBUTING.md). Every change to
scope handling must come with a concurrency test.

## Security

Found a vulnerability? Please do not open a public issue: follow
[SECURITY.md](https://github.com/Alessio-Siciliano/remige/blob/main/SECURITY.md).

## License

[MIT](https://github.com/Alessio-Siciliano/remige/blob/main/LICENSE) © 2026 Alessio Siciliano
