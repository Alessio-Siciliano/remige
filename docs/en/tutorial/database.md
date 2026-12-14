---
title: The subscribers table
---

# The subscribers table

**At the end of this chapter** the database has the table of the subscribers, created by a
migration, and a test proves that the application can write to it and read from it.

## What a subscriber is

For the newsletter a subscriber is an email address, a name they may leave out, and the moment
they confirmed. Until the confirmation link is opened, that moment is empty: the subscription is
waiting. One column is enough to tell the two states apart, and it also says *when*.

## The migration

A migration is a Python file that changes the database one step at a time: the same steps run
on your computer, in the tests and in production. Create it with:

```text
$ remige make:migration create_subscribers_table
Creata: database/migrations/2026_12_14_090000_create_subscribers_table.py
```

("Creata" means "Created": Remige's messages are in Italian.) The name of your file starts with
the date and time you run the command: it keeps the migrations in order.

The file is already set up to create the `subscribers` table. Add the three highlighted
columns:

<!-- test: file database/migrations/2026_12_14_090000_create_subscribers_table.py -->
```python title="database/migrations/2026_12_14_090000_create_subscribers_table.py" hl_lines="10-12"
"""Migrazione: create_subscribers_table."""

from remige.modules.database import Connection, Migration


class CreateSubscribersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("subscribers") as table:
            table.id()
            table.string("email").unique()
            table.string("name").nullable()
            table.datetime("confirmed_at").nullable()  # empty until the link is opened
            table.timestamps()

    def down(self, db: Connection) -> None:
        with self.schema.table("subscribers") as table:
            table.drop_if_exists()
```

- `email` is **unique**: the database itself refuses a second subscriber with the same
  address, even when two requests arrive at the same moment.
- `name` and `confirmed_at` are **nullable**: they can stay empty.
- `id`, `created_at` and `updated_at` were already there: `remige make:migration` adds them to
  every new table.

`up` creates the table, `down` removes it: `down` is what runs when a migration is undone.

## Running it

```text
$ remige migrate
Eseguita: 2026_12_14_090000_create_subscribers_table
```

("Eseguita" means "Ran".) The table is now in `database.sqlite3`. To see it with your own eyes
you can use any SQLite viewer, such as [DB Browser for SQLite](https://sqlitebrowser.org/), or
the `sqlite3` command if you have it:

```bash
sqlite3 database.sqlite3 ".schema subscribers"
```

`remige migrate` runs only the migrations that haven't run yet: you can launch it again and
nothing happens. `remige migrate:status` lists them, and `remige migrate:rollback` undoes the
last ones. Everything about migrations is in [Migrations](../database/migrations.md), every kind
of column in [Schema builder](../database/schema.md).

## A test for the table

The tests don't use `database.sqlite3`: every test gets a new, empty database, in a temporary
folder (it is set in `tests/conftest.py`). The test runs the migrations on it, writes a
subscriber and reads it back:

<!-- test: file tests/test_subscribers_table.py -->
```python title="tests/test_subscribers_table.py"
from remige import Application
from remige.modules.database import Connection, Migrator


def test_a_new_subscriber_is_waiting_for_confirmation(app: Application) -> None:
    with app.scope():
        app.resolve(Migrator).migrate()  # the project's tables, from the migrations
        db = app.resolve(Connection)

        db.insert("subscribers", {"email": "ada@example.com", "name": "Ada"})

        subscriber = db.table("subscribers").where("email", "ada@example.com").first()
        assert subscriber is not None
        assert subscriber["name"] == "Ada"
        assert subscriber["confirmed_at"] is None  # not confirmed yet
```

- `app.scope()` opens a scope, as a web request or a command does: the `Connection` belongs to
  it and is closed at the end.
- `db.table("subscribers").where(...).first()` is the [query builder](../database/query-builder.md):
  the query without writing SQL, with the values passed safely to the database.

The same migrations serve PostgreSQL and SQLite: Remige writes the right SQL for each one.

```bash
pytest
```

## What you have

| File | What it does |
|---|---|
| `database/migrations/..._create_subscribers_table.py` | creates the `subscribers` table |
| `tests/test_subscribers_table.py` | proves that a subscriber can be saved and read |

Next: [subscribing](subscribe.md), with a service and the API.
