---
title: "Schema builder"
---

The schema builder describes tables, columns, indexes and constraints in Python and writes the
SQL for the configured database. The **same migration** works on SQLite (in development and in
tests) and on PostgreSQL (in production).

```python title="database/migrations/2026_12_11_090000_create_orders_table.py"
from remige.modules.database import Connection, Migration


class CreateOrdersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("orders") as table:
            table.id()
            table.foreign_id("user_id").references("users").cascade_on_delete()
            table.string("code", 20).unique()
            table.enum("status", ["draft", "paid", "shipped"]).default("draft")
            table.decimal("total", 10, 2).default(0)
            table.json("details").nullable()
            table.timestamps()
            table.check("total >= 0")

    def down(self, db: Connection) -> None:
        with self.schema.table("orders") as table:
            table.drop_if_exists()
```

## In short

- `with self.schema.create("t") as table:` creates a table; `with self.schema.table("t") as table:`
  modifies, renames or drops it. **Every change goes inside a `with`.**
- The SQL runs **when the block closes**: if there is a Python error inside the block, nothing
  is executed. Changes happen in the order you write them.
- In migrations the schema builder is `self.schema`, and everything happens inside the
  migration's transaction: if something fails, the database goes back to how it was.
- To see the SQL without running it: `remige migrate --pretend`.
- Minimum versions: **SQLite 3.35** and **PostgreSQL 17**.

## The functions

| Function | Async | What it does |
|---|---|---|
| `Schema(db, scheme, reader=None)` | — | the schema builder on a connection; `scheme` is the URL scheme (`"sqlite"`, `"postgresql"`), `reader` the connection the structure is read from (default `db`). In migrations it's `self.schema`, elsewhere you ask for it in the constructor ([11](#11-outside-migrations-seeders-and-code)) |
| `Schema.register_dialect(scheme, dialect)` | — | registers the `Dialect` of another database ([16](#16-another-database)) |
| `schema.create(table)` | — | the `with` block that creates a table; the SQL runs when the block closes |
| `schema.table(table)` | — | the `with` block that changes, renames or drops an existing table |
| `schema.has_table(table)` | — | `True` if the table exists |
| `schema.has_column(table, column)` | — | `True` if the column exists |
| `schema.columns(table)` | — | the column names, in order; an empty list if the table doesn't exist |
| `schema.tables()` | — | the table names, in alphabetical order (on PostgreSQL, those of the current schema) |
| `schema.inspect(table)` | — | the full structure: a `TableInfo` with columns (type, `NULL`, default, ...), primary key, indexes, foreign keys, `CHECK`s |
| `TableInfo.column(name)` | — | a column of the `TableInfo`: `name`, `sql_type`, `nullable`, `default`, ... |
| `schema.sync_auto_increment(*tables, column="id")` | — | after rows inserted with their own id, restarts the counter after the highest one (PostgreSQL; on SQLite it does nothing). It doesn't read the database, so it works with `--pretend` too |
| `schema.drop_all_tables()` | — | drops all tables (on SQLite the views too, on PostgreSQL with `CASCADE`) and returns their names; `migrate:fresh` uses it |
| `table.if_not_exists()`, `table.temporary()`, `table.strict()`, `table.without_rowid()`, `table.unlogged()` | — | table options, only in `schema.create` ([1](#1-creating-a-table)) |
| `table.comment(text)` | — | a comment on the table (PostgreSQL; SQLite ignores it) |
| `table.id(name="id")`, `table.increments(name)`, `table.big_increments(name)` | — | an auto-incrementing primary key: `BIGINT` for `id` and `big_increments`, `INTEGER` for `increments` |
| `table.integer(name)`, `table.big_integer(name)`, `table.small_integer(name)`, `table.tiny_integer(name)` | — | an integer column, of the four sizes ([2](#2-column-types)) |
| `table.foreign_id(name)` | — | a `BIGINT` column for a foreign key to an `id`: add `.references("table")` |
| `table.boolean(name)` | — | true/false |
| `table.string(name, length=255)`, `table.char(name, length=255)` | — | text of at most (`VARCHAR`) or exactly (`CHAR`) `length` characters |
| `table.text(name)`, `table.medium_text(name)`, `table.long_text(name)` | — | text of any length |
| `table.enum(name, values)` | — | one of `values`: a string with a `CHECK` constraint named `<table>_<column>_check` |
| `table.decimal(name, precision=8, scale=2)` | — | an exact decimal number: `precision` digits in all, `scale` after the point |
| `table.float(name)` | — | a double-precision floating-point number |
| `table.date(name)`, `table.time(name, precision=None)`, `table.datetime(name, precision=None)`, `table.datetime_tz(name, precision=None)`, `table.year(name)` | — | dates and times; `datetime_tz` has the time zone; `precision` is the fractional-second digits, 0 to 6 |
| `table.json(name)`, `table.uuid(name)`, `table.binary(name)`, `table.ip_address(name)`, `table.mac_address(name)` | — | a JSON document, a UUID, binary data, an IP address, a MAC address |
| `table.custom(name, sql_type)` | — | a column of any database type, written as is |
| `table.timestamps()`, `table.timestamps_tz()` | — | `created_at` and `updated_at`, `nullable`; `timestamps_tz` with time zone |
| `table.soft_deletes(name="deleted_at")` | — | the "soft" deletion date: a `nullable` `datetime` |
| `Column.nullable(value=True)` | — | the column accepts `NULL` (columns are `NOT NULL` by default) |
| `Column.default(value)` | — | the default: a Python value (`0`, `"draft"`, `True`, `None`, a date, a dict for JSON, `bytes`, an `Enum`) or a database expression with `Expression("...")` |
| `Column.use_current()` | — | defaults to the current instant (`CURRENT_TIMESTAMP`) |
| `Column.unique(name=None)` | — | a `UNIQUE` index on the column (name: `<table>_<column>_unique`) |
| `Column.index(name=None)` | — | an index on the column (name: `<table>_<column>_index`) |
| `Column.primary()` | — | the column is the primary key |
| `Column.collation(name)` | — | the collation, e.g. `"NOCASE"` (SQLite) or `"C"` (PostgreSQL) |
| `Column.comment(text)` | — | a comment on the column (PostgreSQL; SQLite ignores it) |
| `Column.stored_as(expression)` | — | a generated column, saved on disk, e.g. `stored_as("price * quantity")` |
| `Column.virtual_as(expression)` | — | a generated column computed on every read (SQLite; PostgreSQL from 18) |
| `Column.starting_value(value)` | — | for `id()`/`increments()`: the counter's first value; on other columns `MigrationError` |
| `Column.change()` | — | changes an existing column instead of adding it, only in `schema.table` ([8](#8-changing-a-column-change)) |
| `Column.using(expression)` | — | with `change()`: how to convert the existing values |
| `Column.references(table, column="id", name=None)` | — | a foreign key to `table.column`, named `name`; returns the `ForeignKey`, so it goes **last** ([5](#5-primary-and-foreign-keys)) |
| `table.index(columns, name=None, where=None, algorithm=None)` | — | an index on columns or `Expression`s; `where` for a partial index, `algorithm` the method (PostgreSQL) ([4](#4-indexes)) |
| `table.unique(columns, name=None, where=None, algorithm=None)` | — | like `index`, a `UNIQUE` index |
| `table.fulltext(columns, name=None, language="simple")` | — | a full-text search index (PostgreSQL; on SQLite it raises an error) |
| `table.spatial_index(columns, name=None)` | — | a spatial index (PostgreSQL `USING gist`) |
| `table.drop_index(index)`, `table.drop_unique(index)` | — | drops an index: by name, or by columns (a list) if it has the automatic name |
| `table.rename_index(old, new)` | — | renames an index |
| `table.primary(columns, name=None)` | — | the primary key, also on several columns (default name `<table>_pkey`) |
| `table.drop_primary(name=None)` | — | drops the primary key |
| `table.foreign(columns, name=None)` | — | a foreign key, also on several columns (default name `<table>_<columns>_foreign`); returns the `ForeignKey` |
| `table.drop_foreign(key)` | — | drops a foreign key: by name (a string) or by columns (a list) |
| `ForeignKey.references(table, columns="id")` | — | the referenced table and columns |
| `ForeignKey.on_delete(action)`, `ForeignKey.on_update(action)` | — | what happens when the referenced row is deleted or its key changes: `"cascade"`, `"set null"`, `"set default"`, `"restrict"`, `"no action"` |
| `ForeignKey.cascade_on_delete()`, `ForeignKey.null_on_delete()`, `ForeignKey.restrict_on_delete()` | — | shortcuts for `on_delete("cascade")`, `"set null"` and `"restrict"` |
| `table.check(expression, name=None)` | — | a `CHECK` constraint (default name `<table>_check_<n>`) ([6](#6-check-constraints)) |
| `table.drop_check(name)` | — | drops a `CHECK` constraint by name |
| `table.rename_column(old, new)` | — | renames a column |
| `table.drop_column(*names)` | — | drops columns, along with the indexes and constraints that use them |
| `table.drop_timestamps()` | — | drops `created_at` and `updated_at` |
| `table.rename(new)` | — | renames the table; the changes after it apply to the new name ([9](#9-renaming-and-dropping-tables)) |
| `table.drop()`, `table.drop_if_exists()` | — | drops the table (`drop_if_exists`: only if it exists); the last thing in the block |
| `Expression(sql)` | — | SQL written as is, for defaults and index columns. **Never** build it from user-supplied data |
| `foreign_keys_suspended(db)` | — | from `remige.modules.database.schema.dialects.sqlite`: on SQLite, suspends foreign keys in a `with`; call the function it gives you before the commit, to fail on broken references ([11](#11-outside-migrations-seeders-and-code)) |

`table` is what you get in the `with`; `Column` is what a type method returns, `ForeignKey` what
`references` and `foreign` return.

## 1. Creating a table

```python
with self.schema.create("sessions") as table:
    table.string("id", 64).primary()
    table.foreign_id("user_id").nullable().references("users").null_on_delete()
    table.text("data")
    table.datetime_tz("expires_at").index()
```

**Table options** are written in the block, anywhere:

| Method | What it does | SQLite | PostgreSQL |
|---|---|---|---|
| `if_not_exists()` | creates the table only if it doesn't exist; if it does, does nothing (not even indexes and comments) | yes | yes |
| `temporary()` | temporary table, gone when the connection closes | yes | yes |
| `strict()` | `STRICT` table: rejects values of the wrong type | yes | ignored |
| `without_rowid()` | `WITHOUT ROWID` table (needs a primary key) | yes | ignored |
| `unlogged()` | `UNLOGGED` table: faster, but emptied after a crash | ignored | yes |
| `comment(text)` | comment on the table | ignored | yes |

Options a database doesn't have are ignored: that way the same migration runs on both.

On a `STRICT` table SQLite only accepts the types `INTEGER`, `REAL`, `TEXT`, `BLOB` and `ANY`:
the schema builder uses the equivalent type (`string` becomes `TEXT`, `boolean` `INTEGER`,
`decimal` and dates `ANY`), even when you later add or change columns.

## 2. Column types

| Method | SQLite | PostgreSQL |
|---|---|---|
| `id(name="id")` | `INTEGER PRIMARY KEY AUTOINCREMENT` | `BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY` |
| `increments(name)` | `INTEGER PRIMARY KEY AUTOINCREMENT` | `INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY` |
| `big_increments(name)` | like `id` | like `id` |
| `integer(name)` | `INTEGER` | `INTEGER` |
| `big_integer(name)` | `BIGINT` | `BIGINT` |
| `small_integer(name)` | `SMALLINT` | `SMALLINT` |
| `tiny_integer(name)` | `TINYINT` | `SMALLINT` |
| `foreign_id(name)` | `BIGINT` | `BIGINT` |
| `boolean(name)` | `BOOLEAN` (0/1) | `BOOLEAN` |
| `string(name, length=255)` | `VARCHAR(length)` | `VARCHAR(length)` |
| `char(name, length=255)` | `CHAR(length)` | `CHAR(length)` |
| `text(name)`, `medium_text(name)`, `long_text(name)` | `TEXT` | `TEXT` |
| `enum(name, values)` | `VARCHAR(255)` + `CHECK (... IN (...))` | `VARCHAR(255)` + `CHECK (... IN (...))` |
| `decimal(name, precision=8, scale=2)` | `NUMERIC(precision, scale)` | `NUMERIC(precision, scale)` |
| `float(name)` | `REAL` | `DOUBLE PRECISION` |
| `date(name)` | `DATE` | `DATE` |
| `time(name, precision=None)` | `TIME` | `TIME(precision)` |
| `datetime(name, precision=None)` | `DATETIME` | `TIMESTAMP(precision)` |
| `datetime_tz(name, precision=None)` | `DATETIME` | `TIMESTAMPTZ(precision)` |
| `year(name)` | `INTEGER` | `INTEGER` |
| `json(name)` | `TEXT` | `JSONB` |
| `uuid(name)` | `CHAR(36)` | `UUID` |
| `binary(name)` | `BLOB` | `BYTEA` |
| `ip_address(name)` | `VARCHAR(45)` | `INET` |
| `mac_address(name)` | `VARCHAR(17)` | `MACADDR` |
| `custom(name, sql_type)` | `sql_type`, as is | `sql_type`, as is |
| `timestamps()` | `created_at` and `updated_at`, `datetime`, `nullable` | |
| `timestamps_tz()` | as above, with `datetime_tz` | |
| `soft_deletes(name="deleted_at")` | `datetime`, `nullable` | |

`precision` is the number of fractional-second digits, from 0 to 6; without it, the database
default. SQLite stores dates and times as text and ignores it.

An **enum** is a string with a `CHECK` constraint named `<table>_<column>_check`: it works the
same everywhere and can be changed with `change()` without touching database types.

For **any other** database type there is `custom`: the type goes into the SQL as is.

```python
table.custom("tags", "TEXT[]")                          # PostgreSQL: an array
table.custom("search", "TSVECTOR").nullable()
table.custom("location", "GEOGRAPHY(POINT, 4326)")      # with the PostGIS extension
```

## 3. Column options

They are chained: `table.string("email").nullable().unique()`. Columns are `NOT NULL` unless you
say `nullable()`. All the options are in [the table above](#the-functions).

`Expression`, `stored_as`, `virtual_as`, `custom`, `check` and index conditions go into the SQL
as they are: **never build them from user-supplied data**.

## 4. Indexes

```python
with self.schema.table("users") as table:
    table.index("last_name")                                    # an index
    table.unique(["team_id", "email"])                          # UNIQUE on several columns
    table.unique("email", where="deleted_at IS NULL")           # partial: active rows only
    table.index(Expression("lower(email)"), "users_email_lower")   # on an expression
    table.index(["team_id", Expression("created DESC")], "users_recent")
    table.index("data", algorithm="gin")                        # PostgreSQL: the method
    table.fulltext(["name", "bio"], language="english")         # full-text search
    table.spatial_index("location")                             # PostgreSQL: GiST
```

| Method | What it does | SQLite | PostgreSQL |
|---|---|---|---|
| `index(columns, name=None, where=None, algorithm=None)` | an index | yes, without `algorithm` | yes |
| `unique(columns, name=None, where=None, algorithm=None)` | a `UNIQUE` index | yes, without `algorithm` | yes |
| `fulltext(columns, name=None, language="simple")` | full-text search index | no (see below) | `GIN` on `to_tsvector` |
| `spatial_index(columns, name=None)` | spatial index | no | `USING gist` |
| `drop_index(name or columns)`, `drop_unique(name or columns)` | drops an index | yes | yes |
| `rename_index(old, new)` | renames an index | yes | yes |

- **Columns**: a name, a list of names, or expressions with `Expression(...)`. An index on
  expressions needs a name. On PostgreSQL an expression that is not a function call must be
  wrapped in parentheses: `Expression("(price * quantity)")`.
- **`where`**: a partial index, containing only the rows that satisfy the condition.
- **`algorithm`** (PostgreSQL): `btree`, `hash`, `gist`, `spgist`, `gin`, `brin`. SQLite has a
  single index type and rejects the option.
- **`fulltext`** on PostgreSQL creates a `GIN` index on
  `to_tsvector(language, coalesce(a, '') || ' ' || coalesce(b, ''))`. Searches use it if they
  are written with the same expression:

  ```sql
  WHERE to_tsvector('english', coalesce(name, '') || ' ' || coalesce(bio, ''))
        @@ to_tsquery('english', 'python')
  ```

  On SQLite full-text search is an FTS5 virtual table, created with `db.execute`: there,
  `fulltext()` raises an error explaining this.

Automatic **names** are `<table>_<columns>_<type>`: `users_email_unique`,
`users_last_name_index`, `users_name_bio_fulltext`. With automatic names you can drop an index
by giving its columns: `table.drop_unique(["email"])`. Names longer than 63 characters (the
PostgreSQL limit) end with a hash, so they stay unique.

## 5. Primary and foreign keys

```python
with self.schema.create("order_items") as table:
    table.integer("order_id")
    table.integer("line_number")
    table.primary(["order_id", "line_number"])          # primary key on several columns
    table.foreign("order_id").references("orders").cascade_on_delete()
```

On a column, the foreign key is added with `references`, which returns the key for
`on_delete`/`on_update`: that's why it must come **last**, after the column options.

```python
table.foreign_id("team_id").nullable().references("teams").null_on_delete()
table.foreign(["country", "code"]).references("cities", ["country", "code"]).on_update("cascade")
```

The allowed actions are `"cascade"`, `"set null"`, `"set default"`, `"restrict"` and
`"no action"`, with the shortcuts `cascade_on_delete()`, `null_on_delete()` and
`restrict_on_delete()`.

## 6. `CHECK` constraints

```python
with self.schema.create("products") as table:
    table.decimal("price")
    table.integer("discount").default(0)
    table.check("price >= 0", "products_price_positive")
    table.check("discount BETWEEN 0 AND 100")           # name: products_check_2

with self.schema.table("products") as table:
    table.drop_check("products_price_positive")
```

Without a name, the constraint is called `<table>_check_<n>`, where `n` is its position among the
block's `check()` calls. To be able to drop it later, give it a name.

## 7. Modifying a table

`self.schema.table(...)` modifies an existing table, in the order you write the changes:

```python title="database/migrations/2026_12_11_090000_update_users_table.py"
class UpdateUsersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.table("users") as table:
            table.string("phone", 30).nullable()              # adds a column
            table.rename_column("name", "full_name")
            table.text("bio").nullable().change()             # changes an existing column
            table.drop_column("old_field", "other_field")
            table.drop_unique(["email"])                      # the users_email_unique index
            table.foreign("team_id").references("teams")

    def down(self, db: Connection) -> None:
        with self.schema.table("users") as table:
            table.drop_foreign(["team_id"])
            table.unique("email")
            table.string("old_field").nullable()
            table.string("other_field").nullable()
            table.string("bio").nullable().change()
            table.rename_column("full_name", "name")
            table.drop_column("phone")
```

A column used by a generated column or by a view cannot be dropped while the generated column or
view exists: the database prevents it, and the migration fails.

## 8. Changing a column: `change()`

With `change()` the new definition **replaces** the old one: type, `NULL`, default, collation and
comment become what you write. If the column was `nullable` and must stay so, you have to say it
again:

```python
table.string("name", 100).nullable().change()       # previously string("name", 50).nullable()
```

What stays are the column's **indexes**, **primary key** and **foreign keys**, and on SQLite its
`UNIQUE` and `CHECK` constraints. Adding `.unique()` or `.index()` after `change()` creates a new
one. An `enum`'s constraint is part of the type: changing the values replaces it, switching to
another type removes it.

Existing values are converted to the new type by the database. When you need a different
conversion, write it with `using()`, in your database's syntax:

```python
table.integer("price").change().using("trim(price)")                  # SQLite
table.integer("price").change().using("trim(price)::integer")         # PostgreSQL
```

If a value can't be converted (e.g. `'abc'` to an integer on PostgreSQL), the migration fails and
is rolled back entirely.

Switching to `id()`/`increments()` with `change()` makes the column auto-incrementing and the
primary key (if it isn't already); the counter restarts after the highest value, or from
`starting_value(n)` if that is higher. Conversely, `integer("id").change()` removes the
auto-increment and keeps the primary key.

## 9. Renaming and dropping tables

Renaming and dropping a table also happen in the `with` block:

```python
with self.schema.table("clients") as table:
    table.rename("customers")
    table.string("country", 2).nullable()     # after rename(), applies to "customers"

with self.schema.table("legacy") as table:
    table.drop_if_exists()                    # or drop(), if it must exist
```

Changes written before `rename()` apply to the old name, those after it to the new one.
`drop()` and `drop_if_exists()` must be the last thing in the block.

## 10. Reading the structure

`has_table`, `has_column`, `columns`, `tables` and `inspect` read the structure without changing
it (see [the table](#the-functions)):

```python
def up(self, db: Connection) -> None:
    if not self.schema.has_column("users", "phone"):
        with self.schema.table("users") as table:
            table.string("phone").nullable()

    info = self.schema.inspect("users")
    info.column("email").nullable          # False
    info.primary                           # ["id"]
    [key.on_table for key in info.foreign_keys]   # ["teams"]
```

`inspect` is also the foundation of [SQL import and export](import-export.md): `schema:import`
turns the structure it reads into a migration, `db:export --dialect` into another database's
`CREATE TABLE`.

## 11. Outside migrations: seeders and code

The schema builder doesn't depend on migrations: it lives in `remige.modules.database.schema` and
the `DatabaseProvider` registers it in the container, on the request's connection. A seeder (or
any service) asks for it in its constructor:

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

On any connection: `Schema(db, "sqlite")`, with the URL scheme (`"sqlite"`, `"postgresql"`).

Outside a migration, transactions are up to you (the seeders run by `remige db:seed` commit at
the end). On SQLite foreign keys are enforced: if the schema builder rebuilds a table, use
`foreign_keys_suspended(db)` from `remige.modules.database.schema.dialects.sqlite`, as the
`Migrator` does (see [12](#12-how-it-works-on-sqlite)).

## 12. How it works on SQLite

SQLite (from 3.35) can add, rename and drop columns and create and drop indexes: there the schema
builder uses `ALTER TABLE` directly. For everything else (changing a column, dropping a column
with indexes, keys or constraints, adding or removing primary keys, foreign keys and `CHECK`
constraints, adding a `NOT NULL` column without a default or with a computed default) SQLite has
no command: the table is **rebuilt**, as the SQLite documentation recommends.

1. A new table is created under a temporary name, starting from the **original text** of the
   `CREATE TABLE`: only the affected column or constraint changes, so constraints, collations,
   generated columns and options (`WITHOUT ROWID`, `STRICT`) stay as they are.
2. The data is copied, the old table is dropped and the new one renamed.
3. The table's indexes and triggers are recreated (except indexes on dropped columns) and the
   `AUTOINCREMENT` counter is restored, so ids don't start over. Views that use the table keep
   working.

Several consecutive changes that need a rebuild become a single rebuild. Everything happens
inside the migration's transaction: if a step fails, the database goes back to how it was. On
very large tables the rebuild copies all the data: it takes time and disk space equal to the
table's size.

**Foreign keys.** SQLite only enforces them if asked to on every connection: Remige does this
(`PRAGMA foreign_keys = ON` when opening), so they behave as on PostgreSQL. During a migration
they are **suspended** and checked at the end, before the commit: dropping the old table must not
fire the `ON DELETE CASCADE` of the tables that reference it. If there is a broken reference at
the end, the migration fails and is rolled back.

## 13. On PostgreSQL

Every change is an `ALTER TABLE`, using the syntax of recent versions: `IDENTITY` columns instead
of `SERIAL`, `JSONB`, `SET EXPRESSION` for generated columns (PostgreSQL 17). PostgreSQL runs
everything inside the migration's transaction, `CREATE TABLE` included.

Changing a column's type often **rewrites the table** and **locks** it until it's done, and so
does creating an index: on large production tables, plan for it. To create an index without
blocking writes you need `CREATE INDEX CONCURRENTLY`, which cannot run inside a transaction: run
it outside migrations.

## 14. What it doesn't do, and SQL by hand

The schema builder covers tables, columns of any type (with `custom`), indexes, keys and
constraints. It doesn't handle **views, triggers, functions, sequences, extensions, native
PostgreSQL `ENUM` types, partitions and permissions**: for these use `db.execute(...)`, even in
the same migration. The SQL is your database's; some common differences:

| | SQLite | PostgreSQL |
|---|---|---|
| auto-increment key | `id INTEGER PRIMARY KEY` | `id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY` |
| boolean | `INTEGER` (0/1) | `BOOLEAN` |
| date and time | `TEXT` (ISO 8601) | `TIMESTAMP` / `TIMESTAMPTZ` |
| parameter placeholder | `?` | `%s` |

```python
def up(self, db: Connection) -> None:
    db.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    db.execute("CREATE VIEW active_users AS SELECT * FROM users WHERE deleted_at IS NULL")
```

Tip: use the same database in development and tests as in production, so the migrations you try
are the ones that will run in production.

## 15. How it's built: Table and Dialect

The schema builder separates the **what** from the **how**:

- the **`Table`** (`schema/table.py`) is what you get in the `with`: it collects *what* you want
  to do (an `email` column, string, unique). There is **one for all databases** and it contains
  no SQL;
- the **`Dialect`** (`schema/dialects/base.py`) is the base class that translates the `Table`
  into SQL; each database has its own subclass in its own folder, `PostgresDialect`
  (`dialects/postgres/dialect.py`) and `SQLiteDialect` (`dialects/sqlite/dialect.py`), which
  writes *how* it's done on that database.

```python
table.id()
# Table:            column "id", abstract type "big_increments", auto_increment
# PostgresDialect:  "id" BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY
# SQLiteDialect:    "id" INTEGER PRIMARY KEY AUTOINCREMENT
```

The folder structure, the naming convention, the full path of a migration, the stubs and the
step-by-step guide to **adding a database** are in
**[How the database module works](../under-the-hood/database-internals.md)**.

## 16. Another database

The schema builder has dialects for SQLite and PostgreSQL. Another SQL database needs a driver
(`Database.register_driver`) and a `schema/dialects/<database>/` folder with a `Dialect`
subclass, registered with `Schema.register_dialect("mydb", MyDbDialect)`: the guide, with a
complete example dialect, is in [Adding a database](../under-the-hood/new-database.md).

Without a dialect, migrations for that database work with hand-written SQL; `self.schema`
explains what is missing.
