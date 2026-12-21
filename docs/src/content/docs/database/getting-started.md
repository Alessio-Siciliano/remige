---
title: "Connections and queries"
---

Remige's database module is for **SQL databases**: SQLite (bundled with Python), PostgreSQL
(with the `postgres` extra) and any database with a DB-API 2.0 (PEP 249) driver, the standard
followed by the Python drivers for MySQL, SQL Server and Oracle. NoSQL databases (MongoDB,
Redis, ...) have different interfaces and don't go through here.

## Enabling it

The module is **off** until you add `DatabaseProvider` to the application's providers. In a project
created with `remige new` the list is `ENABLED_PROVIDERS`, in `bootstrap/app.py`:

```python title="bootstrap/app.py"
from providers.app_provider import AppProvider
from remige import Application, DatabaseProvider

ENABLED_PROVIDERS = [
    DatabaseProvider,
    AppProvider,
]

app = Application(providers=ENABLED_PROVIDERS)
```

With `DatabaseProvider` you can ask for `Connection` (the request's connection),
`AsyncConnection`, `Database` and `Schema`, and `remige` gets the 13 database commands: the
migrations (`make:migration`, `migrate`...), `schema:dump`, `schema:import`, the seeders and
`db:export`/`db:import`. At startup it reads `DATABASE_URL` and checks that the driver is there.

Without it, a service asking for `Connection` stops with a message saying to add
`DatabaseProvider`, and `remige migrate` doesn't exist. With `remige new --sqlite` or
`remige new --postgres` the module is already on. `CACHE_DRIVER=database`, `QUEUE_DRIVER=database` and the scheduler's
`without_overlapping()` need it too.

## Configuration

A single setting is all it takes:

```ini title=".env"
DATABASE_URL=sqlite:///database.sqlite3
```

| Database | `DATABASE_URL` | Driver |
|---|---|---|
| SQLite, relative file | `sqlite:///database.sqlite3` | `sqlite3`, bundled |
| SQLite, absolute path | `sqlite:////var/lib/app/db.sqlite3` | |
| SQLite, in memory | `sqlite:///:memory:` | |
| PostgreSQL | `postgresql://user:password@host:5432/name` | psycopg 3: `pip install "remige[postgres]"` |

These settings are read by `DatabaseProvider`: without it, they don't count (see [Enabling it](#enabling-it)).

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">`sqlite:///:memory:`</span>


Every connection gets a **brand-new, empty** database: two requests don't see the same
data. Fine for tests, not for an application.

</div>
</div>

On SQLite Remige always enables **foreign keys** (`PRAGMA foreign_keys = ON`): a row pointing
to a row that doesn't exist fails with
[`ForeignKeyViolation`](#when-the-database-says-no), just like on PostgreSQL.

A SQLite **file** is also put in **WAL** mode (`PRAGMA journal_mode = WAL`): whoever reads
doesn't stop whoever writes. It matters as soon as two connections use the same file: the API
and the [worker](../modules/queues.md), or a service that reads and then puts a job in
the queue, which saves it with a connection of its own.

<!-- test: translated -->
```text
database.sqlite3       the data
database.sqlite3-wal   the latest changes, moved into the data file from time to time
database.sqlite3-shm   an index of the -wal file, shared by the connections
```

The three files go together: to copy the database by hand, stop the application first, or
use [`remige db:export`](import-export.md). The `.gitignore` of `remige new` already leaves
all three out of git.

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">Not on a network drive</span>


WAL needs the processes to share memory: it doesn't work on a file on a network file
system (NFS, SMB). Keep the SQLite file on a local disk; for an application on several
servers, use PostgreSQL.

</div>
</div>

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">Each connection sees the database as it was when it started reading</span>


After a read, a connection keeps seeing the data of that moment until its `commit()` or
`rollback()`, even if another connection writes in the meantime. A new request, or a new
[scope](../under-the-hood/scopes.md), starts from the latest data.

If that connection then writes, while another one has written or is writing, SQLite won't
let it write on old data. Remige ends the transaction, which has only read so nothing is
lost, and runs the write again in a new one, which waits its turn and sees the latest data:

```python
count = db.fetch_value("SELECT count(*) FROM subscribers")  # the data of this moment
# ... meanwhile the worker writes and commits ...
db.insert("reports", {"subscribers": count})  # works: it starts again from the latest data
db.commit()
```

PostgreSQL behaves the same way: what was read before the write may already be old
(`count` doesn't include the worker's row). When a decision must rest on the latest data,
let the database decide in one statement: a unique constraint, or
`UPDATE ... SET n = n + 1`.

</div>
</div>

## The connection

Ask for `Connection` in the constructor:

| Ask for | Scope | What it is |
|---|---|---|
| `Connection` | `scoped` | the request's connection, opened on first use and closed at the end |
| `AsyncConnection` | `scoped` | the same thing, with `await` ([below](#async-connections)) |
| `Database` | `app_singleton` | knows how to connect; holds no open connections |

```python title="app/repositories/user_repository.py"
from typing import Any

from remige import transactional
from remige.modules.database import Connection


class UserRepository:
    def __init__(self, db: Connection) -> None:
        self.db = db

    def all(self) -> list[dict[str, Any]]:
        return self.db.fetch_all("SELECT id, name FROM users")   # [{"id": 1, "name": "Ada"}, ...]

    @transactional(Connection)
    def create(self, name: str) -> None:
        self.db.execute("INSERT INTO users (name) VALUES (?)", (name,))
```

All the services in the same request get the **same** connection: a transaction opened by one
is visible to the others.

The whole API of the connection, in one table. Methods without a class are `Connection`'s;
the Async column has the method of `AsyncConnection` with the same job, to call with `await`
([below](#async-connections)).

| Function | Async | What it does |
|---|---|---|
| `Database(url, pool=None)` | — | knows how to open connections to `url`, and checks at once that the driver and its package are there (`ConfigError` otherwise). `DatabaseProvider` builds it from `DATABASE_URL`: create it yourself only in a script or a test. With `pool` the connections come from a pool |
| `PoolSettings(min_size=1, max_size=10, timeout=30.0)` | — | the size of the pool, for `Database(url, pool=...)`; the provider reads it from `DB_POOL_*` ([Connection pooling](#connection-pooling)) |
| `Database.connect()` | `Database.connect_async()` | a new `Connection`, or one borrowed from the pool. `connect_async` returns an `AsyncConnection` without `await`: it connects at the first `await`, and raises `ConfigError` if the database has no async driver |
| `Database.register_driver(scheme, driver, *, async_driver=None, requires=None, pool=None, async_pool=None, pool_requires=None, placeholder="?")` | — | adds a driver for the `scheme://...` URLs ([Other databases](#other-databases)) |
| `fetch_all(sql, params=(), *, into=None)` | `fetch_all` | every row, as a list of `{column: value}` dictionaries; with `into` every row becomes `into(**row)` |
| `fetch_one(sql, params=(), *, into=None)` | `fetch_one` | the first row (or `into(**row)`), or `None` |
| `fetch_value(sql, params=())` | `fetch_value` | the first value of the first row, or `None` |
| `table(name)` | `table` | a [query builder](query-builder.md) on the table; on `AsyncConnection` you `await` the end of the query, not `table` |
| `execute(sql, params=())` | `execute` | runs any statement and returns the driver's cursor |
| `insert(table, rows)` | `insert` | inserts one row (`{column: value}`) or a list of rows and returns how many |
| `update(table, values, where)` | `update` | updates the rows that match `where` and returns how many; an empty `where` is an error |
| `delete(table, where)` | `delete` | deletes the rows that match `where` and returns how many; an empty `where` is an error |
| `commit()` | `commit` | makes the changes permanent; a constraint checked at the end (`DEFERRABLE`) fails here |
| `rollback()` | `rollback` | discards the changes not yet committed |
| `raw` | `raw()` | the driver's own connection, for its own features; on `AsyncConnection` it's a method to `await`, which opens the connection if needed |
| `transactional(connection)` | — | decorator: `commit()` at the end of the method, `rollback()` and the exception re-raised on error. On an `async def` it awaits both ([Transactions](transactions.md)) |

A constraint violated by a row raises the same errors with every database (`execute`,
`insert`, `update`, `delete`, `commit`): see [When the database says no](#when-the-database-says-no).

## Reading

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Without writing SQL</span>


For everyday queries there is the [query builder](query-builder.md):
`db.table("users").where("active", True).order_by("name").get()`. It works alongside
everything below, even in the same service.

</div>
</div>

```python
users = db.fetch_all("SELECT id, name FROM users WHERE active = ?", (True,))
ada = db.fetch_one("SELECT * FROM users WHERE email = ?", ("ada@example.com",))
total = db.fetch_value("SELECT count(*) FROM users")
```

With `into=` rows become objects, `Class(**row)`: a dataclass, a Pydantic model, ... (see
[Rows as objects](query-builder.md#rows-as-objects)).

```python title="app/models/user.py"
@dataclass
class User:
    id: int
    name: str


users = db.fetch_all("SELECT id, name FROM users WHERE active = ?", (True,), into=User)  # list[User]
ada = db.fetch_one("SELECT id, name FROM users WHERE id = ?", (1,), into=User)           # User | None
```

## Writing

`execute(sql, params)` runs any statement. For the most common operations you don't even
need SQL: `insert`, `update` and `delete` use the right placeholder for the driver and return
the number of rows affected.

```python
db.insert("users", {"name": "Ada", "email": "ada@example.com"})          # one row
db.insert("users", [{"name": "Alan"}, {"name": "Grace", "admin": True}])  # several rows
db.update("users", {"admin": True}, {"id": 3})                          # ... WHERE id = 3
db.update("orders", {"status": "cancelled"}, {"id": [4, 5, 6]})         # ... WHERE id IN (4, 5, 6)
db.delete("sessions", {"expires_at": None})                              # ... WHERE expires_at IS NULL
```

| Value in the `where` | Becomes |
|---|---|
| a value | `column = ?` |
| `None` | `column IS NULL` |
| a list | `column IN (...)` |
| several keys | joined with `AND` |

`insert` and `update` write every key of the dictionary: with data from outside (a form, a
JSON request) pick the columns, or the sender can set any of them (`admin`). See
[Only the columns you choose](query-builder.md#writing).

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">No tables emptied by mistake</span>


`update` and `delete` always require a condition: with an empty `where` they raise an
error. To really empty a table: `db.execute("DELETE FROM sessions")`.

</div>
</div>

Changes become permanent with `commit()` (or with [`@transactional`](transactions.md)).
`rollback()` discards them; the driver's original connection is in `db.raw`.

## When the database says no

A row that breaks a constraint (an email that's already there, a reference to a row that
doesn't exist, a required column left empty) fails with **the same error on every database**:
Remige translates the driver's exception, so the same `except` works on SQLite and on
PostgreSQL.

| Error | When |
|---|---|
| `UniqueViolation` | the value is already in a unique column, or in the primary key |
| `ForeignKeyViolation` | a reference to a row that doesn't exist, or a row deleted while others still point to it |
| `NotNullViolation` | a required column left empty |
| `IntegrityError` | the parent of all three; on its own, any other constraint (a `CHECK`, for example) |

<!-- test: run and compare -->
```python
from remige.modules.database import Database, UniqueViolation

db = Database("sqlite:///:memory:").connect()
db.execute("CREATE TABLE subscribers (id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE)")
db.insert("subscribers", {"email": "ada@example.com"})

try:
    db.insert("subscribers", {"email": "ada@example.com"})
except UniqueViolation as error:
    print(error.table, error.columns)
    print(error)
```

```text
subscribers ('email',)
Duplicate value in subscribers.email.
```

The error says **where**, as far as the database tells:

| Attribute | SQLite | PostgreSQL |
|---|---|---|
| `table` | for unique and required columns | always |
| `columns` | for unique and required columns | for unique, required and foreign keys |
| `constraint` | only for a named `CHECK` | always |

When the database doesn't say something, the attribute is `None` (`columns` is empty).

- The message never contains **the values**: an email doesn't end up in the logs because of
  an error. The driver's exception isn't chained to it either (`raise ... from None`):
  PostgreSQL's has them (`DETAIL: Key (email)=(ada@example.com) already exists.`), and a
  traceback would print it in the log, in the failed jobs and in an error tracker.
- A constraint checked at the end of the transaction (`DEFERRABLE` on PostgreSQL) fails on
  `commit()`, with the same errors.
- A **value** the column's type refuses (text in a number, a date that doesn't exist, a text
  too long) is a `DataError` on PostgreSQL, whose message would contain the value too. Remige
  keeps the database's message and replaces what is between quotes with `"…"`; `sqlstate` says
  which case it is (`22P02` not valid for the type, `22001` too long, `22003` out of range).
  SQLite doesn't refuse values for their type, unless the table is `STRICT`: then the error is
  `sqlite3`'s own, which names the column and not the value (`cannot store TEXT value in
  INTEGER column subscribers.age`). On PostgreSQL:

  ```text
  DataError: Invalid input syntax for type integer: "…".
  ```
- Every other error (a syntax error, a missing table, a dropped connection) stays the
  driver's own.

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Try, don't check first</span>


To refuse a duplicate email, don't look for it before inserting: between your `SELECT`
and your `INSERT` another request can insert the same email. Let the `UNIQUE` constraint
decide, and catch `UniqueViolation`: the database checks it atomically.

</div>
</div>

## Parameter placeholders

SQL reaches the driver as is, so the placeholders are the driver's own:

<div class="tabset">
<div class="tablist" role="tablist">
<button role="tab" id="tg1-t0" aria-selected="true" aria-controls="tg1-p0">SQLite</button>
<button role="tab" id="tg1-t1" aria-selected="false" aria-controls="tg1-p1" tabindex="-1">PostgreSQL</button>
</div>
<div role="tabpanel" id="tg1-p0" aria-labelledby="tg1-t0">


```python
db.execute("INSERT INTO users (name) VALUES (?)", (name,))
```

</div>
<div role="tabpanel" id="tg1-p1" aria-labelledby="tg1-t1" hidden>


```python
db.execute("INSERT INTO users (name) VALUES (%s)", (name,))
```

</div>
</div>

`insert`, `update` and `delete` pick them on their own: code that uses them runs on both.

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">Never put values inside the SQL</span>


Always pass values as parameters, never with f-strings: `f"... WHERE name = '{name}'"` is
an SQL injection.

</div>
</div>

### Quotes: 'values' and "columns"

In SQL the two kinds of quotes mean different things, and mixing them up is a common mistake:

| You write | SQL reads it as | Example |
|---|---|---|
| `'ada'`, single quotes | a **value**: the text *ada* | `WHERE name = 'ada'` |
| `"name"`, double quotes | the **name** of a column or a table | `SELECT "name" FROM "users"` |
| `name`, no quotes | a name, too | `SELECT name FROM users` |

Double quotes are needed only for names that SQL would otherwise misread: a reserved word
(`"order"`), capital letters you want to keep (`"firstName"`) or a space (`"first name"`). The
query builder (`table()`, `insert`, `update`, `delete`) puts them around every name for you.

So `WHERE name = "ada"` doesn't mean "the name is *ada*": it means "the column `name` is equal
to the column `ada`", and since there's no column `ada`, the database stops with an error:

<!-- test: run -->
```python
from remige.modules.database import Database

db = Database("sqlite:///:memory:").connect()
db.execute("CREATE TABLE users (name TEXT)")
db.execute("INSERT INTO users (name) VALUES ('ada')")

print(db.fetch_value("SELECT name FROM users WHERE name = 'ada'"))  # single quotes: the text ada
print(db.fetch_value("SELECT name FROM users WHERE name = ?", ("ada",)))  # better: the value as a parameter
try:
    db.fetch_value('SELECT name FROM users WHERE name = "ada"')  # double quotes: the column "ada", which doesn't exist
except Exception as error:
    print(error)
```

```text
ada
ada
no such column: "ada" - should this be a string literal in single-quotes?
```

SQLite's own message suggests the fix. Versions of SQLite older than those bundled with
recent Python releases write only `no such column: ada`.

A value that comes from a user always goes in a parameter (`?`), never between quotes inside
the SQL: see the box above.

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">SQLite on its own guesses: Remige doesn't let it</span>


Left alone, SQLite reads a double-quoted name that isn't a column as a text: `"ada"` becomes
`'ada'`. It looks helpful, but the guess depends on the columns that exist at that moment:

- the same `CHECK (name <> "admin")` refuses the name *admin* in a table without an `admin`
  column, and in a table with one it silently compares two columns instead;
- with a mistyped or unknown column, `where("nosuchcol", "nosuchcol")` would compare a text
  with itself and match **every row**: an `update` or a `delete` would change the whole table.

Remige turns the guess off on every SQLite connection, so the rules in the table always hold,
exactly as on PostgreSQL. This also applies to the files of `db:import` and
`schema:import --file`: a text between double quotes stops them with `no such column`, and
the fix is to write it between single quotes.

</div>
</div>

## Async connections

In `async def` endpoints use **`AsyncConnection`**: the same methods as `Connection`, with
`await`, so the query doesn't block the event loop (and with it, the other requests).

```python title="app/repositories/user_repository.py"
from typing import Any

from remige.modules.database import AsyncConnection


class UserRepository:
    def __init__(self, db: AsyncConnection) -> None:
        self.db = db

    async def all(self) -> list[dict[str, Any]]:
        return await self.db.fetch_all("SELECT id, name FROM users")

    async def create(self, name: str) -> None:
        await self.db.insert("users", {"name": name})
        await self.db.commit()
```

- The connection opens on the first `await` and closes at the end of the scope
  (`scope_async`).
- PostgreSQL uses psycopg's async driver; SQLite runs `sqlite3` in a thread.
- Rule of thumb: `async def` endpoint → `AsyncConnection`; `def` endpoint → `Connection`.

## Connection pooling

Without a pool every request opens a connection and closes it at the end. With PostgreSQL
over the network, opening one is costly (connection, authentication, TLS): with a **pool** the
application keeps a few connections open and **lends** them to requests, which hand them back
at the end.

```ini title=".env"
DB_POOL=true
DB_POOL_MIN=1        # connections always kept open
DB_POOL_MAX=10       # the maximum: beyond it, requests wait for a free connection
DB_POOL_TIMEOUT=30   # seconds to wait, then an error
```

Your code doesn't change: ask for `Connection` or `AsyncConnection` as always.

- It uses `psycopg_pool`, already in the `remige[postgres]` extra: it checks each connection
  before lending it (discarding dead ones, for example after a server restart) and renews them
  every hour.
- At the end of a request Remige **rolls back** before returning the connection: uncommitted
  changes don't leak into the next request.
- The pool opens on the first request and closes with the application (`app.shutdown()`, or
  `await app.shutdown_async()` for the async one; with `RemigeMiddleware` it's automatic).
- Each process holds at most `DB_POOL_MAX` connections: with 4 workers and `DB_POOL_MAX=10`
  that's 40, to compare with PostgreSQL's `max_connections` (100 by default).
- SQLite has no pool: opening a local file costs next to nothing. `DB_POOL=true` with SQLite
  stops startup with a clear error.

## Other databases

For a database without a bundled driver, all you need is a function that takes the URL and
returns a DB-API connection, registered in a provider's `register()`:

```python title="providers/mysql_provider.py"
from urllib.parse import urlsplit

import pymysql

from remige import ServiceProvider
from remige.modules.database import Database


def connect_mysql(url: str) -> pymysql.Connection:
    parts = urlsplit(url)
    return pymysql.connect(
        host=parts.hostname,
        user=parts.username,
        password=parts.password,
        database=parts.path.lstrip("/"),
    )


class MysqlProvider(ServiceProvider):
    def register(self) -> None:
        Database.register_driver(
            "mysql",                                   # DATABASE_URL=mysql://...
            connect_mysql,
            requires=("pymysql", "pip install pymysql"),  # checked at startup
        )
```

`register_driver` also accepts `async_driver=`, `pool=`, `async_pool=`, `pool_requires=` and
`placeholder=` (the placeholder for `insert`/`update`/`delete`). To also get the schema
builder, migrations and import/export on that database you need a dialect: see
[Adding a database](../under-the-hood/new-database.md).

## What's next

<div class="cards">
<article class="card">

<p>**[Query builder](query-builder.md)**: queries in Python, without writing SQL.</p>



</article>
<article class="card">

<p>**[Transactions](transactions.md)**: commit and rollback with `@transactional`.</p>



</article>
<article class="card">

<p>**[Schema builder](schema.md)**: tables and columns in Python.</p>



</article>
<article class="card">

<p>**[Migrations](migrations.md)**: the schema, versioned alongside your code.</p>



</article>
<article class="card">

<p>**[Seeders](seeding.md)**: initial and test data.</p>



</article>
</div>
