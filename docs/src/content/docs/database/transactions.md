---
title: "Transactions"
---

Remige dependencies are declared in the constructor. `@transactional` is the only decorator
because it does something different: it adds **behavior** around the method, namely commit and
rollback.

```python title="app/services/account.py"
from remige import transactional
from remige.modules.database import Connection


class AccountService:
    def __init__(self, db: Connection) -> None:
        self.db = db

    @transactional(Connection)
    def transfer(self, source: int, target: int, amount: int) -> None:
        self.db.execute("UPDATE accounts SET balance = balance - ? WHERE id = ?", (amount, source))
        self.db.execute("UPDATE accounts SET balance = balance + ? WHERE id = ?", (amount, target))
        # automatic commit; on exception -> rollback and re-raise
```

- `commit()` when the method finishes;
- `rollback()` + re-raising the exception on error;
- the two methods are called only if the connection has them, so `@transactional` also works with
  a connection of your own (`sqlite3`, `psycopg`, SQLAlchemy's `Session`, ...).

| Function | Async | What it does |
|---|---|---|
| `transactional(connection)` | — | decorates a method: `commit()` at the end, `rollback()` and the exception re-raised on error. `connection` is the class the connection is registered with (`Connection`, `AsyncConnection` or your own). On an `async def` method it awaits `commit` and `rollback` |

## The connection must be `scoped`

`@transactional(Connection)` takes the connection from the active scope. For it to be the
**same** one the service received in its constructor, it must be registered as `scoped`.
`DatabaseProvider` already registers `Connection` and `AsyncConnection` that way. With a
connection of your own, you register it:

```python
app.scoped(MyConnection, make_connection)
```

With a different scope it raises `ScopeMismatchError`; outside a scope, `NoActiveScopeError`.

## Nested transactions

If a `@transactional` method calls another one on the same connection, the inner one joins
the outer transaction: the commit happens **only once**, at the end of the outermost
method.

```python
@transactional(Connection)
def close_month(self) -> None:
    self.transfer(1, 2, 100)   # no commit here
    self.transfer(2, 3, 50)    # nor here
# a single commit at the end of close_month
```

If the inner method raises an exception and the outer one lets it propagate, the rollback
undoes everything. If instead the outer one catches it and carries on, its commit also includes
the changes the inner method had made up to that point.

## After the commit: jobs and events

Some actions inside a transaction wait for the commit, so that nobody sees data that might still
be undone:

- a job put on the queue with `queue.push(...)` ([Queues](../modules/queues.md#2-pushing-a-job));
- a listener with `after_commit = True` ([Events](../modules/events.md#5-after-the-commit-after_commit)).

They run after the commit of the outermost method, in the order they were asked for. With a
rollback they are thrown away: no email for an order that doesn't exist. Outside a transaction
they run at once.

## Async drivers

With `AsyncConnection` (and other async drivers: asyncpg, SQLAlchemy's `AsyncSession`,
aiosqlite, ...) `commit`/`rollback` are coroutines: decorate an `async def` method and Remige
awaits them.

```python
@transactional(AsyncConnection)
async def save(self, name: str) -> None:
    await self.db.execute("INSERT INTO users(name) VALUES (?)", (name,))
```

On a `def` method with an async connection, `@transactional` raises `AsyncResourceError` **before**
running it: an explicit error is better than a silently lost commit. The same happens if, after
the commit of a `def` method, a listener with `async def handle` is waiting: the method must be
`async def`.

> **Roadmap.** Today the transaction is bounded by the method. A request-level *Unit of Work*
> will move commit/rollback to the scope boundary: see the [CHANGELOG](../project/changelog.md).
