---
title: "Your first project"
---

This page builds the same small application twice, one that registers users in a database:

1. **all in one file**, to see Remige's pieces in action;
2. **as a real project**, with folders, a `.env` file, a migration and a `remige` command of
   your own.

## All in one file

Copy this code into `app.py` and run it with `python app.py`.

<!-- test: run and compare -->
```python title="app.py"
import sqlite3

from remige import Application, ServiceProvider, transactional


class Settings:
    """The configuration: no dependencies, the container creates it with Settings()."""

    def __init__(self) -> None:
        self.app_name = "Remige Example"


class UserRepository:
    """Talks to the database: just SQL, no logic."""

    def __init__(self, db: sqlite3.Connection) -> None:  # (1)
        self.db = db

    def create_table(self) -> None:
        self.db.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT)")

    def insert(self, name: str) -> None:
        self.db.execute("INSERT INTO users (name) VALUES (?)", (name,))

    def count(self) -> int:
        return int(self.db.execute("SELECT count(*) FROM users").fetchone()[0])


class UserService:
    """The logic: uses the repository and the configuration."""

    def __init__(self, users: UserRepository, settings: Settings) -> None:
        self.users = users
        self.settings = settings

    @transactional(sqlite3.Connection)  # (2)
    def register(self, name: str) -> None:
        self.users.create_table()
        self.users.insert(name)
        total = self.users.count()
        print(f"[{self.settings.app_name}] '{name}' registered (users: {total})")


class AppProvider(ServiceProvider):
    def register(self) -> None:
        self.app.scoped(sqlite3.Connection, lambda: sqlite3.connect(":memory:"))  # (3)
        self.app.singleton(Settings)  # (4)


app = Application(providers=[AppProvider])

for name in ("Alice", "Bob"):
    with app.scope():  # (5)
        app.resolve(UserService).register(name)  # (6)

app.shutdown()
```

1.  Dependencies are declared **in the constructor, with types**. The container reads
    `sqlite3.Connection` and passes in the current request's connection.
2.  `@transactional` calls `commit()` at the end of the method and `rollback()` if it raises
    an exception. See [Transactions](../database/transactions.md).
3.  **`scoped`**: one connection per scope (per "request"), closed at the end. It needs a
    *factory* (the `lambda`) because a connection can't be created with `sqlite3.Connection()`.
4.  **`singleton`**: a single instance for the whole application.
5.  Each `with app.scope()` is a "request": inside it, everyone gets the same connection.
6.  `UserService` and `UserRepository` are **not registered**: they are concrete classes, and
    the container builds them on its own.

```text
[Remige Example] 'Alice' registered (users: 1)
[Remige Example] 'Bob' registered (users: 1)
```

The count is `1` both times: each scope has **its own** connection, to a brand-new, empty
in-memory database. That's isolation between requests, the heart of Remige
([Scopes and isolation](../under-the-hood/scopes.md)).

## A real project

In a real application the pieces live in different folders, the database is a file (or
PostgreSQL), tables are created by migrations, and Remige's database module already provides
the connection. In Remige **no module is on by itself**: you turn the database on yourself, in
step 2.

### 1. The project, with `remige new`

```text
$ remige new shop
Created the project in shop/: 13 files.

Next:
  cd shop
  python -m venv .venv
  source .venv/bin/activate        # on Windows: .venv\Scripts\activate
  pip install -e ".[dev]"
  pytest
```

Run the steps it prints: at the end `pytest` already passes, with a first
test. This is the folder, with the two files you add on this page:

```text
shop/
├── app/
│   ├── __init__.py
│   ├── commands.py          # (you add it) the project's remige commands
│   └── services.py          # (you add it) the logic
├── bootstrap/
│   └── app.py               # creates the Application and picks the modules: remige finds it on its own
├── database/
│   └── migrations/          # created by remige make:migration
├── providers/
│   └── app_provider.py      # registers services and commands
├── tests/
│   ├── conftest.py          # a new application for every test
│   └── test_app.py
├── .env                     # the settings (kept out of git)
├── .env.example
└── pyproject.toml           # the dependencies: remige, and pytest for development
```

Everything about `remige new`, with the `--sqlite`, `--postgres` and `--fastapi` options, is in
[Installation](installation.md#creating-a-project-remige-new).

### 2. Turning the database on

The project you just created has no modules on: the `ENABLED_PROVIDERS` list in
`bootstrap/app.py` only contains your `AppProvider`. The catalog needs the database: add
`DatabaseProvider` to the list, **before** `AppProvider`:

```python title="bootstrap/app.py"
"""The application is created here: the remige command, the web server and the workers use this `app`."""

from providers.app_provider import AppProvider
from remige import Application, DatabaseProvider

ENABLED_PROVIDERS = [
    DatabaseProvider,  # the database of DATABASE_URL
    AppProvider,  # yours: the project's services and commands
]

app = Application(providers=ENABLED_PROVIDERS)
```

and in the `.env` file, which `remige new` has already written, say which database to use: an
SQLite file in the project folder.

```ini title=".env"
APP_NAME=Shop
APP_ENV=local
APP_KEY=...
DATABASE_URL=sqlite:///database.sqlite3
```

From now on `remige --help` also shows the database commands (`make:migration`, `migrate`...)
and services can ask for `Connection`. Had you forgotten `DatabaseProvider`, the first service
asking for the connection would stop with a message saying what to do:

```text
'Connection' is required by 'Catalog', but the database module is not active.
To turn it on, add DatabaseProvider to the application's providers, in bootstrap/app.py:

    from remige import DatabaseProvider

    ENABLED_PROVIDERS = [
        ...,
        DatabaseProvider,
    ]

Guide: https://alessio-siciliano.github.io/remige/database/getting-started/
```

With `remige new shop --sqlite` (or `--postgres`) the database is already on, with SQLite (or
PostgreSQL). How to turn on
the other modules (mail, cache, queue...) is in
[Included modules](../modules/index.md#enabling-modules); every setting is listed in
[Configuration](configuration.md).

### 3. The table, with a migration

```text
$ remige make:migration create_products_table
Created: database/migrations/2026_12_11_090000_create_products_table.py
```

The file is already set up to create the table: add the columns.

```python title="database/migrations/2026_12_11_090000_create_products_table.py"
from remige.modules.database import Connection, Migration


class CreateProductsTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("products") as table:
            table.id()
            table.string("name")
            table.integer("price")  # in cents
            table.timestamps()

    def down(self, db: Connection) -> None:
        with self.schema.table("products") as table:
            table.drop_if_exists()
```

```text
$ remige migrate
Migrated: 2026_12_11_090000_create_products_table
```

Migrations are explained in [Migrations](../database/migrations.md), columns in
[Schema builder](../database/schema.md).

### 4. The service

```python title="app/services.py"
from typing import Any

from remige import transactional
from remige.modules.database import Connection


class Catalog:
    def __init__(self, db: Connection) -> None:
        self.db = db

    @transactional(Connection)
    def add(self, name: str, price: int) -> None:
        self.db.insert("products", {"name": name, "price": price})

    def all(self) -> list[dict[str, Any]]:
        return self.db.fetch_all("SELECT name, price FROM products ORDER BY name")
```

`Connection` comes from the built-in database module: it's the request's connection, opened
from `DATABASE_URL` and closed at the end. `insert` writes the row without any SQL
([Connections and queries](../database/getting-started.md)).

### 5. A command

```python title="app/commands.py"
import argparse

from app.services import Catalog
from remige import Command


class AddProductCommand(Command):
    name = "catalog:add"
    help = "Adds a product to the catalog"

    def __init__(self, catalog: Catalog) -> None:
        self.catalog = catalog

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("name")
        parser.add_argument("--price", type=int, required=True, help="in cents")

    def handle(self, args: argparse.Namespace) -> int:
        self.catalog.add(args.name, args.price)
        for product in self.catalog.all():
            print(f"{product['name']}: {product['price'] / 100:.2f} €")
        return 0
```

### 6. The provider and the application

A **provider** (`ServiceProvider`) is the class where you tell Remige what your application has:
which services to register and which commands to add to the CLI. Every Remige module has its own
provider (`DatabaseProvider`, `CacheProvider`...); `AppProvider`, created by `remige new` in
`providers/app_provider.py`, is yours.

When the application starts, it calls two methods on every provider, in order:

1. **`register()`** on all providers — where services are registered in the container;
2. **`boot()`** on all providers — when every service is already registered and ready to use.

Commands go in `boot()` (`register()` stays as it is). Everything about providers and their two
phases is in [Service providers](../under-the-hood/providers.md).

```python title="providers/app_provider.py"
from app.commands import AddProductCommand
from remige import ServiceProvider


class AppProvider(ServiceProvider):
    def boot(self) -> None:
        self.app.console.add(AddProductCommand)
```

`bootstrap/app.py` doesn't need touching again: `AppProvider` is already in `ENABLED_PROVIDERS`,
after `DatabaseProvider` (step 2). And `Catalog` doesn't need registering in `AppProvider`
either: when a class is a plain Python class whose constructor arguments have type annotations,
the container reads those types and builds the chain on its own (**autowiring** — see
[Service container](../under-the-hood/container.md)):

<!-- test: translated -->
```text
remige catalog:add
 └─ loads bootstrap/app.py → app
     └─ builds AddProductCommand → its constructor asks for catalog: Catalog
         └─ Catalog is a plain class → the container builds it
             └─ its constructor asks for db: Connection → registered by DatabaseProvider
```

### 7. Try it

```text
$ remige catalog:add Pencil --price 120
Pencil: 1.20 €
$ remige catalog:add Eraser --price 80
Eraser: 0.80 €
Pencil: 1.20 €
$ remige --help
...
 catalog
  catalog:add          Adds a product to the catalog
...
```

`remige` finds `bootstrap/app.py` on its own, opens a scope for the command (and therefore a
connection — see [Scopes and isolation](../under-the-hood/scopes.md)) and closes it at the end.
Everything about the console is in [Commands](../modules/console.md).

## What's next?

- A web API with the same `Catalog`: [Web integration](../modules/web.md).
- Test data with a seeder: [Seeders](../database/seeding.md).
- Testing `Catalog` without a real database: [Testing an application](testing.md).
