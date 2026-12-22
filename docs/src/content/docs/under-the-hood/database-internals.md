---
title: "Inside the database module"
---

This guide explains **how `remige.modules.database` is organized**:
- the folders and files, and how their names are chosen;
- how a `with self.schema.create(...)` block turns into SQL;
- how to add a database ([dedicated guide](new-database.md));
- how SQL import and export work;
- what *stubs* are for.

To **use** the module: [Connections and queries](../database/getting-started.md),
[Migrations](../database/migrations.md), [Schema builder](../database/schema.md), [Seeders](../database/seeding.md),
[SQL import and export](../database/import-export.md).

## 1. The naming convention

**The folder states the role, the file states who or what it is about. No suffixes.** The role
is already written in the path, so the file name doesn't repeat it:

| Path | Reads as | Not needed |
|---|---|---|
| `schema/dialects/postgres/dialect.py` | the PostgreSQL dialect | `postgres_dialect.py` |
| `schema/dialects/postgres/inspection.py` | reading PostgreSQL tables | `postgres_inspection.py` |
| `migrations/generator.py` | what writes migration files | `migration_generator.py` |
| `migrations/migration.py` | the base class and the migrations table | `migration_base.py` |
| `seeders/runner.py` | what runs the seeders | `seeder_runner.py` |
| `commands/migrations.py` | the migration commands | `migration_commands.py` |

**Classes, on the other hand, have their full name**, because they are imported and read outside
their folder: `PostgresDialect`, `MigrationCreator`, `SeederRunner`. In code,
`from ...postgres.dialect import PostgresDialect` is clear; a generic `Dialect` would not be.

**Each database has its own folder** in `schema/dialects/`, containing **everything** that
concerns it: the SQL and `schema:dump` (`dialect.py`), reading tables (`inspection.py`)
and the tools only it needs (SQLite has `rebuild.py` and `parser.py`). Adding a
database means
adding a folder; removing it, removing the folder.

**No small files for a single class**: parts that always go together live in the same
file (`column.py` has `Column`, `ForeignKey` and `Expression`; `migration.py` has
`Migration` and `MigrationRepository`). A new file is born when it has a role of its own.

**Folders that contain "one per kind" are plural**: `dialects/` (one dialect per
database), `migrations/`, `seeders/`, `commands/`, `stubs/`.

**A name starting with `_` is internal** to its file: don't import it from outside; it may change.

**Tests mirror the code's folders**, and the test for `x.py` is called `test_x.py`:

| Code | Test |
|---|---|
| `schema/table.py` | `tests/modules/database/schema/test_table.py` |
| `schema/dialects/postgres/dialect.py` | `tests/modules/database/schema/dialects/postgres/test_dialect.py` |
| `schema/dialects/sqlite/parser.py` | `tests/modules/database/schema/dialects/sqlite/test_parser.py` |
| `migrations/generator.py` | `tests/modules/database/migrations/test_generator.py` |
| `seeders/runner.py` | `tests/modules/database/seeders/test_runner.py` |

Features that span several files have a test named after the feature, in the folder
where they are used: `migrations/test_pretend.py`, `migrations/test_schema_dump.py`,
`migrations/test_commands.py`.

## 2. The folder structure

<!-- test: translated -->
```
src/remige/modules/database/
├── __init__.py              the public classes: from remige.modules.database import ...
├── provider.py              DatabaseProvider: registers Database, Connection, Schema and the commands
├── database.py              Database: knows how to connect (URL, driver, pool)
├── connection.py            Connection, AsyncConnection: the connection of a request
├── pool.py                  the PostgreSQL connection pool (DB_POOL=true)
│
├── schema/                  THE SCHEMA BUILDER
│   ├── __init__.py
│   ├── schema.py            Schema: the entry point (create, table, has_table, ...) and schema:dump
│   ├── table.py             Table and Operation: WHAT you want, the same for every database
│   ├── column.py            Column, ForeignKey, Expression (SQL as is) and value checks
│   ├── inspection.py        TableInfo: a table AS IT IS in the database (columns, keys, indexes)
│   ├── reflect.py           reflect(): from a TableInfo to the Table that creates it
│   │
│   └── dialects/            HOW it is written in SQL: one folder per database
│       ├── __init__.py
│       ├── base.py          Dialect: the base class, the part shared by all
│       ├── postgres/
│       │   ├── __init__.py
│       │   ├── dialect.py   PostgresDialect(Dialect), also schema:dump with pg_dump and psql
│       │   └── inspection.py  reads a table from the catalog (pg_attribute, pg_constraint, ...)
│       └── sqlite/
│           ├── __init__.py
│           ├── dialect.py   SQLiteDialect(Dialect), schema:dump and foreign_keys_suspended()
│           ├── inspection.py  reads a table from the PRAGMAs and the CREATE TABLE text
│           ├── rebuild.py   TableRebuilder: rebuilds a table (and TableText)
│           └── parser.py    reads the text of a CREATE TABLE
│
├── migrations/              MIGRATIONS
│   ├── __init__.py
│   ├── migration.py         Migration (the class of your files), MigrationStatus, MigrationRepository
│   ├── migrator.py          Migrator: runs, rolls back, --pretend, fresh, schema:dump
│   ├── generator.py         new files: MigrationCreator (make:migration), MigrationGenerator (schema:import)
│   └── stubs/               the templates of the files created by make:migration
│       ├── migration.create.stub
│       ├── migration.update.stub
│       └── migration.stub
│
├── seeders/                 SEEDERS
│   ├── __init__.py
│   ├── seeder.py            Seeder: the class of your seeders
│   ├── runner.py            SeederRunner: finds, creates and runs seeders (SQL files too)
│   ├── generator.py         SeederGenerator: a seeder with the rows of a table (--from-table)
│   └── stubs/               the templates of the files created by make:seeder
│       ├── seeder.database.stub
│       └── seeder.stub
│
├── data/                    SQL IMPORT AND EXPORT
│   ├── __init__.py
│   ├── script.py            SQL files: splitting into statements, parameters, the header, SqlRecorder
│   ├── exporter.py          DataExporter: schema and data in SQL, for any database (db:export)
│   ├── importer.py          DataImporter: runs an SQL file in a transaction (db:import)
│   └── files.py             SqlFiles: the database/imports and storage/exports folders
│
└── commands/                THE `remige ...` COMMANDS
    ├── __init__.py          DATABASE_COMMANDS: all the commands, for the provider
    ├── migrations.py        migrate, migrate:status, ..., make:migration, schema:dump, schema:import
    ├── seeders.py           db:seed, make:seeder
    └── data.py              db:export, db:import
```

Dependencies go in one direction only: `commands/` uses `migrations/`, `seeders/` and `data/`,
which use `schema/`, which uses `connection.py`. `schema/` knows nothing about migrations: that's why
it is also used in seeders and in your code.

In your project, the corresponding folders are:

<!-- test: translated -->
```
my_project/
├── database/
│   ├── migrations/       the migration files (MIGRATIONS_PATH)
│   ├── seeders/          the seeders (SEEDERS_PATH)
│   ├── schema/           the schema:dump file (SCHEMA_PATH)
│   └── imports/          the SQL files to load: db:import, run_sql_file (IMPORTS_PATH)
├── storage/
│   └── exports/          the generated SQL files: db:export, --output (EXPORTS_PATH)
└── stubs/                optional: your templates for make:migration and make:seeder (STUBS_PATH)
```

## 3. The schema builder: the what and the how

| Piece | Where | What it does | Knows SQL? |
|---|---|---|---|
| `Schema` | `schema/schema.py` | the entry point: opens the `with` block, picks the dialect | no |
| `Table` | `schema/table.py` | collects **what** you want to do to the table | no |
| `Column`, `ForeignKey`, `Expression` | `schema/column.py`, ... | the parts of the `Table` | no |
| `Dialect` and subclasses | `schema/dialects/` | writes and runs a database's **SQL** | yes, only they do |

The idea is to separate the **what** from the **how**:

- *what*: "add an `email` column, a string of 255, unique". It is the same for every database,
  and the **`Table`** describes it;
- *how*: `ALTER TABLE "users" ADD COLUMN "email" VARCHAR(255)` and
  `CREATE UNIQUE INDEX ...`. It changes from database to database, and the **`Dialect`** writes it.

**`Table` is not a base class** and has no subclasses: there is only one, for all databases. The
base class is **`Dialect`**: `PostgresDialect` and `SQLiteDialect` are its subclasses, and
each translates the same `Table` into its own SQL.

<!-- test: translated -->
```
  with schema.create("users") as table:     ┌──────────────────────┐
      table.string("email").unique()        │        Table          │  only one, the same for all
                                            │ [operation, ...]      │
                                            └──────────┬───────────┘
                                                       │ when the with block closes
                                        ┌──────────────┴──────────────┐
                                        ▼                              ▼
                               ┌─────────────────┐            ┌─────────────────┐
                               │ PostgresDialect │            │  SQLiteDialect  │  subclasses of Dialect
                               └────────┬────────┘            └────────┬────────┘
                                        ▼                              ▼
                                  PostgreSQL SQL                   SQLite SQL
```

## 4. What the Table does

The `Table` is a **list of operations**, in the order you write them. Each method adds
an `Operation` to the `table.operations` list; column methods return the `Column`,
so options can be chained.

```python
from remige.modules.database import Table

table = Table("users", creating=True)      # what you get in the `with`
table.id()
table.string("email").unique()
table.boolean("active").default(True)
table.check("length(email) > 3", "email_long_enough")
```

After these lines `table.operations` contains this, and **nothing has been run**:

| `kind` | what it carries |
|---|---|
| `"column"` | `Column(name="id", type="big_increments", auto_increment=True)` |
| `"column"` | `Column(name="email", type="string", params={"length": 255}, unique_index=True)` |
| `"column"` | `Column(name="active", type="boolean", default_value=True)` |
| `"check"` | `name="email_long_enough"`, `expression="length(email) > 3"` |

The type is **abstract**: `"string"`, `"boolean"`, `"big_increments"`. It doesn't say `VARCHAR`,
`BOOLEAN` or `IDENTITY`: those are words of a specific database, and the dialect picks them.

What the `Table` does:

- **collects** columns, indexes, keys, constraints and changes, in order;
- **checks right away** whatever it can check without a database: a length of 0, an `enum`
  with no values, `drop()` inside `create`, an expression index without a name. That way the
  error points at the wrong line, before touching the database;
- **computes the automatic names** of indexes and keys (`users_email_unique`), the same on every database.

What it does **not** do: it doesn't write SQL, doesn't read the database, doesn't know which database is underneath.

## 5. What the Dialect does

The dialect receives the `Table` when the `with` block closes and does three things:

1. **translates the types**: each dialect has a `types` dictionary, from abstract type to SQL type;
2. **writes the SQL** for each operation, with its database's syntax;
3. **runs it**, in the right order, on the connection.

### The base class: `Dialect`

`schema/dialects/base.py` contains what is **the same for all** SQL databases:

| Method | What it does |
|---|---|
| `create(table)` | the `CREATE TABLE` with columns, primary key, foreign keys and `CHECK`; then indexes and comments |
| `alter(table)` | the changes from `schema.table(...)` in order, with `rename()` and `drop()` of the table |
| `type_sql(column)` | the SQL type from the `types` dictionary (`"VARCHAR({length})"` → `VARCHAR(255)`) |
| `literal(value)` | a Python value as an SQL literal (`'text'`, `42`, `NULL`, a date) |
| `quote(name)` | a quoted name: `"users"` |
| `primary_sql`, `foreign_sql`, `check_sql`, `enum_check_sql` | the constraints |
| `create_index(...)` | `CREATE [UNIQUE] INDEX ... [USING ...] (...) [WHERE ...]` |
| `drop`, `rename`, `drop_all_tables` | whole tables |

And it leaves to subclasses what **changes**:

| To write in the subclass | Why |
|---|---|
| `types` | each database has its own types |
| `has_table`, `columns`, `tables` | each database has its own catalog (`pg_tables`, `sqlite_master`, ...) |
| `column_sql(column)` | a column definition (auto-increment, for example, differs everywhere) |
| `run_operations(table, operations)` | how each change is run (`ALTER TABLE`, or something else) |
| optional: `comments`, `table_prefix`, `table_suffix`, `index_algorithm`, `boolean`, `binary`, `expression`, `created` | where the database behaves differently from the base |

### The subclasses: same operation, two SQLs

For `table.id()` the `Table` always says `type="big_increments", auto_increment=True`. The two
dialects write:

```python
# PostgresDialect.types["big_increments"] == "BIGINT", and column_sql adds the identity:
'"id" BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY'

# SQLiteDialect.types["big_increments"] == "INTEGER" (SQLite wants INTEGER for auto-increment):
'"id" INTEGER PRIMARY KEY AUTOINCREMENT'
```

For changes, each dialect's `run_operations` calls one method per operation kind,
`_<kind>`: `_add`, `_change`, `_drop_column`, `_unique`, `_check`, ... That way you can see at a
glance how a database runs each change:

```python title="remige/modules/database/schema/dialects/postgres/dialect.py"
class PostgresDialect(Dialect):
    def run_operations(self, table, operations):
        for operation in operations:
            getattr(self, f"_{operation.kind}")(table, operation)   # "add" → self._add(...)

    def _add(self, table, operation):
        self._alter(table, f"ADD COLUMN {self.column_sql(operation.column)}")

    def _check(self, table, operation):
        self._alter(table, f"ADD {self.check_sql(operation)}")
```

`SQLiteDialect.run_operations` does the same, but first checks whether SQLite can make the change
with `ALTER TABLE`; if it can't, it hands it to the `TableRebuilder` (see [7](#7-the-sqlite-folder)).

These are the operation kinds (`kind`); a new dialect must be able to run them all:

| `kind` | from | | `kind` | from |
|---|---|---|---|---|
| `add` | `table.string(...)` | | `drop_index` | `drop_index`, `drop_unique` |
| `change` | `table.string(...).change()` | | `rename_index` | `rename_index` |
| `drop_column` | `drop_column`, `drop_timestamps` | | `primary` / `drop_primary` | `primary`, `drop_primary` |
| `rename_column` | `rename_column` | | `foreign` / `drop_foreign` | `foreign`, `references`, `drop_foreign` |
| `unique` / `index` | `unique`, `index`, `spatial_index` | | `check` / `drop_check` | `check`, `drop_check` |
| `fulltext` | `fulltext` | | `rename_table` / `drop_table` | `rename`, `drop`: handled by `Dialect.alter` |

## 6. An example from start to finish

The migration:

```python
with self.schema.create("users") as table:
    table.id()
    table.string("email").unique()
    table.boolean("active").default(True)
```

**1. `Schema.create("users")`** creates a `Table("users", creating=True)` and hands it to you in the `with`.

**2. Inside the `with`** the three lines add three `"column"` operations to the `Table`. No queries.

**3. When the `with` block closes** the `Schema` picks the dialect from the URL scheme
(`DATABASE_URL=postgresql://...` → `PostgresDialect`) and calls `dialect.create(table)`.

**4. The dialect writes and runs.** On PostgreSQL:

```sql
CREATE TABLE "users" (
    "id" BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    "email" VARCHAR(255) NOT NULL,
    "active" BOOLEAN NOT NULL DEFAULT TRUE
)
CREATE UNIQUE INDEX "users_email_unique" ON "users" ("email")
```

On SQLite, **from the same `Table`**:

```sql
CREATE TABLE "users" (
    "id" INTEGER PRIMARY KEY AUTOINCREMENT,
    "email" VARCHAR(255) NOT NULL,
    "active" BOOLEAN NOT NULL DEFAULT 1
)
CREATE UNIQUE INDEX "users_email_unique" ON "users" ("email")
```

The differences (`IDENTITY` versus `AUTOINCREMENT`, `TRUE` versus `1`) are all in the dialects.

Then, a change:

```python
with self.schema.table("users") as table:
    table.string("name", 100).nullable()     # adds a column
    table.string("email", 320).change()       # changes a column's type
```

PostgreSQL has a command for each change:

```sql
ALTER TABLE "users" ADD COLUMN "name" VARCHAR(100)
ALTER TABLE "users" ALTER COLUMN "email" DROP IDENTITY IF EXISTS
ALTER TABLE "users" ALTER COLUMN "email" DROP DEFAULT
ALTER TABLE "users" ALTER COLUMN "email" TYPE VARCHAR(320) USING "email"::VARCHAR(320)
ALTER TABLE "users" ALTER COLUMN "email" SET NOT NULL
COMMENT ON COLUMN "users"."email" IS NULL
```

SQLite adds the column with `ALTER TABLE`, but can't change its type: it rebuilds the
table, keeping data and indexes:

```sql
ALTER TABLE "users" ADD COLUMN "name" VARCHAR(100)
CREATE TABLE "__remige_tmp_users" (
    "id" INTEGER PRIMARY KEY AUTOINCREMENT,
    "email" VARCHAR(320) NOT NULL,
    "active" BOOLEAN NOT NULL DEFAULT 1,
    "name" VARCHAR(100)
)
INSERT INTO "__remige_tmp_users" ("id", "email", "active", "name") SELECT "id", "email", "active", "name" FROM "users"
DROP TABLE "users"
ALTER TABLE "__remige_tmp_users" RENAME TO "users"
CREATE UNIQUE INDEX "users_email_unique" ON "users" ("email")
```

You can see the SQL of any migration, without running it, with `remige migrate --pretend`.

## 7. The SQLite folder

The dialect should only **translate**. But SQLite has no `ALTER COLUMN`, nor commands to add
keys or constraints to an existing table: for those changes the table has to be rebuilt,
starting from the text of its `CREATE TABLE`. That is a big job, and not "translating", so it
lives in its own files, next to the dialect, in `schema/dialects/sqlite/`:

| File | What it does | Used by |
|---|---|---|
| `dialect.py` | `SQLiteDialect`: types, `column_sql`, one method per operation, like the other dialects; `schema:dump` (from `sqlite_master`); `foreign_keys_suspended()`, which suspends foreign keys during a migration and checks them before the commit | `Schema`, `Migrator`, `DataImporter` |
| `rebuild.py` | `TableRebuilder`: creates the new table, copies the data, swaps the tables, recreates indexes and triggers, restores the counter. `TableText` is the text of the `CREATE TABLE`, changed **one piece at a time** | `SQLiteDialect` |
| `parser.py` | reads the text of a `CREATE TABLE` (as stored in `sqlite_master`) and splits it into columns and constraints, remembering where each piece is | `TableText`, `SQLiteDialect` |

So `sqlite/dialect.py` reads like `postgres/dialect.py`. When an operation can't be done
with `ALTER TABLE`, the dialect just writes `TableRebuilder(self).rebuild(table, operations)`.

It starts from the **original text**, instead of rewriting the table from scratch, so as not to
lose what can't be read anywhere else: hand-written `CHECK` constraints, collations, generated
columns, `STRICT`. This is exactly the procedure the SQLite documentation recommends.

## 8. Adding an SQL database

The step-by-step guide, with a complete example, is **[Adding an SQL database](new-database.md)**.
In short:

| Step | Where (in Remige) | What it unlocks |
|---|---|---|
| 1. the driver | `database.py`: `Database.register_driver("mydb", connect, placeholder="%s")` | connections, transactions, `db.insert/update/delete`, migrations with `db.execute` |
| 2. the dialect | `schema/dialects/mydb/dialect.py`: `MyDbDialect(Dialect)`, in `Schema.dialects` | `self.schema`, `migrate:fresh`, `--pretend --output --dialect mydb`, `db:export --dialect mydb` |
| 3. reading | `schema/dialects/mydb/inspection.py`: `inspect()`, `abstract_type()` | `db:export` from MyDB, `schema:import`, `make:seeder --from-table` |
| 4. the dump | `dump_schema()`, `load_schema()` in the dialect | `schema:dump` |
| 5. the tests | `tests/modules/database/schema/dialects/mydb/`, `tests/integration/` | |

In your project, without touching Remige, the driver and the dialect are registered from a provider.

## 9. Stubs: the templates of generated files

A **stub** is the **template of a file that Remige creates for you**. When you write
`remige make:migration create_flights_table`, Remige doesn't write the file line by line in Python
code: it takes a template, `migration.create.stub`, and replaces its placeholders.

The template (`migrations/stubs/migration.create.stub`):

```jinja
"""Migration: {{ name }}."""

from remige.modules.database import Connection, Migration


class {{ class }}(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("{{ table }}") as table:
            table.id()
            table.timestamps()

    def down(self, db: Connection) -> None:
        with self.schema.table("{{ table }}") as table:
            table.drop_if_exists()
```

The created file, `database/migrations/2026_12_10_153000_create_flights_table.py`:

```python title="database/migrations/2026_12_11_090000_create_flights_table.py"
"""Migration: create_flights_table."""

from remige.modules.database import Connection, Migration


class CreateFlightsTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("flights") as table:
            table.id()
            table.timestamps()

    def down(self, db: Connection) -> None:
        with self.schema.table("flights") as table:
            table.drop_if_exists()
```

The extension is `.stub` and not `.py` on purpose: they are not Python modules (`{{ class }}` is
not valid Python), so neither Python nor ruff nor mypy try to read them.

### Which stubs exist

| Stub | Used by | When |
|---|---|---|
| `migrations/stubs/migration.create.stub` | `make:migration` | the name is `create_<table>_table` |
| `migrations/stubs/migration.update.stub` | `make:migration` | the name is `..._to_<table>_table`, `..._from_...`, `..._in_...` |
| `migrations/stubs/migration.stub` | `make:migration` | any other name |
| `seeders/stubs/seeder.database.stub` | `make:seeder` | the name is `DatabaseSeeder` |
| `seeders/stubs/seeder.stub` | `make:seeder` | any other name |

The name follows the `<what>.<variant>.stub` pattern: `migration.create.stub` is the "create"
migration, `migration.stub` the one without a variant.

### The placeholders

| Placeholder | Becomes | Example |
|---|---|---|
| `{{ name }}` | the migration name | `create_flights_table` |
| `{{ class }}` | the class name | `CreateFlightsTable`, `UsersSeeder` |
| `{{ table }}` | the table, inferred from the name | `flights` |

Spaces inside the braces don't matter: `{{class}}` and `{{ class }}` are the same. Seeders only
have `{{ class }}`. A placeholder that isn't in the table (a typo, `{{ tabel }}`) stops the
command with an error that names it and lists the valid ones, instead of creating a broken file:

```text
Error: The template 'stubs/migration.create.stub' has an unknown placeholder {{ tabel }}: it can use {{ name }}, {{ class }}, {{ table }}.
```

### Using your own templates

If your team wants every new table to always have `soft_deletes()`, or every seeder to have a
certain import, there's no need to change Remige: create a `stubs/` folder in the project with a
file **with the same name** as the template to replace. The project's one takes precedence; for
the others the built-in one is used.

```
my_project/
└── stubs/
    └── migration.create.stub
```

```jinja
"""Migration: {{ name }}."""

from remige.modules.database import Connection, Migration


class {{ class }}(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("{{ table }}") as table:
            table.id()
            table.timestamps_tz()
            table.soft_deletes()

    def down(self, db: Connection) -> None:
        with self.schema.table("{{ table }}") as table:
            table.drop_if_exists()
```

The folder can be changed with the `STUBS_PATH` setting (default `stubs`).

## 10. From migration to database: the full path

What happens with `remige migrate`, file by file:

1. `commands/migrations.py`: `MigrateCommand` receives the command and asks the container for
   the `Migrator`.
2. `migrations/migrator.py`: the `Migrator` asks the `MigrationRepository`
   (`migrations/migration.py`) which migrations are already in the `migrations` table, and finds
   the pending ones in `database/migrations/`.
3. For each migration it opens a transaction; on SQLite it suspends foreign keys
   (`foreign_keys_suspended()` in `schema/dialects/sqlite/dialect.py`). It loads the file, creates your `Migration` class and
   gives it `self.schema`, a `Schema` on the same connection.
4. Your `up()` opens the `with self.schema...` blocks: the `Schema` (`schema/schema.py`) creates the
   `Table` (`schema/table.py`), and you fill it.
5. When each block closes, the `Schema` passes the `Table` to the database's dialect
   (`schema/dialects/postgres/dialect.py` or `schema/dialects/sqlite/dialect.py`), which writes and
   runs the SQL; SQLite, when needed, rebuilds the table (`schema/dialects/sqlite/rebuild.py`).
6. Once `up()` is done, the `Migrator` checks the foreign keys (SQLite), writes the migration to the
   `migrations` table and commits. If anything failed, rollback: the database goes back to
   how it was.

`remige migrate:rollback` takes the same path in reverse: it calls `down()` on the migrations
of the last batch, starting from the most recent, and removes them from the `migrations` table (see
[`up()` and `down()`](../database/migrations.md#up-and-down-forward-and-back)).

## 11. The reverse path: from the database to the Table (import and export)

The schema builder goes from Python to SQL. `db:export`, `schema:import` and `make:seeder --from-table`
do the opposite: they start from tables that already exist. There are three pieces, and each
lives where the naming convention says.

<!-- test: translated -->
```
the database                      schema/dialects/<db>/inspection.py
    │  Dialect.inspect("posts")     reads the catalog (PRAGMA, pg_catalog)
    ▼
TableInfo                         schema/inspection.py
    │  the table as it is: real SQL types, defaults as SQL, keys, indexes, CHECK
    │  reflect(info, dialect)       schema/reflect.py
    │  Dialect.abstract_type        recognizes types: "character varying(80)" → string(80)
    ▼
Table                             schema/table.py (the same one migrations use)
    ├──► another Dialect.create    → CREATE TABLE for another database      (data/exporter.py)
    └──► MigrationGenerator        → Python code of a migration             (migrations/generator.py)
```

- **`TableInfo`** describes the table **as it is** (`VARCHAR(120)`, `'draft'::character varying`);
  the `Table` describes what you **want** (`string("email", 120)`, `default("draft")`). Going
  from one to the other is `reflect()`, the same for all databases: the differences live
  in the dialect's methods (`inspect`, `abstract_type`, `portable_expression`).
- **`data/exporter.py`** has any dialect write the `Table` on a fake
  connection (`SqlRecorder`, in `data/script.py`) that records the queries instead of running them: that way
  the SQL for PostgreSQL can be written even without a PostgreSQL. Rows become `INSERT`s with
  the target database's `Dialect.literal()`; after the rows, `after_data_sql()` realigns
  the counters.
- **`migrate --pretend --output`** uses the same `SqlRecorder`: migrations run on a
  connection that records the queries with their parameters, then `inline()` writes the parameters
  as literals.
- **`data/importer.py`** splits the file into statements (`split_statements`, which understands
  strings, comments, `$$` and triggers) and runs them in a transaction.

An example from the code:

```python
schema = Schema(db, "sqlite")
info = schema.inspect("posts")
info.columns[1]            # ColumnInfo(name='user_id', sql_type='BIGINT', nullable=False, ...)
info.foreign_keys[0]       # ForeignKeyInfo(name='posts_user_id_foreign', columns=['user_id'],
                           #                on_table='users', on_columns=['id'], on_delete='cascade')
table = reflect(info, schema.dialect)
table.columns[1].type      # 'big_integer'

recorder = SqlRecorder()
PostgresDialect(recorder, SqlRecorder()).create(table)
recorder.queries           # ['CREATE TABLE "posts" (\n    "id" BIGINT GENERATED BY DEFAULT ...']
```
