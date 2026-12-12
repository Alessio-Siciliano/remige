# Your first project

This page builds the same small application twice, one that registers users in a database:

1. **all in one file**, to see Remige's pieces in action;
2. **as a real project**, with folders, a `.env` file, a migration and a `remige` command of
   your own.

## All in one file

Copy this code into `app.py` and run it with `python app.py`.

<!-- test: esegui e confronta -->
```python title="app.py"
import sqlite3

from remige import Application, ServiceProvider, transactional


class Settings:
    """The configuration: no dependencies, the container creates it with Settings()."""

    def __init__(self) -> None:
        self.app_name = "Remige Example"


class UserRepository:
    """Talks to the database: just SQL, no logic."""

    def __init__(self, db: sqlite3.Connection) -> None:  # (1)!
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

    @transactional(sqlite3.Connection)  # (2)!
    def register(self, name: str) -> None:
        self.users.create_table()
        self.users.insert(name)
        total = self.users.count()
        print(f"[{self.settings.app_name}] '{name}' registered (users: {total})")


class AppProvider(ServiceProvider):
    def register(self) -> None:
        self.app.scoped(sqlite3.Connection, lambda: sqlite3.connect(":memory:"))  # (3)!
        self.app.singleton(Settings)  # (4)!


app = Application(providers=[AppProvider])

for name in ("Alice", "Bob"):
    with app.scope():  # (5)!
        app.resolve(UserService).register(name)  # (6)!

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
([Scopes and isolation](../architecture/scopes.md)).

## A real project

In a real application the pieces live in different folders, the database is a file (or
PostgreSQL), tables are created by migrations, and the built-in modules already provide the
connection.

### 1. The project, with `remige new`

```text
$ remige new shop
Creato il progetto in shop/: 13 file.

Ora:
  cd shop
  python -m venv .venv
  source .venv/bin/activate        # su Windows: .venv\Scripts\activate
  pip install -e ".[dev]"
  remige migrate
  pytest
```

Run the steps it prints ("Ora" means "Now"): at the end `pytest` already passes, with a first
test. This is the folder, with the two files you add on this page:

```text
shop/
├── app/
│   ├── __init__.py
│   ├── commands.py          # (you add it) the project's remige commands
│   └── services.py          # (you add it) the logic
├── bootstrap/
│   └── app.py               # creates the Application: remige finds it on its own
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

Everything about `remige new`, with the `--postgres` and `--fastapi` options, is in
[Installation](installation.md#creating-a-project-remige-new).

### 2. The settings

`remige new` has already written the `.env` file, with an SQLite database in the project
folder:

```ini title=".env"
APP_NAME=Shop
APP_ENV=local
DATABASE_URL=sqlite:///database.sqlite3
MAIL_DRIVER=log
```

Every setting is listed in [Configuration](configuration.md).

### 3. The table, with a migration

Remige's CLI messages are in Italian ("Creata" means "Created", "Eseguita" means "Ran"):

```text
$ remige make:migration create_products_table
Creata: database/migrations/2026_12_11_090000_create_products_table.py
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
Eseguita: 2026_12_11_090000_create_products_table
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

In the provider created by `remige new`, add the command in `boot()` (the other methods stay
as they are):

```python title="providers/app_provider.py"
from app.commands import AddProductCommand
from remige import ServiceProvider


class AppProvider(ServiceProvider):
    def boot(self) -> None:
        self.app.console.add(AddProductCommand)
```

`bootstrap/app.py` doesn't need touching: it already uses this provider.

```python title="bootstrap/app.py"
from providers.app_provider import AppProvider
from remige import DEFAULT_PROVIDERS, Application

app = Application(providers=[*DEFAULT_PROVIDERS, AppProvider])
```

`DEFAULT_PROVIDERS` enables the [built-in modules](../digging-deeper/modules.md): database,
mail, storage, cache, logging. `Catalog` doesn't need registering: it's a concrete class.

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
connection) and closes it at the end. Everything about the console is in
[Console](../basics/console.md).

## What's next?

- A web API with the same `Catalog`: [Web integration](../basics/web.md).
- Test data with a seeder: [Seeders](../database/seeding.md).
- Testing `Catalog` without a real database: [Testing an application](../testing/index.md).
