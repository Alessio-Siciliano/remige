---
title: "Service container"
---

The container knows **how to build** every service of the application and **how long it should
live**. In Remige you barely see it: services declare their dependencies in the constructor, and
the container finds them on its own.

## The problem: building objects by hand

Suppose `SignUp` saves a user in the database and sends a welcome email. It needs two collaborators
(`UserRepository` and `Mailer`), and `UserRepository` in turn needs a database `Connection`.
Without a container, every place that calls `SignUp` must build the whole chain by hand:

```python
db = open_connection()
users = UserRepository(db)
mailer = Mailer(SmtpTransport(...))
sign_up = SignUp(users, mailer)
sign_up.register("ada@example.com")
```

If `UserRepository` later asks for a `Cache` too, every place that builds `UserRepository` has to
be updated. With Remige, each class simply states what it needs in `__init__`, and you ask the
application for the top-level class:

```python
with app.scope():
    app.resolve(SignUp).register("ada@example.com")
```

<!-- test: translated -->
```text
app.resolve(SignUp)
 ├── SignUp.__init__ asks for users: UserRepository, mailer: Mailer
 │    ├── UserRepository.__init__ asks for db: Connection  ──► from DatabaseProvider
 │    └── Mailer                                           ──► from MailProvider
 └── returns SignUp(users, mailer)
```

| Term | Plain meaning |
|---|---|
| **service** | any class that does a piece of work in your app (`SignUp`, `UserRepository`, `Mailer`, `Connection`) |
| **container** | the part of `Application` that builds services and passes each one what its `__init__` asked for |
| **resolve** (`app.resolve(X)`) | ask the container for an instance of `X`, already wired with all its dependencies |
| **autowiring** | reading the type annotations of `__init__` to build dependencies automatically, with no registration |
| **register** (`app.singleton(...)`, `app.scoped(...)`) | tell the container how to build something it cannot guess on its own (an interface, a database connection) or how long it should live |

## Autowiring

A service declares what it needs with the **types** of its constructor parameters:

```python title="app/services/sign_up.py"
class SignUp:
    def __init__(self, users: UserRepository, mailer: Mailer) -> None:
        self.users = users
        self.mailer = mailer
```

`app.resolve(SignUp)` reads the signature, resolves `UserRepository` and `Mailer` (and their
dependencies, recursively) and builds the service. The return type is exactly `SignUp`: mypy
and your editor know it, with no string keys and no casts.

<!-- test: run -->
```python title="example.py"
from remige import Application


class Clock:
    def now(self) -> str:
        return "12:00"


class Greeting:
    def __init__(self, clock: Clock) -> None:
        self.clock = clock

    def text(self) -> str:
        return f"It's {self.clock.now()}, hello!"


app = Application()
print(app.resolve(Greeting).text())   # It's 12:00, hello!
```

No registration: `Greeting` and `Clock` are **concrete classes**, and the container builds them
on its own.

### The rules

| Constructor parameter | What it receives |
|---|---|
| a registered type | the instance, according to its scope |
| an unregistered type, with a default | the default |
| an unregistered concrete class, without a default | a new instance, built on the fly as `transient` |
| an unregistered abstract class, `Protocol` or built-in type (`str`, `int`, ...), without a default | error: `ServiceNotRegisteredError` |
| `X \| None` without a default, with `X` not resolvable | `None` |
| no type annotation | the default; without a default, `UnresolvableDependencyError` |
| `*args` and `**kwargs` | ignored |

The constructor can also ask for `Application`, `Container`, `Config` and `ConsoleApp`.

The container reads a class's constructor only the first time it builds it, then remembers
what it found: from then on, autowiring is as fast as resolving a registered service. So
register a class when you need another scope or another implementation, never for speed.

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">Module-level classes</span>


Annotation types are looked up in the class's module. A class defined inside a function
cannot be found: define your services at module level.

</div>
</div>

## Registering services

Concrete classes do not need to be registered. You register a service when you need to say
**how** it is built or **how long** it should live:

```python
app.transient(Validator)                                   # new every time the service is requested
app.scoped(DbConnection, open_connection)                  # one per scope, with a factory
app.singleton(Payments, CardPayments)                      # interface -> implementation
app.instance(Config, config)                               # a ready-made object

app.register(Validator, factory=None, scope="transient")   # the general form
```

- The **key** is always a class: concrete, abstract or a `Protocol`.
- The **factory** can be a class (which must extend the key) or a function.
- The methods return the `Application`, so they can be chained:
  `app.scoped(A).singleton(B)`.
- An unknown scope in `register()` raises `InvalidScopeError`.

How long each service lives (`transient`, `scoped`, `app_singleton`) is explained in
[Scopes and isolation](scopes.md).

### Interfaces and implementations

The code asks for the **interface**, the registration picks the **implementation**:

```python title="app/services.py"
from abc import ABC, abstractmethod


class Payments(ABC):
    @abstractmethod
    def charge(self, customer: str, amount: int) -> str: ...


class StripePayments(Payments):
    def charge(self, customer: str, amount: int) -> str:
        ...


class Checkout:
    def __init__(self, payments: Payments) -> None:   # doesn't know which implementation it gets
        self.payments = payments


app.singleton(Payments, StripePayments)
```

To switch provider you change one line in the service provider, and in tests you swap it for a
fake ([Testing an application](../getting-started/testing.md)).

### Factories

When a service is not built through its constructor (a connection, a client with parameters
taken from the configuration), you register a **function**. Its annotated parameters are
resolved by the container, just like a constructor's:

```python
def make_client(config: Config) -> HttpClient:
    return HttpClient(base_url=config.require("API_URL"), timeout=10)


app.singleton(HttpClient, make_client)
```

### Ready-made objects

`app.instance(Type, obj)` registers an object you created, as an `app_singleton`. Remige does
not close it at shutdown: it belongs to whoever created it.

## Resolving services

| Where | How |
|---|---|
| in a service, command, seeder | in the constructor (recommended) |
| in startup code, scripts, tests | `app.resolve(Type)` |
| in a function without a constructor (an endpoint) | `resolve(Type)`, from the active scope |

```python
from remige import resolve

with app.scope():
    app.resolve(SignUp).register("ada@example.com")    # from the application
    resolve(SignUp).register("alan@example.com")       # from the active scope
```

## Errors

Remige prefers to stop with a clear message rather than leave a hidden bug:

| Error | When |
|---|---|
| `ServiceNotRegisteredError` | you ask for an interface, a `Protocol` or a built-in type that was never registered |
| `UnresolvableDependencyError` | a parameter with no type and no default, or with a type that cannot be built |
| `CircularDependencyError` | `A` asks for `B` which asks for `A`; the message shows the chain |
| `ScopeMismatchError` | a service depends on one that lives shorter than it does ([details](scopes.md#scope-errors)) |
| `NoActiveScopeError` | you ask for a `scoped` service outside a scope |
| `InvalidScopeError` | `register()` with a scope that does not exist |

They all extend `RemigeError`.
