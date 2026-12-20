---
title: "Scopes and isolation"
---

Every service has a **scope**: how long its instance lives, and who shares it. It is the most
important decision when you register a service, and the guarantee Remige is built on: two
concurrent requests never share state.

## Why scopes exist

Picture a web server handling two requests at the same instant — one from Ada and one from Bob:

- If both requests shared **one global database connection**, a `ROLLBACK` when Bob's request
  fails would undo the `INSERT` that Ada's request just ran.
- Conversely, if every class inside Ada's request opened **its own separate connection**
  (`UserRepository` opens one, `OrderRepository` opens another), a transaction in Ada's request
  could not commit or roll back both together.

What you need is **one connection per request**: shared by every service working on Ada's
request, invisible to Bob's request, and closed automatically as soon as Ada's request finishes.
In Remige, that boundary — one HTTP request, one CLI command, one queue job — is called a
**scope** (`with app.scope():`).

## The three scopes

| Scope | Registration | How long it lives | Use it for |
|---|---|---|---|
| `transient` | `app.transient(...)` | a new instance on every resolution | validators, DTOs, stateless objects |
| `scoped` | `app.scoped(...)` | one per scope (request, task, command) | database connections, sessions, the current user |
| `app_singleton` | `app.singleton(...)` | one per `Application` | HTTP clients, loggers, caches, configuration |

Unregistered concrete classes are `transient`.

```python
app.transient(OrderValidator)                 # every service gets a new one
app.scoped(Connection, open_connection)       # everyone in the same request gets the same one
app.singleton(HttpClient, make_client)        # one for the whole application
```

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">`app_singleton`, not a global singleton</span>


An `app_singleton` is unique **per `Application`**, not per process: two applications in the
same process (for example in two tests) have different instances.

</div>
</div>

### How to choose

- Does the service hold **request-bound state** (a connection, a transaction, the user)? →
  `scoped`.
- Is it **expensive to create** and safe to share across requests (an HTTP client, a pool)? →
  `app_singleton`.
- Otherwise → `transient` (or no registration at all).

## Scope errors

**`ScopeMismatchError`**: a service depends, even indirectly, on one that lives **shorter** than
it does. The classic case is an `app_singleton` that receives a `scoped` connection: it would
keep it alive after the first request and share it with all the others. It is a well-known bug
of dependency injection containers, and Remige blocks it:

```python title="app/services/user_cache.py"
class UserCache:                         # registered as app_singleton
    def __init__(self, db: Connection) -> None:   # Connection is scoped
        self.db = db


app.singleton(UserCache)
app.resolve(UserCache)
# ScopeMismatchError: 'UserCache' is app_singleton but depends on 'Connection', which is scoped:
# it would keep it alive past the end of the request. Register 'UserCache' as scoped.
```

The fix: make the service `scoped`, or pass the connection to its methods instead of its
constructor.

**`NoActiveScopeError`**: you ask for a `scoped` service (or call a
[`@transactional`](../database/transactions.md) method) outside a scope. Open a scope with
`with app.scope():`; on the web `RemigeMiddleware` opens it, in commands the console does.

## Isolation: why `contextvars`

A global singleton shares state across all requests: two async tasks or two threads would end up
on the same connection, with *race conditions* and data leaking from one request to another.

Remige puts the **active scope** in a `ContextVar`. Python copies the context into every async
task, and `ContextVar`s are already separate across threads: so each request sees only its own
scope and its own `scoped` instances, even when requests interleave.

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">The key point</span>


The `Container` is shared, but `scoped` state **does not live in the container**: it lives
in the `Scope` the `contextvar` points to. This separation is what makes isolation real.

</div>
</div>

### Seeing it in action

Two "requests" run **concurrently** on the same event loop and share the same `Application`.
Each gets its own connection, and finds it again after the `await`, even though the other
request has moved on in the meantime:

<!-- test: run and compare -->
```python title="example.py"
import asyncio
import itertools

from remige import Application, resolve

numbers = itertools.count(1)


class DbConnection:
    """A fake connection: it has a number, and close() prints it."""

    def __init__(self) -> None:
        self.number = next(numbers)

    def close(self) -> None:  # Remige calls it at the end of the scope
        print(f"    closed connection #{self.number}")


class Request:
    def __init__(self, db: DbConnection) -> None:
        self.db = db

    async def handle(self, name: str) -> None:
        print(f"[{name}] start, connection #{self.db.number}")
        await asyncio.sleep(0.05)  # meanwhile the event loop runs the other request
        same = resolve(DbConnection)  # from THIS request's scope
        print(f"[{name}] end, connection #{same.number} (same: {same is self.db})")


app = Application()
app.scoped(DbConnection)


async def request(name: str) -> None:
    async with app.scope_async():  # one scope per request
        await app.resolve(Request).handle(name)


async def main() -> None:
    await asyncio.gather(request("REQ-1"), request("REQ-2"))


asyncio.run(main())
```

```text
[REQ-1] start, connection #1
[REQ-2] start, connection #2
[REQ-1] end, connection #1 (same: True)
    closed connection #1
[REQ-2] end, connection #2 (same: True)
    closed connection #2
```

The two requests interleave, but each keeps its own connection, closed at the end of its scope.
This guarantee is covered by a dedicated test on every code change.

### Threads

The same holds for threads: a scope opened in a thread is visible only there. Frameworks that run
`def` endpoints in a threadpool (like FastAPI) copy the context into the thread, so `resolve()`
and `@transactional` see the request's scope. See
[Web integration](../modules/web.md#sync-endpoints-and-threads).

## Opening a scope by hand

On the web and in the console scopes open on their own. In a script, a worker or a test you open
it yourself:

```python
with app.scope():                     # sync code
    app.resolve(Billing).close_month()

async with app.scope_async():         # async code, with async closing
    await app.resolve(Notifications).send_all()
```

One scope per **unit of work**: a queue message, a job, a file to import. This way every unit
has its own connection and its own transactions.
