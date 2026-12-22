---
title: "SQL import and export"
---

Remige can write as SQL what you describe in Python, and read back into Python what already
exists as SQL. Everything goes through the [schema builder](schema.md), so the SQL can be written
**for the database you want**: you develop on SQLite and prepare the files for PostgreSQL, or
the other way round.

| You want... | Command |
|---|---|
| to copy schema and data into an SQL file (backup, move) | `remige db:export FILE [--dialect ...]` |
| to run an SQL file against the database | `remige db:import FILE [--dialect ...]` |
| the SQL of the migrations, to run elsewhere | `remige migrate --pretend --output FILE [--dialect ...]` |
| a migration from the tables you already have | `remige schema:import [--table ...] [--file FILE]` |
| a seeder with the rows of a table | `remige make:seeder Name --from-table table` |
| to load an SQL file (or a folder) from a seeder | `self.run_sql_file("file.sql")`, `self.run_sql_file("folder")` |

`--dialect` says **which database** the SQL is for: `sqlite` or `postgresql` (also `postgres`),
and any database [you add yourself](../under-the-hood/new-database.md). Without `--dialect`, the connection's
database (`DATABASE_URL`) applies.

### The folders: `database/imports` and `storage/exports`

SQL files have two folders, so the files you load and the files you generate do not get mixed
up. The files to load are part of the project, next to migrations and seeders; the generated ones
are data, and go with the other files the application writes, in
[`storage`](../modules/storage.md):

<!-- test: translated -->
```
my_project/
├── database/
│   ├── migrations/
│   ├── seeders/
│   └── imports/                       IMPORTS_PATH: the files to load
│       ├── 001_roles.sql                  remige db:import          (all, in name order)
│       ├── 002_customers.sql              remige db:import 002_customers.sql
│       └── catalog/                       remige db:import catalog   (only this folder)
│           ├── 001_categories.sql
│           └── 002_products.sql
└── storage/                           STORAGE_ROOT: the files the application writes
    └── exports/                       EXPORTS_PATH: the generated files
        ├── export_2026_12_11_153000.sql   remige db:export
        ├── export_2026_12_11_160000/      remige db:export --per-table
        │   ├── 001_teams.sql
        │   ├── 002_users.sql
        │   └── 003_foreign_keys.sql
        ├── prod.sql                       remige db:export prod.sql --dialect postgresql
        └── deploy.sql                     remige migrate --pretend --output deploy.sql
```

**Where they are.** The folders live in **your project**, the one where you run `remige` (the
current folder), not inside the Remige package. At first they do not exist:

- `storage/exports` is created automatically on the first `db:export` (or
  `migrate --pretend --output`). It follows `STORAGE_ROOT`: with `STORAGE_ROOT=/var/lib/shop`,
  exports go to `/var/lib/shop/exports`;
- `database/imports` you create yourself when you add the first file: `mkdir -p database/imports`.
  Until it exists, `remige db:import` replies `Error: The folder 'database/imports' doesn't exist.`

A file to import is plain SQL, one statement after another:

```sql title="database/imports/001_users.sql"
-- No "-- remige: dialect=..." header: works for both SQLite and PostgreSQL.
INSERT INTO users (name, email) VALUES ('Barbara', 'barbara@example.com');
INSERT INTO users (name, email) VALUES ('Edsger', 'edsger@example.com');
```

```text
$ remige migrate
$ remige db:import
Imported: database/imports (1 file, 2 statements)
```

| Command | Folder |
|---|---|
| `db:import`, `schema:import --file`, `run_sql_file()` | **reads** from `database/imports` |
| `db:export`, `migrate --pretend --output` | **writes** to `storage/exports` |

A relative path is resolved inside the command's folder; one that starts with `./` or `../`, or
an absolute one, is used as is.

| You write | File |
|---|---|
| `remige db:import` | all the `.sql` files in `database/imports`, in name order (not subfolders) |
| `remige db:import catalog` | all the `.sql` files in `database/imports/catalog`, in name order |
| `remige db:import customers.sql` | `database/imports/customers.sql` (`.sql` files only) |
| `remige db:import catalog/002_products.sql` | one file in a subfolder |
| `remige db:import ./dump.sql` | `dump.sql` in the current folder |
| `remige db:export` | `storage/exports/export_<date>_<time>.sql` |
| `remige db:export --per-table` | the folder `storage/exports/export_<date>_<time>/`, one file per table |
| `remige db:export backup.sql` | `storage/exports/backup.sql` |
| `remige db:export customers/2026.sql` | `storage/exports/customers/2026.sql` |
| `remige db:export /tmp/backup.sql` | `/tmp/backup.sql` |
| `remige db:export -` | no file: to the screen (to pipe into `less`, `sqlite3`, `psql`) |
| `remige migrate --pretend --output deploy.sql` | `storage/exports/deploy.sql` |
| `remige schema:import --file legacy.sql` | reads `database/imports/legacy.sql` |
| `self.run_sql_file("municipalities.sql")` | `database/seeders/municipalities.sql`, otherwise `database/imports/municipalities.sql` |
| `self.run_sql_file("catalog")` | all the `.sql` files in `database/imports/catalog`, in name order |

To load a file someone gave you, or an export made on another computer:

```text
$ mkdir -p database/imports
$ cp ~/Downloads/customers.sql database/imports/
$ remige db:import customers.sql                                  # just this one
$ cp -r storage/exports/export_2026_12_11_160000 database/imports/copy
$ remige db:import copy                                           # the whole folder
$ remige db:import                                                # all the .sql files in imports/
```

Other folders? `IMPORTS_PATH` and `EXPORTS_PATH` in `.env`.

**Git.** `storage/exports` contains generated files, often with real data: it stays out of git
with the rest of `storage/` (already in the `.gitignore` of `remige new`). `database/imports`
depends on what you put in it:
configuration data (roles, statuses, municipalities) is versioned like the rest of the code; a
copy of customer data is not.

Every option, with all the allowed and rejected combinations: [Commands](../modules/console.md#built-in-commands).

## 1. The file header

Every SQL file written by Remige starts with a line that says which database it is for:

```sql
-- remige: dialect=postgresql
```

`db:import` and `run_sql_file` read it: if the file is for another database they stop **before
running anything**, with a message that says how to regenerate it. A hand-written file (or one
from `pg_dump`, `sqlite3 .dump`) usually has no header: it runs as is, or you declare the
database yourself with `--dialect`.

```text
$ DATABASE_URL=sqlite:///app.sqlite3 remige db:import backup-pg.sql
2026-12-15 10:12:40,551 ERROR    remige: Command db:import failed: backup-pg.sql is SQL for postgresql, but the database is sqlite: generate it again with
`remige db:export FILE --dialect sqlite` (or `remige migrate --pretend --output FILE --dialect sqlite`).
```

## 2. `db:export`: schema and data in a file

```text
$ remige db:export backup.sql                          # everything, for this database
$ remige db:export prod.sql --dialect postgresql       # everything, for PostgreSQL
$ remige db:export schema.sql --schema-only            # only the tables
$ remige db:export data.sql --data-only                # only the rows
$ remige db:export statuses.sql --table statuses --table roles   # only some tables
$ remige db:export                                     # storage/exports/export_<date>_<time>.sql
$ remige db:export --per-table                         # a folder, one file per table
$ remige db:export - | less                            # to the screen
```

How it works:

1. each table is **read from the database** (columns, types, defaults, keys, indexes, `CHECK`);
2. it becomes the same `Table` you would write in a migration;
3. the **target dialect** writes its `CREATE TABLE`;
4. the rows become `INSERT` statements with the values written the way that database wants them
   (booleans, binaries, dates, quotes).

An example: this SQLite database...

```python
with self.schema.create("users") as table:
    table.id()
    table.string("email", 120).unique()
    table.enum("status", ["active", "suspended"]).default("active")
    table.boolean("admin").default(False)
    table.binary("avatar").nullable()

with self.schema.create("posts") as table:
    table.id()
    table.foreign_id("user_id").references("users").cascade_on_delete()
    table.string("title")
    table.integer("votes").default(0)
    table.index("title", "posts_popular", where="votes > 10")
```

...exported with `remige db:export prod.sql --dialect postgresql` becomes:

```sql
-- remige: dialect=postgresql
-- remige db:export from sqlite: schema and data, 2 tables.

BEGIN;

CREATE TABLE "users" (
    "id" BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    "email" VARCHAR(120) NOT NULL,
    "status" VARCHAR(255) NOT NULL DEFAULT 'active' CONSTRAINT "users_status_check" CHECK ("status" IN ('active', 'suspended')),
    "admin" BOOLEAN NOT NULL DEFAULT FALSE,
    "avatar" BYTEA
);
CREATE UNIQUE INDEX "users_email_unique" ON "users" ("email");

CREATE TABLE "posts" (
    "id" BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    "user_id" BIGINT NOT NULL,
    "title" VARCHAR(255) NOT NULL,
    "votes" INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX "posts_popular" ON "posts" ("title") WHERE votes > 10;

-- users
INSERT INTO "users" ("id", "email", "status", "admin", "avatar") VALUES
    (1, 'ada@example.com', 'active', TRUE, E'\\x00ff'::bytea),
    (2, 'bob@example.com', 'suspended', FALSE, NULL);
SELECT setval(pg_get_serial_sequence('"users"', 'id'), coalesce(max("id"), 0) + 1, false) FROM "users";

-- posts
INSERT INTO "posts" ("id", "user_id", "title", "votes") VALUES
    (1, 1, 'Hello; world', 12);
SELECT setval(pg_get_serial_sequence('"posts"', 'id'), coalesce(max("id"), 0) + 1, false) FROM "posts";

ALTER TABLE "posts" ADD CONSTRAINT "posts_user_id_foreign" FOREIGN KEY ("user_id") REFERENCES "users" ("id") ON DELETE CASCADE;

COMMIT;
```

Note that:

- SQLite booleans (`1`/`0`) become `TRUE`/`FALSE`, `BLOB`s become `bytea`;
- on PostgreSQL the **foreign keys come after the data**: rows go in in any order, even with
  tables that reference each other;
- after the rows of a table with `id()` there is a `setval`: the counter restarts from the
  highest id, so the next `INSERT` without an id does not conflict;
- on SQLite the file starts with `PRAGMA foreign_keys = OFF;` and the keys are in the
  `CREATE TABLE` (SQLite cannot add them afterwards);
- table order follows the foreign keys: referenced tables first;
- computed columns (`stored_as`) are not in the `INSERT`s: the database recomputes them;
- a text with a backslash is written `E'a\\b'` on PostgreSQL: it reads the same whatever the
  server's `standard_conforming_strings` setting;
- a text with the NUL character (`\0`) is written `CAST(X'...' AS TEXT)` on SQLite, so it comes
  back whole. PostgreSQL can't store NUL in a text: the export stops and names the table and
  column, so you can clean the value first.

The file is **never replaced**: if `backup.sql` already exists, `db:export` stops
(`'backup.sql' already exists: choose another name, or pass --overwrite.`). With `--overwrite`
it replaces it. Either way the file is written to a new temporary file next to it and renamed
only at the end: a failed export leaves no half file, and a file or link already there with
the temporary name is never touched. The file is **readable only by you** (`0600`): it holds
all the data.

**`--data-only`** skips the `CREATE TABLE` and the migrations table too: it is for filling a
database already created with `remige migrate`. **Without** `--data-only` the migrations table
is exported, so the target database already knows which migrations it has.

With `--data-only` the foreign keys are already in the target database, so the rows go in **in
key order**: referenced tables first. That is almost always enough. It is not enough only with
tables that reference **each other** (`users.team_id` → `teams` and `teams.owner_id` → `users`)
and rows that really reference each other in both directions:

- on SQLite it works anyway: `db:import` suspends the keys and checks them at the end;
- on PostgreSQL use the full export (without `--data-only`) on an empty database: there the keys
  come after the data.

The file can be run with `remige db:import`, but also with the database's own tools:

```text
$ psql "$DATABASE_URL" -f storage/exports/prod.sql
$ sqlite3 copy.sqlite3 < storage/exports/backup.sql
$ remige db:export - --dialect sqlite | sqlite3 copy.sqlite3
```

### One file per table: `--per-table`

With `--per-table` the export is a **folder** with one file per table. Handy for looking at or
versioning one table at a time, for handing someone only the data they need, or for reloading a
single table.

```text
$ remige db:export --per-table
Exported: storage/exports/export_2026_12_11_160000 (4 files)
$ remige db:export catalog --per-table --table categories --table products   # storage/exports/catalog/
$ remige db:export pg --per-table --dialect postgresql                       # for PostgreSQL
$ remige db:export statuses --per-table --data-only                          # only the rows
```

<!-- test: translated -->
```
storage/exports/export_2026_12_11_160000/
├── 001_migrations.sql
├── 002_teams.sql            CREATE TABLE teams, then its rows
├── 003_users.sql            CREATE TABLE users, then its rows
└── 004_foreign_keys.sql     PostgreSQL only: the foreign keys, after all the data
```

- **The number is the order**: first the tables referenced by foreign keys, then the ones that
  reference them. Run in name order, the files recreate the database.
- Each file is **complete on its own**: header, transaction, `CREATE TABLE`, rows and counter.
  It can also be run with `psql -f` or `sqlite3`, one at a time and in order.
- On PostgreSQL the foreign keys are in the **last file**, so rows go in in any order even with
  tables that reference each other. On SQLite they are in each file's `CREATE TABLE` (SQLite
  cannot add them afterwards).
- With `--data-only` there is no foreign keys file and no migrations table.
- A folder that already exists is never replaced, and `--overwrite` does not apply here: choose
  another name.

To import it, copy it into the imports; then load the whole folder, in a single transaction, or
just one file:

```text
$ cp -r storage/exports/export_2026_12_11_160000 database/imports/copy
$ remige db:import copy                                         # all the files, all or nothing
Imported: database/imports/copy (4 files, 31 statements)
$ remige db:import copy/003_users.sql                           # only users
```

## 3. `db:import`: running a file

```text
$ remige db:import                                      # all the .sql files in database/imports
Imported: database/imports (3 files, 42 statements)
$ remige db:import backup.sql                           # database/imports/backup.sql
Imported: database/imports/backup.sql (14 statements)
$ remige db:import catalog                              # a subfolder: its .sql files in name order
$ remige db:import legacy.sql --dialect postgresql      # file without a header
$ remige db:import backup.sql --force                   # in production, without confirmation
```

- The file runs **in a single transaction**: if a statement fails, nothing is left behind and
  the error says which one (`statement 7`). With a folder there is one transaction for all the
  files, and the error also names the file (`Import of 003_users.sql failed (statement 2)`).
- The file's `BEGIN`/`COMMIT` and `PRAGMA foreign_keys` are skipped, and `ROLLBACK` and
  `SAVEPOINT` are refused: see [One transaction for the whole file](#one-transaction-for-the-whole-file).
- On SQLite foreign keys are suspended during the import and **checked at the end**: a broken
  reference rolls everything back.
- The file is split into statements without being fooled by `;` inside strings, comments,
  PostgreSQL `$$ ... $$` blocks and SQLite `BEGIN ... END` triggers.
- In production (`APP_ENV=production`) it asks for confirmation, like `migrate`.

To import into a database that already exists, use a data-only file (`--data-only`); a full
file has the `CREATE TABLE` statements and must be imported into an **empty** database.

### One transaction for the whole file

A **transaction** is a group of statements the database saves all together, or not at all.
`db:import` opens one before the first statement of the file and closes it after the last: if
anything fails along the way, the database goes back to how it was before the import. You never
end up with half a file imported.

That is why the file can't open or close transactions of its own. Take this file, written by
hand in two pieces:

```sql
BEGIN;
INSERT INTO cities (name) VALUES ('Rome');
COMMIT;

BEGIN;
INSERT INTO cities (name) VALUES ('Milan');
INSERT INTO towns (name) VALUES ('Como');   -- the table is called cities: this fails
COMMIT;
```

Run as it is (with `sqlite3` or `psql`), the first `COMMIT` saves Rome for good, and when the
second piece fails Rome stays in the database. `db:import` **skips** the file's `BEGIN` and
`COMMIT` (written in any form: `BEGIN TRANSACTION`, `START TRANSACTION`, `COMMIT WORK`,
`END`...), so the three `INSERT`s run in its single transaction:

```text
$ remige db:import cities.sql
Error: Import of cities.sql failed (statement 3): no such table: towns
```

Neither Rome nor Milan are saved: you fix the file and run it again, without cleaning anything.

`ROLLBACK`, `SAVEPOINT`, `RELEASE` and the other statements that close or split a transaction
can't be skipped without changing what the file means, so the file is **refused before running
anything**:

```text
$ remige db:import cities.sql
Error: cities.sql: 'ROLLBACK' can't be in a file to import: the file runs in a single transaction, which Remige opens and closes. Remove it (BEGIN and COMMIT are skipped).
```

The same holds for a folder (one transaction for all its files), for `schema:import --file` and
for `run_sql_file` in the seeders, which runs in the seeders' transaction.

## 4. `migrate --pretend --output`: migrations as SQL

`--pretend` shows the SQL of the migrations without running it; with `--output` it writes it to
a file **ready to run**: with parameters filled in, inside the transaction, with the rows that
record the migrations in the `migrations` table.

```text
$ remige migrate --pretend --output deploy.sql
SQL written: storage/exports/deploy.sql
```

```sql
-- remige: dialect=postgresql
-- remige migrate --pretend --output: 1 migration.

BEGIN;
CREATE TABLE IF NOT EXISTS migrations (migration VARCHAR(255) PRIMARY KEY, batch INTEGER NOT NULL);

-- 2026_12_12_090000_add_phone_to_users_table
ALTER TABLE "users" ADD COLUMN "phone" VARCHAR(30);
INSERT INTO migrations (migration, batch) VALUES ('2026_12_12_090000_add_phone_to_users_table', 3);

COMMIT;
```

This is useful when changes to the production database are run by someone else (a DBA), or go
through a review: you hand over the file, they run it with `psql`.

### For another database: `--dialect`

With `--dialect` the SQL is for another database, and contains **all** the migrations, as if on
an empty database: it is the install script.

```text
$ remige migrate --pretend --output install-postgresql.sql --dialect postgresql   # from SQLite
$ remige migrate --pretend --output install-sqlite.sql --dialect sqlite           # from PostgreSQL
$ remige migrate --pretend --dialect postgresql                                    # to the screen only
```

After running it (`remige db:import install-postgresql.sql` or `psql -f`), `migrate:status`
sees all the migrations as run, and later deploys continue with `remige migrate`.

Data migrations end up in the file too, with the values written for that database:

```python
db.insert("statuses", [{"name": "draft"}, {"name": "published", "final": True}])
```

```sql
INSERT INTO "statuses" ("name") VALUES ('draft');
INSERT INTO "statuses" ("name", "final") VALUES ('published', TRUE);
```

### Rollback as SQL

```text
$ remige migrate:rollback --pretend --output rollback.sql
$ remige migrate:rollback --step 2 --pretend --output rollback.sql
```

The file contains the `down()` methods from last to first and deletes the rows from the
`migrations` table. It must be run on the same database: there is no `--dialect` here.

What `--pretend` cannot see: data reads in a migration (`fetch_all`, ...) return empty results.
A migration that decides what to do based on the data may write different SQL from the real one
(see [Migrations](migrations.md#try-it-first---pretend)).

## 5. `schema:import`: from SQL to migrations

Do you have a database that already exists (an old project, a hand-written schema, a management
system) and want to switch to migrations? `schema:import` reads the tables and writes the
migration that creates them, with the schema builder.

```text
$ remige schema:import
Created: database/migrations/2026_12_10_164333_import_schema.py (tables: teams, users, posts, tags)
Recorded as already run: the tables are already there.

$ remige schema:import --table users --table posts --name create_blog_tables
$ remige schema:import --file legacy.sql --name create_legacy_tables
$ remige schema:import --file dump-mysql-converted.sql --dialect sqlite
```

The generated migration is ordinary code, to read and tidy up:

```python title="database/migrations/2026_12_11_090000_import_schema.py"
"""The tables teams, users, posts, tags: generated by `remige schema:import`."""

from decimal import Decimal

from remige.modules.database import Connection, Expression, Migration


class ImportSchema(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("teams") as table:
            table.id()
            table.string("name", 80).unique()
            table.big_integer("leader_id").nullable()

        with self.schema.create("users") as table:
            table.id()
            table.string("email", 120).unique()
            table.enum("status", ["active", "suspended"]).default("active")
            table.decimal("credit", 10, 3).default(Decimal("0"))
            table.boolean("admin").default(False)
            table.big_integer("team_id").nullable().references("teams").null_on_delete()
            table.datetime("last_seen").use_current()
            table.timestamps()

        with self.schema.create("posts") as table:
            table.id()
            table.big_integer("user_id").references("users").cascade_on_delete()
            table.string("title")
            table.integer("votes").default(0)
            table.string("slug").stored_as("lower(title)")
            table.index("title", name="posts_popular", where="votes > 10")
            table.index(Expression("lower(title)"), name="posts_title_lower")
            table.index(["title", "votes"])
            table.check("votes >= 0", "votes_positive")

        with self.schema.create("tags") as table:
            table.string("name", 40)
            table.big_integer("post_id").references("posts")
            table.primary(["name", "post_id"])

        with self.schema.table("teams") as table:
            table.foreign("leader_id").references("users")

    def down(self, db: Connection) -> None:
        with self.schema.table("teams") as table:
            table.drop_foreign("teams_leader_id_foreign")

        with self.schema.table("tags") as table:
            table.drop_if_exists()

        with self.schema.table("posts") as table:
            table.drop_if_exists()

        with self.schema.table("users") as table:
            table.drop_if_exists()

        with self.schema.table("teams") as table:
            table.drop_if_exists()
```

What it recognizes:

- types (`VARCHAR(120)` → `string("email", 120)`, `NUMERIC(10, 3)` → `decimal(...)`,
  `timestamp with time zone` → `datetime_tz(...)`, ...); anything it does not know becomes
  `table.custom("column", "TYPE")`;
- `id()` for an auto-incrementing integer primary key (identity or `serial` on PostgreSQL,
  `INTEGER PRIMARY KEY` on SQLite), `timestamps()` for `created_at`/`updated_at`;
- `enum` columns (the `<table>_<column>_check` constraint with the list of values);
- defaults: values (`.default(0)`, `.default("active")`), "now" (`.use_current()`) and
  expressions (`.default(Expression("..."))`);
- indexes (including partial ones, on expressions, with a method such as `hash` or `gin`),
  foreign keys with their actions, multi-column primary keys, `CHECK`, computed columns,
  collations, comments;
- order: each table after the ones it references. With circular references (`teams` ↔ `users`)
  the key that closes the circle is added at the end, and `down()` removes it first.

**From the database** (without `--file`): the tables already exist, so the migration is recorded
as **already run** and `migrate` does not try to recreate them. On a new database, instead,
`migrate` runs it and creates the tables. The migrations table is not imported.

**From a file** (`--file`): the database is not touched.

- SQL for SQLite (or without a header, with an SQLite database): the file is run in an
  **in-memory** database, read and thrown away.
- SQL for PostgreSQL, with a PostgreSQL database: the file is run in a **temporary schema**,
  inside a transaction rolled back at the end. Names in the file must not be prefixed with the
  schema (`users`, not `public.users`).
- The migration is **not** recorded as run: `migrate` will create the tables.
- As in `db:import`, the file's `BEGIN`/`COMMIT` are skipped and `ROLLBACK`, `SAVEPOINT` and
  the like are refused: a `COMMIT` in the file can't make the temporary schema stay.
- On SQLite `ATTACH`, `DETACH` and `VACUUM INTO` are refused: the file can't open or write other
  database files.

Still, read a file before importing it: on PostgreSQL it runs with **your connection's rights**,
and what the database does outside the transaction (for example `COPY ... TO` a server file)
is not rolled back.

The file can come from someone else, and so can its names. Whatever a table or column name
holds (quotes, `"""`, new lines), it goes into the migration as an escaped Python string
(`"a\"b"`), never as code: the migration creates a table with exactly that name, and opening or
running it runs nothing else. The same goes for `make:seeder --from-table` and for the
`-- name` comments of `db:export`, where a new line would otherwise end the comment.

## 6. Seeders and SQL

### A seeder with the rows of a table: `--from-table`

Have you filled a table by hand (statuses, categories, settings) and want every database to have
it the same? `make:seeder --from-table` writes a seeder with its rows:

```text
$ remige make:seeder StatusesSeeder --from-table statuses
Created: database/seeders/statuses_seeder.py

$ remige make:seeder CatalogSeeder --from-table categories --from-table products
```

```python title="database/seeders/statuses_seeder.py"
"""StatusesSeeder: the rows of statuses (`remige make:seeder --from-table`)."""

from remige.modules.database import Connection, Schema, Seeder


class StatusesSeeder(Seeder):
    def __init__(self, db: Connection, schema: Schema) -> None:
        self.db = db
        self.schema = schema

    def run(self) -> None:
        self.db.insert(
            "statuses",
            [
                {"id": 1, "name": "draft", "final": False},
                {"id": 2, "name": "published", "final": True},
            ],
        )
        self.schema.sync_auto_increment("statuses")
```

- The seeder is **Python**, not SQL: it works on every database and you edit it like any other.
- The values are the ones read: dates (`datetime.datetime(...)`), decimals (`Decimal("9.90")`),
  binaries, JSON. The required `import`s are already written.
- With several tables, the order follows the foreign keys.
- `sync_auto_increment` is there because the ids are written by hand: on PostgreSQL it realigns
  the counter, on SQLite it does nothing.

### Loading SQL files: `run_sql_file`

For lots of data you already have in SQL (municipalities, postcodes, an exported catalog), a
seeder can run a file, or **all the files in a folder** with a single line:

```python title="database/seeders/seeders.py"
class MunicipalitiesSeeder(Seeder):
    def run(self) -> None:
        self.run_sql_file("municipalities.sql")          # database/imports/municipalities.sql
        self.run_sql_file("sql/postcodes.sql")           # database/seeders/sql/postcodes.sql


class CatalogSeeder(Seeder):
    def run(self) -> None:
        self.run_sql_file("catalog")                     # all the .sql files in database/imports/catalog
```

With a folder the files run **in name order**: number them (`001_categories.sql`,
`002_products.sql`, ...) to decide the order, as `db:export --per-table` does. Subfolders are
not read.

<!-- test: translated -->
```
database/imports/catalog/
├── 001_categories.sql
├── 002_brands.sql
├── 003_products.sql        references categories and brands: after them
├── 004_prices.sql
└── 005_images.sql
```

- A relative path is looked up first in the seeders folder (`SEEDERS_PATH`), then in the
  imports folder (`database/imports`).
- The files run **in the seeders' transaction**: if another seeder then fails, their rows
  disappear too.
- If a file has the header of another database, the seeder stops before running anything, even
  the other files in the folder. For a file without a header you can declare it:
  `self.run_sql_file("municipalities.sql", dialect="postgresql")`.

You prepare such a file with `db:export --data-only`, and a folder with `--per-table`:

```text
$ remige db:export municipalities.sql --data-only --table municipalities   # storage/exports/municipalities.sql
$ cp storage/exports/municipalities.sql database/imports/                 # where run_sql_file looks for it
$ remige db:export catalog --per-table --data-only --table categories --table products
$ cp -r storage/exports/catalog database/imports/                         # self.run_sql_file("catalog")
```

## 7. Recipes

**From SQLite (development) to PostgreSQL (production), with the data.**

```text
$ remige db:export move.sql --dialect postgresql
$ DATABASE_URL=postgresql://app:secret@db/app remige db:import move.sql
$ DATABASE_URL=postgresql://app:secret@db/app remige migrate:status    # all run
```

**The install script for a customer who uses PostgreSQL**, without a PostgreSQL at hand:

```text
$ remige migrate --pretend --output install.sql --dialect postgresql
```

**A local copy of the production data** (on SQLite):

```text
$ DATABASE_URL=postgresql://... remige db:export prod-local.sql --dialect sqlite
$ rm -f database.sqlite3 && remige db:import prod-local.sql
```

**Only the data, on an already migrated database** (e.g. between two PostgreSQL databases with
the same migrations):

```text
$ remige migrate
$ remige db:import data.sql             # data.sql written with db:export --data-only
```

**A backup before a risky migration:**

```text
$ remige db:export backup-$(date +%F).sql && remige migrate --force
```

**Switching to migrations** on a project that did not have them:

```text
$ remige schema:import --name create_initial_tables
$ git add database/migrations && git commit -m "feat: migrations"
```

**The initial configuration as a seeder**, starting from the one you prepared by hand:

```text
$ remige make:seeder SettingsSeeder --from-table settings
```

(For data that must be loaded **only once** in each database, a
[data migration](migrations.md#3-data-in-migrations-first-run-configuration) is better.)

## 8. What carries over from one database to another, and what does not

Everything the schema builder can write carries over: the abstract types (`string`, `decimal`,
`datetime`, `json`, `uuid`, ...), defaults, `NULL`, primary and foreign keys with their actions,
indexes (including partial and expression indexes), `CHECK`, computed columns, `enum`.

Some things change shape, and are worth checking:

| From | To | What happens |
|---|---|---|
| PostgreSQL | SQLite | `JSONB` → `TEXT`, `UUID` → `CHAR(36)`, `INET` → `VARCHAR(45)`: SQLite does not have those types |
| SQLite | PostgreSQL | `TEXT` stays `TEXT`: SQLite does not distinguish JSON from text, so PostgreSQL gets `TEXT`, not `JSONB` |
| PostgreSQL | other | casts (`::text`, `::numeric`) are removed from `CHECK`, index and computed column expressions |
| any | other | **collations** do not carry over: they have different names on each database (`NOCASE` on SQLite, `C` on PostgreSQL) |
| any | other | `custom` types and hand-written expressions (functions of a single database) stay as they are: if the other database does not understand them, the import fails and says so |
| PostgreSQL | SQLite | full-text indexes (`to_tsvector`) and indexes with a method (`gin`, `hash`) do not exist on SQLite |

Not carried over: views, triggers, functions, standalone sequences, PostgreSQL types and
schemas, SQLite FTS5 virtual tables. For those there is `schema:dump` (same database) or
hand-written SQL.

## 9. From code

Everything the commands do can also be done from code: the commands are a thin layer on top of
these classes.

| Function | Async | What it does |
|---|---|---|
| `DataExporter(db, scheme, migrations_table="migrations")` | — | writes the schema and data of the `db` connection as SQL; `scheme` is its database (`Database.scheme`); with data only, `migrations_table` is skipped |
| `DataExporter.export(dialect=None, tables=None, schema=True, data=True)` | — | the lines of the SQL file, one at a time (big tables too), like `db:export`: `dialect` is the database to write for, `tables` limits the tables, `schema=False` gives only the data, `data=False` only the schema |
| `DataExporter.export_files(dialect=None, tables=None, schema=True, data=True)` | — | one file per table, like `db:export --per-table`: `(file name, lines)` pairs numbered in the order of the foreign keys, plus a last `<n>_foreign_keys.sql` where needed |
| `DataImporter(db, scheme)` | — | runs SQL files on the `db` connection, whose database is `scheme` |
| `DataImporter.run(sql, dialect=None, source="SQL")` | — | runs `sql` in one transaction, like `db:import`, and returns how many statements ran; if the file is for another database or a statement fails it raises `DataTransferError` and the database stays as it was; `source` is the name in the error messages |
| `DataImporter.run_scripts(scripts, dialect=None, name="SQL")` | — | runs several `(name, sql)` files, in order, in a single transaction, like `db:import` of a folder; it checks the database of every file before running anything |
| `SqlFiles(config)` | — | the folders of the SQL files, `IMPORTS_PATH` and `EXPORTS_PATH` |
| `SqlFiles.import_path_of(name)` | — | `name` inside `database/imports`, unless it is absolute or starts with `./` or `../` |
| `SqlFiles.export_path_of(name)` | — | `name` inside `storage/exports`, with the same rule |
| `SqlFiles.to_import(name)` | — | the files that `db:import [name]` runs, in order: with `None` the `.sql` files of the imports folder, with a folder its `.sql` files, with a file that file (it must end in `.sql`); `DataTransferError` if there is nothing to import |
| `SqlFiles.export_file(now=None, folder=False)` | — | the path of an export without a name, `storage/exports/export_<date>_<time>.sql`, or with `folder=True` the folder |
| `SqlFiles.write(file, lines, overwrite=False)` | — | writes the lines to `file` through a temporary file readable only by you, creating the folder: if something fails, no half-written file; an existing file is an error unless `overwrite=True` |
| `SqlFiles.write_folder(folder, files)` | — | writes the `(name, lines)` pairs to a new folder and returns the paths; `DataTransferError` if the folder already exists, and if something fails the folder isn't there |
| `split_statements(sql)` | — | the statements of an SQL file, without the final `;` and without empty ones; strings, comments, `$$` blocks and triggers are handled |
| `Migrator.pretend_migrate(dialect=None)` | — | the SQL that `migrate` would run, without running it: `[(migration, [sql])]`, like `migrate --pretend`; with `dialect` all the migrations, for another database |
| `Migrator.pretend_rollback(steps=None)` | — | the SQL that `migrate:rollback` would run, without running it |
| `Migrator.migrate_script(dialect=None)` | — | an SQL file that does what `migrate` would do, with the rows of the migrations table, like `migrate --pretend --output`; with `dialect` it creates everything from scratch for another database |
| `Migrator.rollback_script(steps=None)` | — | an SQL file that does what `migrate:rollback` would do |
| `Migrator.generate(name="import_schema", tables=None, file=None, dialect=None, now=None)` | — | writes a migration that creates tables that already exist, like `schema:import`, and returns `(migration file, tables, recorded as ran)`; with `file` the tables are read from an SQL file instead of the database |

A backup service, with its dependencies in the constructor:

```python title="app/services/backup.py"
from pathlib import Path

from remige import Config
from remige.modules.database import Connection, DataExporter, DataImporter, Database
from remige.modules.database import SqlFiles


class Backup:
    def __init__(self, db: Connection, database: Database, config: Config) -> None:
        self.db = db
        self.scheme = database.scheme
        self.files = SqlFiles(config)

    def save(self, target: str | None = None) -> Path:
        """Like `remige db:export [--dialect target]`: a new file in storage/exports."""
        file = self.files.export_file()
        self.files.write(file, DataExporter(self.db, self.scheme).export(dialect=target))
        return file

    def load(self, name: str | None = None) -> int:
        """Like `remige db:import [name]`: all or nothing (run_scripts commits or rolls back)."""
        scripts = [(f.name, f.read_text(encoding="utf-8")) for f in self.files.to_import(name)]
        return DataImporter(self.db, self.scheme).run_scripts(scripts)


with app.scope():
    backup = app.resolve(Backup)
    backup.save()                               # storage/exports/export_2026_12_11_153000.sql
    backup.save(target="postgresql")            # the same, for PostgreSQL
    backup.load()                               # all the .sql files in database/imports
    backup.load("customers.sql")                # only database/imports/customers.sql
```

One file per table, like `db:export --per-table`, and back again:

```python
with app.scope():
    db, scheme = app.resolve(Connection), app.resolve(Database).scheme
    files = SqlFiles(app.resolve(Config))
    folder = files.export_file(folder=True)              # storage/exports/export_<date>_<time>
    written = files.write_folder(folder, DataExporter(db, scheme).export_files(dialect="postgresql"))

    scripts = [(f.name, f.read_text(encoding="utf-8")) for f in written]
    DataImporter(db, scheme).run_scripts(scripts, name=folder.name)   # all or nothing
```

Only the rows of two tables, in memory, without files:

```python
with app.scope():
    exporter = DataExporter(app.resolve(Connection), app.resolve(Database).scheme)
    sql = "\n".join(exporter.export(tables=["statuses", "roles"], schema=False))
```

Migrations as SQL, and a migration from the tables that already exist:

```python
from remige.modules.database import Migrator

with app.scope():
    migrator = app.resolve(Migrator)
    for name, statements in migrator.pretend_migrate():      # like migrate --pretend
        print(name, *statements, sep="\n  ")
    sql = migrator.migrate_script(dialect="postgresql")      # like --pretend --output --dialect
    file, tables, recorded = migrator.generate("create_initial_tables", tables=["users"])
```

To read the structure of a table there is `schema.inspect("users")`, which returns a
`TableInfo` (columns, keys, indexes, constraints); `reflect(info, schema.dialect)` turns it into
the schema builder's `Table`. How it is built inside: [How the database module is built](../under-the-hood/database-internals.md).
