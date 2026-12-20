---
title: "Seeders"
---

**Seeders** fill the database with data: the initial data that is always needed (roles,
categories, an admin user) or test data for development. They are Python classes in
`database/seeders/`, run with `remige db:seed`.

[Migrations](migrations.md) create the tables; seeders fill them.

## In short

```text
$ remige make:seeder DatabaseSeeder        # the main seeder
$ remige make:seeder UsersSeeder           # one seeder per area
$ remige db:seed                           # runs DatabaseSeeder
$ remige db:seed --class UsersSeeder       # runs a single seeder
$ remige migrate:fresh --seed              # recreates the database and fills it
$ remige make:seeder StatusesSeeder --from-table statuses   # a seeder with a table's rows
$ remige make:seeder DemoSeeder --path tests/seeders   # in another folder (db:seed --path too)
```

Every option, with all the allowed and rejected combinations: [Commands](../modules/console.md#built-in-commands).

Data the application must **always** have, loaded only once (configuration, roles, statuses), is
better placed in a [data migration](migrations.md#3-data-in-migrations-first-run-configuration):
the difference is explained [below](#9-seeder-or-data-migration).

## 1. Where they live

```text
my_project/
└── database/
    ├── migrations/
    └── seeders/
        ├── __init__.py              # created by make:seeder
        ├── database_seeder.py       # DatabaseSeeder: the one `remige db:seed` runs
        ├── users_seeder.py          # UsersSeeder
        └── products_seeder.py       # ProductsSeeder
```

Each file contains one (or more) subclasses of `Seeder`. The folder can be changed with the
`SEEDERS_PATH` setting or, for a single command, with `--path`. Files starting with `_` are
ignored: they're a good place for shared helper functions.

## 2. Writing a seeder

```text
$ remige make:seeder UsersSeeder
Created: database/seeders/users_seeder.py
```

```python title="database/seeders/users_seeder.py"
from remige.modules.database import Connection, Seeder


class UsersSeeder(Seeder):
    def __init__(self, db: Connection) -> None:
        self.db = db

    def run(self) -> None:
        for name, email in [("Ada", "ada@example.com"), ("Alan", "alan@example.com")]:
            self.db.execute("INSERT INTO users (name, email) VALUES (?, ?)", (name, email))
```

To insert rows without writing SQL, the connection has `insert`, `update` and `delete`: they
write the right placeholders for the database (`?` on SQLite, `%s` on PostgreSQL), so the seeder
works everywhere.

```python title="database/seeders/users_seeder.py"
class UsersSeeder(Seeder):
    def __init__(self, db: Connection) -> None:
        self.db = db

    def run(self) -> None:
        self.db.insert(
            "users",
            [
                {"name": "Ada", "email": "ada@example.com"},
                {"name": "Alan", "email": "alan@example.com", "admin": True},
            ],
        )
        self.db.update("users", {"verified": True}, {"email": ["ada@example.com"]})
```

A seeder is a service like any other: **dependencies are requested in the constructor**, and
Remige builds them. So you can use your own repositories and services instead of SQL, with the
same rules (e.g. passwords hashed by the registration service):

```python title="database/seeders/admin_seeder.py"
class AdminSeeder(Seeder):
    def __init__(self, registration: Registration) -> None:
        self.registration = registration

    def run(self) -> None:
        self.registration.register("admin@example.com", password="changeme")
```

## 3. The main seeder

`remige db:seed` runs `DatabaseSeeder`, which calls the others **in the right order** (users
first, then the orders that use them) with `call()`:

```python title="database/seeders/database_seeder.py"
# database/seeders/database_seeder.py
from remige.modules.database import Seeder

from .orders_seeder import OrdersSeeder
from .users_seeder import UsersSeeder


class DatabaseSeeder(Seeder):
    def run(self) -> None:
        self.call(UsersSeeder, OrdersSeeder)
```

Seeders import each other with `from .file_name import Class`: Remige loads the folder as a
package. The `__init__.py` file created by `make:seeder` lets mypy and editors follow these
imports.

```text
$ remige db:seed
Seeded: DatabaseSeeder
Seeded: UsersSeeder
Seeded: OrdersSeeder
```

### What a seeder writes and calls

| Function | Async | What it does |
|---|---|---|
| `Seeder.run()` | — | you write it: it inserts the data; Remige calls it when the seeder runs |
| `Seeder.call(*seeders)` | — | runs other seeders, in order, each built with its dependencies; outside `db:seed` (e.g. in a test) it just runs them one after the other |
| `Seeder.run_sql_file(path, dialect=None)` | — | runs an SQL file, or all the `.sql` files of a folder in name order, in the seeders' transaction, and returns how many statements ran; a relative path is looked up in `SEEDERS_PATH`, then in `IMPORTS_PATH`; it stops before running anything if a file is for another database ([details](#5-examples)) |
| `SeederRunner.seed(name="DatabaseSeeder")` | — | from code (e.g. in tests): runs the seeder and the ones it calls in a single transaction and returns their names, in order; if the seeder doesn't exist or fails it raises `SeederError` and nothing is left behind |

## 4. One transaction for everything

All the seeders of a `db:seed` run in **a single transaction**: there is only one commit at the
end, and if a seeder fails nothing is left, not even what earlier seeders wrote.

```text
$ remige db:seed
2026-12-15 10:12:40,551 ERROR    remige: Command db:seed failed: The seeder 'OrdersSeeder' failed: UNIQUE constraint failed: orders.id
```

So seeders don't need `commit()`, and an error never leaves the database half-filled.

### The schema builder in seeders

Tables are usually created by a migration. When a seeder needs one (a staging table, test data
with its own structure), it can ask for `Schema` in its constructor: it's the same
[schema builder](schema.md) as in migrations, on the seeder's connection, and its changes are
part of the same transaction.

```python title="database/seeders/demo_seeder.py"
from remige.modules.database import Connection, Schema, Seeder


class DemoSeeder(Seeder):
    def __init__(self, db: Connection, schema: Schema) -> None:
        self.db = db
        self.schema = schema

    def run(self) -> None:
        with self.schema.create("demo") as table:
            table.if_not_exists()
            table.id()
            table.string("name")
        self.db.execute("INSERT INTO demo (name) VALUES ('Ada')")
```

## 5. Examples

**Generated test data**, plenty and varied, with `random` and a fixed seed (every run produces the
same data, handy for reproducing a bug):

```python title="database/seeders/fake_users_seeder.py"
import random
from datetime import datetime, timedelta

from remige.modules.database import Connection, Seeder

NAMES = ["Ada", "Alan", "Grace", "Linus", "Margaret", "Dennis", "Barbara", "Ken"]


class FakeUsersSeeder(Seeder):
    def __init__(self, db: Connection) -> None:
        self.db = db

    def run(self) -> None:
        rng = random.Random(42)
        now = datetime(2026, 1, 1)
        self.db.insert(
            "users",
            [
                {
                    "name": f"{rng.choice(NAMES)} {n}",
                    "email": f"user{n}@example.com",
                    "created_at": now - timedelta(days=rng.randint(0, 365)),
                }
                for n in range(1, 201)
            ],
        )
```

**Related rows** (orders of existing users): read the ids you just inserted.

```python title="database/seeders/orders_seeder.py"
class OrdersSeeder(Seeder):
    def __init__(self, db: Connection) -> None:
        self.db = db

    def run(self) -> None:
        users = [row["id"] for row in self.db.fetch_all("SELECT id FROM users ORDER BY id")]
        for number, user in enumerate(users[:50], start=1):
            self.db.insert(
                "orders",
                [
                    {"user_id": user, "code": f"ORD-{number:05d}-{line}", "total": 10 * line}
                    for line in range(1, 4)
                ],
            )
```

**Data from a file** (CSV, JSON) next to the seeders:

```python title="database/seeders/products_seeder.py"
import csv
from pathlib import Path


class ProductsSeeder(Seeder):
    def __init__(self, db: Connection) -> None:
        self.db = db

    def run(self) -> None:
        with open(Path(__file__).parent / "data" / "products.csv", encoding="utf-8") as file:
            self.db.insert("products", [dict(row) for row in csv.DictReader(file)])
```

**An SQL file, or a folder of files**, for lots of data you already have as SQL: `run_sql_file`
runs them inside the seeders' transaction. A relative path is looked up in the seeders folder
and then in the imports folder, `database/imports`. With a folder it runs all its `.sql` files in
name order: five files, one line.

```python title="database/seeders/cities_seeder.py"
class CitiesSeeder(Seeder):
    def run(self) -> None:
        self.run_sql_file("cities.sql")                             # database/imports/cities.sql
        self.run_sql_file("sql/regions.sql")                        # database/seeders/sql/regions.sql
        self.run_sql_file("postcodes.sql", dialect="postgresql")    # a file without a header
        self.run_sql_file("catalog")                                # database/imports/catalog/*.sql
```

If the file was written for another database (the `-- remige: dialect=...` header added by
`db:export` and `migrate --pretend --output`), the seeder stops before running it.

**The rows of a table you already have**: `make:seeder --from-table` writes the seeder for you.

```text
$ remige make:seeder CategoriesSeeder --from-table categories
$ remige make:seeder CatalogSeeder --from-table categories --from-table products
```

```python title="database/seeders/categories_seeder.py"
class CategoriesSeeder(Seeder):
    def __init__(self, db: Connection, schema: Schema) -> None:
        self.db = db
        self.schema = schema

    def run(self) -> None:
        self.db.insert(
            "categories",
            [
                {"id": 1, "name": "Books", "parent_id": None},
                {"id": 2, "name": "Novels", "parent_id": 1},
            ],
        )
        self.schema.sync_auto_increment("categories")
```

The ids are written by hand: `sync_auto_increment` restarts the counter after the highest one
(needed on PostgreSQL, a no-op on SQLite). More details in [SQL import and export](import-export.md#6-seeders-and-sql).

**A different seeder per environment**: the `DatabaseSeeder` asks for the configuration and
chooses.

```python title="database/seeders/database_seeder.py"
from remige import Config


class DatabaseSeeder(Seeder):
    def __init__(self, config: Config) -> None:
        self.config = config

    def run(self) -> None:
        self.call(RolesSeeder)
        if self.config.get_str("APP_ENV", "local") != "production":
            self.call(FakeUsersSeeder, OrdersSeeder)
```

## 6. Together with migrations

| Command | What it does |
|---|---|
| `remige migrate --seed` | runs pending migrations, then `DatabaseSeeder` |
| `remige migrate:fresh --seed` | drops all tables, reruns the migrations and fills the database |
| `remige migrate:refresh --seed` | rolls back and reruns the migrations, then the seeders |

`migrate:fresh --seed` is the quickest way, in development, to get back to a clean database full
of test data.

## 7. In tests

A seeder can also be run from code, inside a scope:

```python
from remige.modules.database import SeederRunner

def test_users_report(app: Application) -> None:
    with app.scope():
        app.resolve(SeederRunner).seed("UsersSeeder")
        assert app.resolve(UsersReport).total() == 2
```

## 8. In production

With `APP_ENV=production`, `db:seed` asks for confirmation; without a terminal (an automated
deploy) you need `--force`. Careful: test seeders **must not run in production**. If you need
initial data there too (roles, categories), put it in a separate seeder, written so that it can
be rerun without duplicating anything:

```python title="database/seeders/roles_seeder.py"
class RolesSeeder(Seeder):
    def __init__(self, db: Connection) -> None:
        self.db = db

    def run(self) -> None:
        for role in ("admin", "editor", "reader"):
            if not self.db.fetch_value("SELECT count(*) FROM roles WHERE name = ?", (role,)):
                self.db.execute("INSERT INTO roles (name) VALUES (?)", (role,))
```

```text
$ remige db:seed --class RolesSeeder --force
```

## 9. Seeder or data migration?

| | Seeder | [Data migration](migrations.md#3-data-in-migrations-first-run-configuration) |
|---|---|---|
| How many times | every time you run `db:seed` | once per database, guaranteed |
| For | test data, demos, development | data the application needs |
| In production | usually not | yes, with `remige migrate` |
| Can be undone | no | with `migrate:rollback` |

The rule: if the application **doesn't work** without that data (settings, roles, statuses), it
goes in a migration; if it's there for **trying things out**, in a seeder.

## Settings

| Setting | Default | |
|---|---|---|
| `SEEDERS_PATH` | `database/seeders` | the seeders folder |
| `STUBS_PATH` | `stubs` | your own templates for `make:migration`/`make:seeder` ([details](../under-the-hood/database-internals.md#9-stubs-the-templates-of-generated-files)) |
| `APP_ENV` | `local` | with `production`, `db:seed` asks for confirmation |
