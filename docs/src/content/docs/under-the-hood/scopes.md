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

### A complete example: a restaurant

The three lifetimes side by side, in a restaurant. The oven (`Oven`) and the cash register
(`CashRegister`) serve the whole restaurant all day: `singleton`. Every customer has a bill
(`Bill`), shared by the waiter (`Waiter`) and the cook (`Cook`) at that table and closed when the
customer leaves: `scoped`. Everyone takes a new napkin (`Napkin`): `transient`. Each customer is
a scope: in an application, a request, a command or a job.

<!-- test: run and compare -->
```python title="example.py"
from remige import Application, Config

PRICES = {"pizza": 8, "beer": 5, "cover charge": 2}


class Oven:
    def __init__(self, gas_code: str) -> None:
        print(f"    [oven lit with code {gas_code}]")

    def bake(self, dish: str) -> str:
        return f"baked {dish}"


class CashRegister:
    def __init__(self) -> None:
        print("    [cash register opened]")
        self.takings = 0

    def take(self, euros: int) -> None:
        self.takings += euros


class Bill:
    def __init__(self, register: CashRegister) -> None:
        print("    [bill opened]")
        self.register = register
        self.items: list[str] = []

    def add(self, item: str) -> None:
        self.items.append(item)

    def close(self) -> None:  # Remige calls it at the end of the scope
        total = sum(PRICES[item] for item in self.items)
        self.register.take(total)
        print(f"    [bill closed: {self.items} = {total} euros, into the register]")


class Napkin:
    taken = 0  # how many, in the whole day

    def __init__(self) -> None:
        Napkin.taken += 1
        self.number = Napkin.taken
        print(f"    [napkin #{self.number}]")


class Waiter:
    def __init__(self, bill: Bill, napkin: Napkin) -> None:
        self.bill = bill
        self.napkin = napkin

    def order(self, dish: str) -> None:
        self.bill.add(dish)

    def serve(self, dish: str) -> None:
        print(f"    the waiter serves the {dish} with napkin #{self.napkin.number}")


class Cook:
    def __init__(self, oven: Oven, bill: Bill, napkin: Napkin) -> None:
        self.oven = oven
        self.bill = bill
        self.napkin = napkin

    def prepare(self, dish: str) -> str:
        print(f"    the cook wipes their hands with napkin #{self.napkin.number}")
        self.bill.add("cover charge")
        return self.oven.bake(dish)


# the instructions: once, at startup (in a project, in a provider's register())
app = Application(config=Config({"OVEN_GAS_CODE": "1234"}))
app.singleton(Oven, lambda: Oven(gas_code=app.config.require("OVEN_GAS_CODE")))
app.singleton(CashRegister)
app.scoped(Bill)
# Napkin, Waiter and Cook: no line, so they are transient (a new one every time)

# the day: every customer is a scope (in a project: a request, a command, a job)
orders = {"Ada": ["pizza"], "Bob": ["pizza", "beer"]}
for customer, dishes in orders.items():
    print(f"{customer} arrives")
    with app.scope():
        waiter = app.resolve(Waiter)
        cook = app.resolve(Cook)
        for dish in dishes:
            waiter.order(dish)
        waiter.serve(cook.prepare("pizza"))
        print("    same bill?", waiter.bill is cook.bill)
        print("    same napkin?", waiter.napkin is cook.napkin)
    print(f"{customer} leaves\n")

register = app.resolve(CashRegister)
print(f"End of the day: {register.takings} euros in the register, {Napkin.taken} napkins")
```

```text
Ada arrives
    [cash register opened]
    [bill opened]
    [napkin #1]
    [oven lit with code 1234]
    [napkin #2]
    the cook wipes their hands with napkin #2
    the waiter serves the baked pizza with napkin #1
    same bill? True
    same napkin? False
    [bill closed: ['pizza', 'cover charge'] = 10 euros, into the register]
Ada leaves

Bob arrives
    [bill opened]
    [napkin #3]
    [napkin #4]
    the cook wipes their hands with napkin #4
    the waiter serves the baked pizza with napkin #3
    same bill? True
    same napkin? False
    [bill closed: ['pizza', 'beer', 'cover charge'] = 15 euros, into the register]
Bob leaves

End of the day: 25 euros in the register, 4 napkins
```

What the output shows:

| Class | Registration | How many in the day |
|---|---|---|
| `Oven`, `CashRegister` | `app.singleton(...)` | one each, shared by everyone |
| `Bill` | `app.scoped(Bill)` | one per customer, shared at their table |
| `Napkin`, `Waiter`, `Cook` | none: `transient` by default | a new one every time one is needed |

- **`singleton`**: the oven and the register are created once, the first time a class needs
  them, not when `app.singleton` runs. Bob pays into the same register as Ada: at the end of the
  day it holds 25 euros. `Oven` needs a registration anyway: it asks for a `str`, which Remige
  can't make up.
- **`scoped`**: the waiter and the cook of the same customer get the same bill
  (`same bill? True`), and Bob's starts empty. When the `with` block ends, Remige calls
  `close()` on it, even if something went wrong.
- **`transient`**: nothing to register, it is what happens to every class without a line.
  Every class that asks for a napkin gets its own:
  #1 for the waiter, #2 for the cook (`same napkin? False`).

`Bill` lives shorter than `CashRegister` and receives it: that is allowed. The opposite, a
register that keeps a bill, would hand Ada's bill to every customer after her: Remige stops it
with [`ScopeMismatchError`](#scope-errors).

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
