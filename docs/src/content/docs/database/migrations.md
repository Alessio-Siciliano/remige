---
title: "Migrations"
---

Migrations are changes to the database schema (new tables, columns, indexes) written in files
that are **versioned together with the code**. Every environment (your machine, a colleague's,
production) reaches the same schema with a single command: `remige migrate`.

To fill the database with initial or test data, use [seeders](seeding.md).

## At a glance

```text
$ remige make:migration create_users_table     # create the file
$ remige migrate                               # run the new migrations
$ remige migrate:status                        # what has been run
$ remige migrate:rollback                      # undo the last batch
$ remige migrate --pretend                     # show the SQL without running it
$ remige migrate --pretend --output deploy.sql # ...or write it to database/exports/deploy.sql
$ remige schema:import                         # a migration from the tables you already have
```

## 1. Where they live

In the `database/migrations/` folder of your project:

```text
my_project/
├── database/
│   ├── migrations/       # the schema changes
│   │   ├── 2026_12_10_090000_create_users_table.py
│   │   └── 2026_12_11_090000_add_email_to_users_table.py
│   ├── seeders/          # the initial data (see Seeders)
│   └── schema/           # the `schema:dump` file (optional)
├── .env                  # DATABASE_URL=...
└── bootstrap/app.py      # your Application (optional, see "The remige command")
```

The file name starts with the **date and time**: alphabetical order is execution order. Change
the folder with the `MIGRATIONS_PATH` setting or, for a single command, with `--path`.

A complete project, from the first migration to a command that uses the table, is in
[The first project](../getting-started/first-project.md).

## 2. Creating a migration

```text
$ remige make:migration create_users_table
Created: database/migrations/2026_12_10_153000_create_users_table.py
```

It works out the table from the name and pre-fills the file:

| Name | The file contains |
|---|---|
| `create_users_table` | `schema.create("users")` in `up()`, `drop_if_exists()` in `down()` |
| `add_email_to_users_table`, `remove_x_from_users_table` | `schema.table("users")` in `up()` and `down()` |
| any other name | an empty template |

The file is a class with two methods: `up()` applies the change, `down()` undoes it.

```python title="database/migrations/2026_12_11_090000_create_users_table.py"
from remige.modules.database import Connection, Migration


class CreateUsersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("users") as table:
            table.id()
            table.string("email").unique()
            table.string("name").nullable()
            table.timestamps()

    def down(self, db: Connection) -> None:
        with self.schema.table("users") as table:
            table.drop_if_exists()
```

`self.schema` is the **schema builder** (see [below](#6-the-schema-builder) and the
[full guide](schema.md)): you describe tables and columns in Python and it writes the right SQL
for your database, SQLite or PostgreSQL. `db` is the same `Connection` your services use
(`execute`, `fetch_all`, ...): you can always write SQL by hand, even in the same migration.

### `up()` and `down()`: forward and back

A migration describes **one step** in the history of the database, in both directions:

- **`up()`** moves the database **forward** one step: it creates the table, adds the column,
  changes the type. `remige migrate` runs it, only once per database: afterwards the migration
  is recorded in the `migrations` table and is never run again.
- **`down()`** takes the database **back** to the state it was in before `up()`: it is its exact
  opposite. `remige migrate:rollback` runs it (as do `reset` and `refresh`), to undo a deploy
  gone wrong or to redo a migration while you are writing it.

The rule is: **`up()` followed by `down()` must leave the database as it found it.** That is why
`down()` does the same things as `up()`, reversed and **in reverse order**:

| In `up()` | In `down()` |
|---|---|
| `schema.create("orders")` | `table.drop_if_exists()` on `orders` |
| `table.string("phone")` (adds) | `table.drop_column("phone")` |
| `table.drop_column("fax")` | `table.string("fax").nullable()` (puts it back) |
| `table.rename_column("name", "full_name")` | `table.rename_column("full_name", "name")` |
| `table.string("bio", 500).change()` | `table.string("bio", 200).change()` (the previous definition) |
| `table.unique("email")` | `table.drop_unique(["email"])` |
| `table.foreign("team_id").references("teams")` | `table.drop_foreign(["team_id"])` |
| `table.rename("clients")` | `table.rename("customers")`, in the block for the table under its new name |

An example with several steps: `down()` undoes them starting from the last one.

```python title="database/migrations/2026_12_11_090000_add_team_to_users_table.py"
class AddTeamToUsersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("teams") as table:               # 1. create teams
            table.id()
            table.string("name")
        with self.schema.table("users") as table:                # 2. link users to teams
            table.foreign_id("team_id").nullable().references("teams")

    def down(self, db: Connection) -> None:
        with self.schema.table("users") as table:                # undo 2: the link first
            table.drop_foreign(["team_id"])
            table.drop_column("team_id")
        with self.schema.table("teams") as table:                # undo 1: then the table
            table.drop()
```

Order matters: `teams` cannot be dropped while `users.team_id` references it.

Two things to know:

- **`down()` does not recover data.** If `up()` drops a column, `down()` recreates it empty
  (which is why it is usually nullable): the values it held are lost. Before deleting data in
  production, take a backup.
- **A migration can be made irreversible** when going back makes no sense (for example, a data
  conversion): raise an error in `down()`, and the rollback will stop there with a clear
  message.

  ```python
  from remige import MigrationError

  def down(self, db: Connection) -> None:
      raise MigrationError("This migration cannot be undone: restore from the backup.")
  ```

`db` is the migration's connection: `up()` and `down()` receive it to write SQL by hand or to
change data (`db.execute("UPDATE ...")`), in the same transaction as the schema changes.

### Examples

The most common situations, one migration each. `down()` is always the opposite of `up()`.

**A table with foreign keys, indexes and constraints.**

```python title="database/migrations/2026_12_11_090000_create_orders_table.py"
class CreateOrdersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("orders") as table:
            table.id()
            table.foreign_id("user_id").references("users").cascade_on_delete()
            table.string("code", 20).unique()
            table.enum("status", ["new", "paid", "shipped"]).default("new")
            table.decimal("total", 10, 2).default(0)
            table.text("notes").nullable()
            table.timestamps()
            table.index(["user_id", "status"])
            table.check("total >= 0", "orders_total_positive")

    def down(self, db: Connection) -> None:
        with self.schema.table("orders") as table:
            table.drop_if_exists()
```

**A "many to many" table**, with the primary key on two columns.

```python title="database/migrations/2026_12_11_090000_create_role_user_table.py"
class CreateRoleUserTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("role_user") as table:
            table.foreign_id("role_id").references("roles").cascade_on_delete()
            table.foreign_id("user_id").references("users").cascade_on_delete()
            table.datetime("assigned_at").use_current()
            table.primary(["role_id", "user_id"])

    def down(self, db: Connection) -> None:
        with self.schema.table("role_user") as table:
            table.drop_if_exists()
```

**Adding columns to a table that already has rows.** A new `NOT NULL` column needs a default
(existing rows must have a value), or `nullable()`.

```python title="database/migrations/2026_12_11_090000_add_phone_to_users_table.py"
class AddPhoneToUsersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.table("users") as table:
            table.string("phone", 30).nullable()
            table.boolean("newsletter").default(False)
            table.index("phone")

    def down(self, db: Connection) -> None:
        with self.schema.table("users") as table:
            table.drop_index(["phone"])
            table.drop_column("phone", "newsletter")
```

Without the default, `table.boolean("newsletter")` stops the migration, and nothing of it
stays. The error is the same on SQLite and on PostgreSQL: it names the column, and says the
typical cause:

```text
$ remige migrate
2026-12-15 10:12:40,551 ERROR    remige: Command migrate failed: The migration '2026_03_01_000000_add_phone_to_users_table' (up) failed: Missing required value in users.newsletter. The rows already in the table need a value: give a new column a default(...) or nullable(); before making a column required with change(), fill in the rows where it's empty.
```

A `UNIQUE` constraint or a primary key on repeated values, and a `CHECK` that the existing
rows don't respect, stop the migration in the same way, with their own advice.

**Renaming columns and tables.**

```python title="database/migrations/2026_12_11_090000_rename_customers_to_clients.py"
class RenameCustomersToClients(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.table("customers") as table:
            table.rename_column("name", "full_name")
            table.rename("clients")

    def down(self, db: Connection) -> None:
        with self.schema.table("clients") as table:
            table.rename_column("full_name", "name")
            table.rename("customers")
```

**Changing the type of a column**, with `change()`: the new definition replaces the old one.
`using()` says how to convert the existing values.

```python title="database/migrations/2026_12_11_090000_change_price_on_products_table.py"
class ChangePriceOnProductsTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.table("products") as table:
            table.decimal("price", 10, 2).default(0).change().using("CAST(price AS NUMERIC)")

    def down(self, db: Connection) -> None:
        with self.schema.table("products") as table:
            table.string("price", 20).change()
```

**Adding a value to an `enum`**: rewrite the column with all the values.

```python title="database/migrations/2026_12_11_090000_add_archived_to_posts_status.py"
class AddArchivedToPostsStatus(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.table("posts") as table:
            table.enum("status", ["draft", "published", "archived"]).default("draft").change()

    def down(self, db: Connection) -> None:
        db.update("posts", {"status": "draft"}, {"status": "archived"})  # the value is about to go away
        with self.schema.table("posts") as table:
            table.enum("status", ["draft", "published"]).default("draft").change()
```

**Partial and expression indexes**, for the most frequent lookups.

```python title="database/migrations/2026_12_11_090000_add_indexes_to_users_table.py"
from remige.modules.database import Connection, Expression, Migration


class AddIndexesToUsersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.table("users") as table:
            table.unique("email", where="deleted_at IS NULL")          # unique among active users
            table.index(Expression("lower(name)"), "users_name_lower")  # WHERE lower(name) = ?

    def down(self, db: Connection) -> None:
        with self.schema.table("users") as table:
            table.drop_unique("users_email_unique")
            table.drop_index("users_name_lower")
```

**Moving data while the schema changes** (one column becomes two): schema and data in the same
transaction, so either everything succeeds or nothing changes.

```python title="database/migrations/2026_12_11_090000_split_name_on_users_table.py"
class SplitNameOnUsersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.table("users") as table:
            table.string("last_name").nullable()
        for user in db.fetch_all("SELECT id, name FROM users"):
            name, _, last_name = user["name"].partition(" ")
            db.update("users", {"name": name, "last_name": last_name or None}, {"id": user["id"]})

    def down(self, db: Connection) -> None:
        db.execute("UPDATE users SET name = name || ' ' || last_name WHERE last_name IS NOT NULL")
        with self.schema.table("users") as table:
            table.drop_column("last_name")
```

**Hand-written SQL**, for what the schema builder does not do (views, triggers, extensions).
Here the SQL is for a specific database: if the application runs on several databases, choose
with `self.schema.scheme`.

```python title="database/migrations/2026_12_11_090000_create_open_orders.py"
class CreateOpenOrders(Migration):
    def up(self, db: Connection) -> None:
        db.execute(
            "CREATE VIEW open_orders AS "
            "SELECT id, user_id, total FROM orders WHERE status <> 'shipped'"
        )
        if self.schema.scheme.startswith("postgres"):
            db.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    def down(self, db: Connection) -> None:
        db.execute("DROP VIEW open_orders")
```

## 3. Data in migrations: first-run configuration

A frequent question: *a freshly installed application must already have some data in the
database (settings, roles, statuses, an administrator), loaded **only once**. Where do I put it?*

In a **data migration**: an ordinary migration that, instead of (or as well as) creating tables,
inserts rows. It is the right choice because:

- `remige migrate` runs it **only once per database**: afterwards it is recorded in the
  `migrations` table and never runs again, not even on the next deploy;
- you run it yourself, whenever you want (`remige migrate`, by hand or in the deploy script):
  nothing starts on its own when the application boots;
- it runs in the same transaction as the tables it fills: there is never a database with the
  table but without the data;
- every environment (you, your colleagues, CI, production) has the same data, in the same order
  as the schema changes;
- it has its own `down()`: `migrate:rollback` removes the data together with the table.

To write rows there are `db.insert`, `db.update` and `db.delete`, which write the SQL with the
right placeholders for the database (`?` on SQLite, `%s` on PostgreSQL), so the same migration
works everywhere:

```python
db.insert("table", {"column": "value"})                        # one row
db.insert("table", [{"a": 1}, {"a": 2, "b": "x"}])             # several rows
db.update("table", {"column": "new"}, {"id": 3})               # SET ... WHERE id = 3
db.delete("table", {"key": ["a", "b"]})                        # WHERE key IN ('a', 'b')
db.delete("table", {"expires_at": None})                       # WHERE expires_at IS NULL
```

They return the number of rows affected. `update` and `delete` always require a condition: an
empty `where` is an error, so you cannot empty a table by mistake.

### Example: the application settings

The table and its initial values in the same migration:

```python title="database/migrations/2026_12_11_090000_create_settings_table.py"
"""database/migrations/2026_12_10_090000_create_settings_table.py"""

from remige.modules.database import Connection, Migration


class CreateSettingsTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("settings") as table:
            table.string("name", 100).primary()
            table.text("value").nullable()
            table.string("description").nullable()
        db.insert(
            "settings",
            [
                {"name": "site.name", "value": "My shop"},
                {"name": "site.language", "value": "en"},
                {"name": "orders.vat", "value": "22", "description": "percentage"},
                {"name": "email.sender", "value": "noreply@example.com"},
            ],
        )

    def down(self, db: Connection) -> None:
        with self.schema.table("settings") as table:
            table.drop_if_exists()
```

```text
$ remige migrate
Migrated: 2026_12_10_090000_create_settings_table
$ remige migrate
Nothing to migrate.                      # the second time it loads nothing
```

### Example: changing the configuration later

Months later the VAT rate changes, and a new setting is needed. You do not edit the earlier
migration (it has already run everywhere): you write **another one**.

```python title="database/migrations/2026_12_11_090000_update_vat_setting.py"
class UpdateVatSetting(Migration):
    def up(self, db: Connection) -> None:
        db.update("settings", {"value": "24"}, {"name": "orders.vat"})
        db.insert("settings", {"name": "orders.free_shipping", "value": "50"})

    def down(self, db: Connection) -> None:
        db.delete("settings", {"name": "orders.free_shipping"})
        db.update("settings", {"value": "22"}, {"name": "orders.vat"})
```

### Example: data with fixed ids

Roles or statuses that the code refers to by id: write them with their id, then realign the
counter with `self.schema.sync_auto_increment(...)`. On PostgreSQL the counter does not know
about ids written by hand, and the next `INSERT` without an id would start again from 1; on
SQLite it is not needed and does nothing.

```python title="database/migrations/2026_12_11_090000_create_roles_table.py"
class CreateRolesTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("roles") as table:
            table.id()
            table.string("name", 50).unique()
            table.json("permissions")
        db.insert(
            "roles",
            [
                {"id": 1, "name": "admin", "permissions": '["*"]'},
                {"id": 2, "name": "editor", "permissions": '["articles.*"]'},
                {"id": 3, "name": "reader", "permissions": '["articles.read"]'},
            ],
        )
        self.schema.sync_auto_increment("roles")

    def down(self, db: Connection) -> None:
        with self.schema.table("roles") as table:
            table.drop_if_exists()
```

### Example: data taken from the configuration

Values that differ for each installation (the administrator's email) are read from the settings
when the migration runs. `resolve` gives you the application's services, as anywhere else:

```python title="database/migrations/2026_12_11_090000_create_admin.py"
from remige import Config, resolve


class CreateAdmin(Migration):
    def up(self, db: Connection) -> None:
        config = resolve(Config)
        db.insert(
            "users",
            {
                "email": config.get_str("ADMIN_EMAIL", "admin@example.com"),
                "name": "Administrator",
                "role_id": 1,
            },
        )

    def down(self, db: Connection) -> None:
        db.delete("users", {"role_id": 1, "name": "Administrator"})
```

### Example: lots of data from an SQL file

For data you already have in SQL (a list of municipalities, a price list), the file sits next to
the migrations and the migration runs it, statement by statement:

```python title="database/migrations/2026_12_11_090000_load_municipalities.py"
from pathlib import Path

from remige.modules.database.data import split_statements


class LoadMunicipalities(Migration):
    def up(self, db: Connection) -> None:
        sql = (Path(__file__).parent / "data" / "municipalities.sql").read_text(encoding="utf-8")
        for statement in split_statements(sql):
            db.execute(statement)

    def down(self, db: Connection) -> None:
        db.execute("DELETE FROM municipalities")
```

You prepare the file from a database that already has that data:
`remige db:export ./database/migrations/data/municipalities.sql --data-only --table municipalities`
(see [SQL import and export](import-export.md)).

### Data migration or seeder?

| | Data migration | [Seeder](seeding.md) |
|---|---|---|
| How many times | once per database, guaranteed | every time you run `db:seed` |
| Who runs it | `remige migrate`, in every environment | you, whenever you want |
| For | data the application **needs** (configuration, roles, statuses) | **test** or development data, demos |
| In production | yes | usually not |
| Can be undone | with `migrate:rollback` | no (redo it with `migrate:fresh --seed`) |

## 4. Running and undoing them

| Command | What it does |
|---|---|
| `remige migrate` | runs the pending migrations, all in a new **batch** |
| `remige migrate --step` | as above, but each migration in its own batch |
| `remige migrate --pretend` | shows the SQL it would run, without running it |
| `remige migrate --pretend --output FILE` | writes that SQL to a file, ready to run |
| `remige migrate --pretend [--output FILE] --dialect postgresql` | the SQL of **all** migrations for another database, on screen or in a file |
| `remige migrate --seed` | runs the [seeders](seeding.md) after the migrations |
| `remige migrate:status` | lists the migrations: run (with their batch) or pending |
| `remige migrate:rollback` | undoes the last batch, starting from the most recent migration |
| `remige migrate:rollback --step 3` | undoes the last 3 migrations, from any batch |
| `remige migrate:rollback --pretend [--output FILE]` | shows (or writes to a file) the SQL of the `down()` methods |
| `remige migrate:reset` | undoes all migrations |
| `remige migrate:refresh [--step N] [--seed]` | undoes (all or the last N) and runs them again |
| `remige migrate:fresh [--seed]` | **drops all tables** and runs everything again, without using `down()` |
| `remige schema:dump [--prune]` | saves the schema to an SQL file (see [below](#7-the-schema-in-a-file-schemadump)) |
| `remige schema:import [--table T] [--file F]` | writes a migration from the tables that already exist (see [below](#8-from-an-existing-database-schemaimport)) |
| `remige make:migration name` | creates the file for a new migration |

Common options:

- `--path folder`: use another folder instead of `MIGRATIONS_PATH`;
- `--force`: do not ask for confirmation in production (see below).

Every option, with all the allowed and rejected combinations: [Commands](../modules/console.md#built-in-commands).

### What a batch is

All the migrations run by a single `migrate` form a **batch**. `migrate:rollback` undoes the
whole last batch: if the last deploy brought three migrations, one rollback undoes all three.
Migrations that have run are recorded in the `migrations` table (`MIGRATIONS_TABLE` setting),
with their name and batch.

```text
$ remige migrate:status
batch 1      2026_12_10_090000_create_users_table
batch 2      2026_12_11_090000_add_email_to_users_table
pending      2026_12_12_090000_create_orders_table
```

### If a migration fails

Each migration runs in a **transaction**: if `up()` fails, its changes are rolled back, the
migration stays pending and the following ones do not start. Migrations already run before it
stay. On SQLite and PostgreSQL this also holds for `CREATE`/`ALTER TABLE`; on MySQL it does not,
because schema changes are not transactional there.

### Try it first: `--pretend`

`--pretend` shows the SQL that `migrate` (or `migrate:rollback`) would run, without touching the
database. Useful before a deploy, or to have a colleague review the queries:

```text
$ remige migrate --pretend
2026_12_11_090000_add_email_to_users_table
  ALTER TABLE "users" ADD COLUMN "email" VARCHAR(255)
```

- **SQLite**: the migrations really run, but on an **in-memory copy of the schema**, without the
  data. The SQL shown is exactly what would be run, even when the schema builder rebuilds a
  table, and pending migrations see each other (the second one finds the table created by the
  first). The real database is not touched.
- **Other databases**: the migrations receive a fake connection that records the queries. The
  schema builder reads the current structure from the real database (without changing it).

In both cases data reads (`fetch_all`, `fetch_one`, ...) return empty results, so a migration
that decides what to do based on the data may show different queries from the real ones.

### The SQL in a file: `--output`

With `--output` the SQL goes into a file **ready to run** (with `psql`, `sqlite3` or
`remige db:import`): parameters filled in, one transaction, and the rows that record the
migrations in the `migrations` table. With `--dialect` it is the SQL for another database, with
all the migrations: the PostgreSQL install script, written while you develop on SQLite.

```text
$ remige migrate --pretend --output deploy.sql
$ remige migrate --pretend --output install.sql --dialect postgresql
$ remige migrate:rollback --pretend --output rollback.sql
```

Examples and details in [SQL import and export](import-export.md#4-migrate---pretend---output-migrations-as-sql).

### In production

With `APP_ENV=production`, the commands that change the database (`migrate`, `rollback`,
`reset`, `refresh`, `fresh`, and `db:seed`) ask for confirmation. Without a terminal (an
automated deploy) they refuse: you need `--force`. `--pretend`, `migrate:status` and
`schema:dump` do not change the database and ask nothing.

```text
$ remige migrate --force
```

## 5. The `remige` command

`remige` is the framework's command-line tool. It is installed with the package and looks for
your application, in this order:

1. the one given with `remige --app module:variable ...`;
2. the one in the `REMIGE_APP` environment variable (same format);
3. an `app` variable in `bootstrap/app.py`, `app.py` or `main.py`, in the current folder;
4. otherwise, an application with the built-in modules and the settings from `.env`.

Case 4 is enough for migrations: in a project with just `.env` and `database/migrations/`,
`remige migrate` already works. With your own application, `remige` also shows your commands.

```text
$ remige --help
$ remige --app bootstrap.app:app migrate
$ python -m remige migrate          # equivalent, if `remige` is not on the PATH
```

You can do the same things from code by asking for a `Migrator` (useful in tests or in a deploy
script):

```python
from remige.modules.database import Migrator

with app.scope():
    migrator = app.resolve(Migrator)
    migrator.migrate()
    migrator.rollback(steps=1)
```

### The functions

| Function | Async | What it does |
|---|---|---|
| `Migration.up(db)` | — | you write it: applies the change, on the `db` connection ([details](#up-and-down-forward-and-back)) |
| `Migration.down(db)` | — | you write it: undoes what `up()` did; without it the rollback stops with an error |
| `Migration.schema` | — | the [schema builder](schema.md#the-functions) on the same connection as `db`; only while the `Migrator` runs the migration, otherwise `MigrationError` |
| `Migrator(db, config, database)` | — | runs, rolls back and lists the migrations; you ask the container for it, as above |
| `Migrator.migrate(step=False)` | — | runs the pending migrations in a new batch and returns their names, like `remige migrate`; `step=True`: one batch per migration. On an empty database it loads the `schema:dump` file first |
| `Migrator.rollback(steps=None)` | — | undoes the last batch, or the last `steps` migrations, newest first, and returns their names |
| `Migrator.reset()` | — | undoes all the migrations that ran |
| `Migrator.refresh(steps=None)` | — | undoes them (all, or the last `steps`) and runs them again; returns `(rolled back, ran)` |
| `Migrator.fresh()` | — | drops **all the tables** and runs the migrations again, without `down()`; returns `(dropped tables, migrations that ran)` |
| `Migrator.status()` | — | all the migrations, as `MigrationStatus` (`name`, `batch`, `ran`), like `migrate:status` |
| `Migrator.pending()` | — | the names of the migrations that haven't run yet, in order |
| `Migrator.ran()` | — | the migrations that ran: `{name: batch}`; writes nothing to the database |
| `Migrator.files()` | — | the migration files in the folder, in the order they run: `{name: path}` |
| `Migrator.dump(prune=False)` | — | saves the schema to `Migrator.schema_file`, like `schema:dump`; `prune=True` deletes the migrations that ran. Returns `(file, deleted migrations)` |
| `Migrator.make(name, now=None)` | — | creates the file of a new migration, like `make:migration`, and returns its path |

The functions of `--pretend`, `--output` and `schema:import` (`pretend_migrate`, `migrate_script`,
`generate`, ...) are in [SQL import and export](import-export.md).

## 6. The schema builder

Every migration has `self.schema`: with it you describe tables, columns, indexes and constraints
in Python, and the schema builder writes the SQL for the configured database. The **same
migration** works on SQLite (in development, in tests) and on PostgreSQL (in production).

```python title="database/migrations/2026_12_11_090000_create_orders_table.py"
class CreateOrdersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("orders") as table:
            table.id()
            table.foreign_id("user_id").references("users").cascade_on_delete()
            table.string("code", 20).unique()
            table.decimal("total", 10, 2).default(0)
            table.timestamps()

    def down(self, db: Connection) -> None:
        with self.schema.table("orders") as table:
            table.drop_if_exists()
```

Each change lives in a `with` block: `schema.create(...)` creates a table, `schema.table(...)`
modifies it (`change()`, `drop_column`, indexes, keys, `rename()`, `drop()`). The SQL runs when
the block closes, in the migration's transaction.

The full guide (all the types and options, partial and full-text indexes, `CHECK` constraints,
`change()`, how it works on SQLite and PostgreSQL, what to write by hand) is in
**[Schema builder](schema.md)**.

## 7. The schema in a file: `schema:dump`

After months of development there can be hundreds of migrations, and a new database (a
colleague, CI, the tests) has to run them all. `schema:dump` saves the **current schema** to an
SQL file, together with the list of migrations already run:

```text
$ remige schema:dump
Schema saved: database/schema/sqlite-schema.sql
$ remige schema:dump --prune          # and delete the migrations now contained in the file
```

On an **empty** database (no `migrations` table), `remige migrate` first loads that file and
then runs only the later migrations. On a database that already has the migrations, the file is
ignored. Commit the file together with the code.

- **SQLite**: the schema is read from the database itself, nothing else is needed.
- **PostgreSQL**: you need `pg_dump` and `psql`, the official client (e.g.
  `apt install postgresql-client`), with a version **at least equal to the server's**. The
  password does not appear on the command line: it is passed in the `PGPASSWORD` variable.
- The file is called `<database>-schema.sql` (`sqlite-schema.sql`, `postgresql-schema.sql`)
  in the `SCHEMA_PATH` folder (default `database/schema`).
- `--prune` deletes only the migrations that have already run: pending ones stay.

## 8. From an existing database: `schema:import`

On a project that had no migrations, `schema:import` reads the tables and writes the migration
that creates them, with the schema builder. The tables already exist, so it records the
migration as run: from there on you continue with ordinary migrations.

```text
$ remige schema:import --name create_initial_tables
Created: database/migrations/2026_12_10_164333_create_initial_tables.py (tables: teams, users, posts)
Recorded as already run: the tables are already there.
$ remige schema:import --table users --name create_users_table      # only some tables
$ remige schema:import --file legacy.sql                            # from an SQL file
```

An example of the generated file, and what it recognizes, in [SQL import and export](import-export.md#5-schemaimport-from-sql-to-migrations).

## 9. Golden rules

- **Do not edit a migration that has already run** elsewhere: write a new one that fixes it.
  `migrate` would not run it again, and your colleagues' databases would stay different from
  yours.
- Always write `down()`: it is what makes `rollback` and `refresh` possible.
- One migration, one change: it is easier to undo.
- Data the application needs goes in a data migration; test data goes in seeders.
- `migrate:fresh` deletes **all data**: it is meant for development.

## Settings

| Setting | Default | |
|---|---|---|
| `DATABASE_URL` | `sqlite:///database.sqlite3` | the database they work on |
| `MIGRATIONS_PATH` | `database/migrations` | the folder of the files |
| `MIGRATIONS_TABLE` | `migrations` | the table that records the migrations that have run |
| `SCHEMA_PATH` | `database/schema` | the folder of the `schema:dump` file |
| `SEEDERS_PATH` | `database/seeders` | the [seeders](seeding.md) folder, for `--seed` |
| `EXPORTS_PATH` | `database/exports` | where `--output` writes ([details](import-export.md#the-folders-databaseimports-and-databaseexports)) |
| `IMPORTS_PATH` | `database/imports` | where `schema:import --file` reads from |
| `STUBS_PATH` | `stubs` | your own templates for `make:migration`/`make:seeder` ([details](../under-the-hood/database-internals.md#9-stubs-the-templates-of-generated-files)) |
| `APP_ENV` | `local` | with `production`, the commands ask for confirmation |
