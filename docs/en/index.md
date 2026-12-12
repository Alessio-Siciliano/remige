---
template: home.html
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

<div class="grid cards" markdown>

-   :material-feather:{ .lg .middle } **Lightweight, zero dependencies**

    ---

    Just the Python standard library. Drivers (PostgreSQL, ...) are optional extras.

-   :material-code-tags-check:{ .lg .middle } **Real types**

    ---

    `app.resolve(UserService)` returns a `UserService`: no string keys, and mypy checks
    everything.

-   :material-shield-lock-outline:{ .lg .middle } **Per-request isolation**

    ---

    `scoped` state lives in a `contextvar`: async tasks and threads never step on each other's toes.

    [:octicons-arrow-right-24: Scopes and isolation](architecture/scopes.md)

-   :material-alert-decagram-outline:{ .lg .middle } **Errors, not bugs**

    ---

    Circular dependencies, singletons capturing a connection, missing settings: Remige stops
    at startup, with a clear message.

-   :material-battery-charging-high:{ .lg .middle } **Batteries included**

    ---

    Database with migrations and seeders, mail, storage, zip, cache and logging, configured
    from `.env` and swappable.

    [:octicons-arrow-right-24: Built-in modules](digging-deeper/modules.md)

-   :material-lightning-bolt-outline:{ .lg .middle } **Async-ready**

    ---

    Async connections, `async def` commands, and a middleware for FastAPI, Starlette and any
    ASGI framework.

    [:octicons-arrow-right-24: Web integration](basics/web.md)

</div>

## How it works

Three ideas, and you already understand Remige.

<div class="rm-steps" markdown>

### Dependencies live in the constructor

A service states what it needs through its parameter types. No decorators, no registration
for concrete classes.

```python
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
app.singleton(Mailer, SmtpMailer)           # one per application
app.transient(Validator)                    # a new one every time the service is requested
```

</div>

## Everything an application needs

<div class="grid cards" markdown>

-   :material-database-outline:{ .lg .middle } **Database**

    ---

    `Connection` for SQLite and PostgreSQL, queries returning dictionaries,
    `insert`/`update`/`delete` without SQL, async connections and pooling.

    [:octicons-arrow-right-24: Connections and queries](database/getting-started.md)

-   :material-table-cog:{ .lg .middle } **Schema builder and migrations**

    ---

    Tables, columns and indexes in Python, with the right SQL for each database. Versioned
    migrations, rollbacks, `--pretend`.

    [:octicons-arrow-right-24: Migrations](database/migrations.md)

-   :material-sprout-outline:{ .lg .middle } **Seeders and data**

    ---

    Initial and test data, SQL import and export, even from one database to another.

    [:octicons-arrow-right-24: Import and export](database/import-export.md)

-   :material-console:{ .lg .middle } **Console**

    ---

    `remige migrate`, `remige db:seed`, ... and your own commands, as classes with their
    dependencies in the constructor.

    [:octicons-arrow-right-24: Console](basics/console.md)

-   :material-email-fast-outline:{ .lg .middle } **Mail, storage, cache, logging**

    ---

    Interfaces with ready-made implementations and fakes for tests, picked from your settings.

    [:octicons-arrow-right-24: Digging deeper](digging-deeper/modules.md)

-   :material-test-tube:{ .lg .middle } **Testing**

    ---

    `app.override()` swaps a service for a fake within a block, then puts the real one back.

    [:octicons-arrow-right-24: Testing an application](testing/index.md)

</div>

## A taste

=== "Service"

    ```python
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

=== "Migration"

    ```python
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

=== "FastAPI endpoint"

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

=== "Terminal"

    ```text
    $ remige make:migration create_accounts_table
    Creata: database/migrations/2026_12_11_090000_create_accounts_table.py
    $ remige migrate --seed
    Eseguita: 2026_12_11_090000_create_accounts_table
    Seeder eseguito: DatabaseSeeder
    ```

<div class="rm-cta" markdown>

## Ready for takeoff?

In five minutes you'll have an application with a database, migrations and a command of your own.

[Install Remige](getting-started/installation.md){ .md-button .md-button--primary }
[Read the architecture](architecture/lifecycle.md){ .md-button }

</div>
