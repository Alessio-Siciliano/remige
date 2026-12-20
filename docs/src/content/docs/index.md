---
template: splash
title: Remige
head_title: Light as a feather, strong as a wing
hide:
  - navigation
  - toc
eyebrow: Python framework · 3.12+
hero_title: Light as a feather, strong as a wing.
hero_tagline: Remige is a modular Python framework. Services declare their dependencies in the constructor, the container builds them by reading the types, and every request lives in its own isolated scope. Database, migrations, mail, cache and CLI come built in.
primary_label: Get started
primary_link: getting-started/installation/
secondary_label: Your first project
secondary_link: getting-started/first-project/
install_hint: No dependencies. For PostgreSQL pip install "remige[postgres]"
---

## Why Remige

*Remiges* are the flight feathers of a bird's wing: the ones that push it into the air. Remige
aims to be just that for your application: no boilerplate, only what you need to take off.

<div class="cards">
<article class="card">

<h3>Lightweight, zero dependencies</h3>

Just the Python standard library. Drivers (PostgreSQL, ...) are optional extras.

</article>
<article class="card">

<h3>Real types</h3>

`app.resolve(UserService)` returns a `UserService`: no string keys, and mypy checks
everything.

</article>
<article class="card">

<h3>Per-request isolation</h3>

`scoped` state lives in a `contextvar`: async tasks and threads never step on each other's toes.

[→ Scopes and isolation](under-the-hood/scopes.md)

</article>
<article class="card">

<h3>Errors, not bugs</h3>

Circular dependencies, singletons capturing a connection, missing settings: Remige stops
at startup, with a clear message.

</article>
<article class="card">

<h3>Batteries included</h3>

Database with migrations and seeders, mail, storage, cache and logging, configured
from `.env` and swappable.

[→ Included modules](modules/index.md)

</article>
<article class="card">

<h3>Async-ready</h3>

Async connections, `async def` commands, and a middleware for FastAPI, Starlette and any
ASGI framework.

[→ Web integration](modules/web.md)

</article>
</div>

## How it works

Three ideas, and you already understand Remige.

<div class="rm-steps">

### Dependencies live in the constructor

A service states what it needs through its parameter types. No decorators, no registration
for concrete classes.

```python title="app/services/registration.py"
class Registration:
    def __init__(self, users: UserRepository, mailer: Mailer) -> None:
        self.users = users
        self.mailer = mailer
```

### The container builds the whole graph

`resolve()` reads the types, creates the dependencies (and their dependencies) and wires them
together for you.

```python
app = Application(providers=[DatabaseProvider, MailProvider])

with app.scope():                                   # one "request"
    app.resolve(Registration).register("ada@example.com")
```

### Every request has its own scope

Inside a scope everyone gets the same connection. When the scope ends Remige closes it, even
if something went wrong.

```python
app.scoped(Connection, open_connection)     # one per request, closed at the end
app.singleton(Payments, CardPayments)       # one per application
app.transient(Validator)                    # a new one every time the service is requested
```

</div>

## Everything an application needs

<div class="cards">
<article class="card">

<h3>Database</h3>

`Connection` for SQLite and PostgreSQL, queries returning dictionaries,
`insert`/`update`/`delete` without SQL, async connections and pooling.

[→ Connections and queries](database/getting-started.md)

</article>
<article class="card">

<h3>Schema builder and migrations</h3>

Tables, columns and indexes in Python, with the right SQL for each database. Versioned
migrations, rollbacks, `--pretend`.

[→ Migrations](database/migrations.md)

</article>
<article class="card">

<h3>Seeders and data</h3>

Initial and test data, SQL import and export, even from one database to another.

[→ Import and export](database/import-export.md)

</article>
<article class="card">

<h3>Console</h3>

`remige migrate`, `remige db:seed`, ... and your own commands, as classes with their
dependencies in the constructor.

[→ Console](modules/console.md)

</article>
<article class="card">

<h3>Mail, storage, cache, logging</h3>

Interfaces with ready-made implementations and fakes for tests, picked from your settings.

[→ Digging deeper](modules/index.md)

</article>
<article class="card">

<h3>Testing</h3>

`app.override()` swaps a service for a fake within a block, then puts the real one back.

[→ Testing an application](getting-started/testing.md)

</article>
</div>

## A taste

<div class="tabset">
<div class="tablist" role="tablist">
<button role="tab" id="tg1-t0" aria-selected="true" aria-controls="tg1-p0">Service</button>
<button role="tab" id="tg1-t1" aria-selected="false" aria-controls="tg1-p1" tabindex="-1">Migration</button>
<button role="tab" id="tg1-t2" aria-selected="false" aria-controls="tg1-p2" tabindex="-1">FastAPI endpoint</button>
<button role="tab" id="tg1-t3" aria-selected="false" aria-controls="tg1-p3" tabindex="-1">Terminal</button>
</div>
<div role="tabpanel" id="tg1-p0" aria-labelledby="tg1-t0">


```python title="app/services/account.py"
from remige import transactional
from remige.modules.database import Connection


class AccountService:
    def __init__(self, db: Connection) -> None:
        self.db = db

    @transactional(Connection)        # commit at the end, rollback on failure
    def transfer(self, source: int, target: int, amount: int) -> None:
        self.db.execute("UPDATE accounts SET balance = balance - ? WHERE id = ?", (amount, source))
        self.db.execute("UPDATE accounts SET balance = balance + ? WHERE id = ?", (amount, target))
```

</div>
<div role="tabpanel" id="tg1-p1" aria-labelledby="tg1-t1" hidden>


```python title="database/migrations/2026_12_11_090000_create_accounts_table.py"
from remige.modules.database import Connection, Migration


class CreateAccountsTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("accounts") as table:
            table.id()
            table.string("owner")
            table.integer("balance").default(0)
            table.timestamps()

    def down(self, db: Connection) -> None:
        with self.schema.table("accounts") as table:
            table.drop()
```

</div>
<div role="tabpanel" id="tg1-p2" aria-labelledby="tg1-t2" hidden>


```python
from typing import Annotated

from fastapi import Depends, FastAPI
from remige import resolve
from remige.asgi import RemigeMiddleware

api = FastAPI()
api.add_middleware(RemigeMiddleware, application=app)   # one scope per request

Accounts = Annotated[AccountService, Depends(lambda: resolve(AccountService))]


@api.post("/transfers")
def transfer(accounts: Accounts) -> dict[str, str]:
    accounts.transfer(1, 2, 100)
    return {"status": "done"}
```

</div>
<div role="tabpanel" id="tg1-p3" aria-labelledby="tg1-t3" hidden>


```text
$ remige make:migration create_accounts_table
Created: database/migrations/2026_12_11_090000_create_accounts_table.py
$ remige migrate --seed
Migrated: 2026_12_11_090000_create_accounts_table
Seeded: DatabaseSeeder
```

</div>
</div>

<div class="rm-cta">

## Ready for takeoff?

In five minutes you'll have an application with a database, migrations and a command of your own.

[Install Remige](getting-started/installation.md)
[Read the architecture](under-the-hood/lifecycle.md)

</div>
