---
title: "Lifecycle"
---

A tool is easier to use when you know how it works. This page shows Remige's three pieces and
what happens from the moment the application starts to the end of a request.

In short, the life of a Remige process has **three moments**:

1. **Startup (once)**: `Application(...)` reads `.env` and runs every provider's `register()` and
   `boot()`, preparing the container and checking settings before any work begins.
2. **Each unit of work (many times)**: every HTTP request, CLI command or queue job opens its own
   isolated **scope** (`with app.scope():`), resolves the services it needs, and closes its
   per-request resources (such as the database connection) when the work ends.
3. **Shutdown (once)**: when the process stops, `app.shutdown()` closes the long-lived
   application singletons (such as connection pools).

![Remige's architecture](../../assets/images/architecture.svg)

## The three pieces

**`Application`**
:   The starting point. It owns a `Container`, loads the `ServiceProvider`s, runs the console and
    opens scopes. It is a plain object, not a global singleton: you can have more than one in the
    same process, isolated from each other (handy in tests).

**`Container`**
:   Registers services **by class** and builds them by reading the constructors' types
    ([autowiring](container.md#autowiring)). It only holds state that is safe to share: the
    registrations, which do not change after startup, and the `app_singleton` instances.

**`Scope`**
:   An execution context: an HTTP request, a task, a command. It holds the `scoped` instances
    (the database connection, the current user, ...) and closes them when the context ends.

## 1. Startup

```python
app = Application(providers=[DatabaseProvider, ShopProvider])
```

1. Reads the settings (`.env` and environment variables) into a [`Config`](../getting-started/configuration.md).
2. Calls `register()` on **every** provider: they register their services in the container,
   without creating them yet.
3. Calls `boot()` on **every** provider: now every service is available, and providers can use
   them (add commands, check settings).

A wrong setting stops here, with a `ConfigError`. See
[Service providers](providers.md).

## 2. A request

Every unit of work runs in a scope:

![The lifecycle of a scope](../../assets/images/scope-lifecycle.svg)

```python
with app.scope():                          # 1. opens the scope and makes it active
    db = app.resolve(Connection)           # 2. creates the connection (one per scope)
    service = app.resolve(UserService)     # 3. receives the same connection
# 4. on exit: close() on the scoped resources, then the scope is no longer active
```

Who opens the scope:

| Where | Who opens the scope |
|---|---|
| HTTP request | `RemigeMiddleware`, one per request ([Web integration](../modules/web.md)) |
| `remige` command | the console, one per command ([Commands](../modules/console.md)) |
| script, worker, test | you, with `with app.scope():` or `async with app.scope_async():` |

For a single function there are shortcuts:

```python
app.run_in_context(function, *args)               # sync
await app.run_in_context_async(coroutine, *args)  # async
```

### Where there is no constructor

A function endpoint or a script has no constructor in which to ask for services:
`resolve(Type)` takes them from the **active scope**.

```python
from remige import resolve


def count_users() -> int:
    return resolve(UserService).count()
```

## 3. The end of the scope

- `scoped` resources that have a `close()` method are closed, **in reverse order** of creation.
  A closing error is written to the log (logger `remige`) but does not stop the other closes.
- The scope is closed even if the code inside the `with` raises an exception.

### Async closing

Resources of async drivers (`redis.asyncio`, async database drivers, ...) are closed with
`await`. `app.scope_async()` awaits `aclose()` (preferred) or `close()` if it is a coroutine.
The sync scope cannot await them: it writes a warning and leaves the resource open, so with
async resources always use `scope_async()`.

## 4. Shutdown

`app_singleton`s (HTTP clients, connection pools, ...) outlive scopes and are closed together
with the application:

```python
app.shutdown()               # sync
await app.shutdown_async()   # with async resources
```

- With `RemigeMiddleware` shutdown is automatic, when the server stops.
- Objects registered with `app.instance(...)` are not closed: they belong to whoever created them.

## Summary

| Moment | What happens | Typical errors |
|---|---|---|
| `Application(...)` | providers' `register()` and `boot()`, settings check | `ConfigError` |
| `with app.scope():` | the scope becomes active in the current context | |
| `app.resolve(X)` | `X` and its dependencies are built | `ServiceNotRegisteredError`, `CircularDependencyError`, `ScopeMismatchError`, `NoActiveScopeError` |
| end of the scope | `close()` on the `scoped` resources, in reverse order | written to the log |
| `app.shutdown()` | `close()` on the `app_singleton`s | |

The errors are explained in [Service container](container.md#errors) and
[Scopes and isolation](scopes.md#scope-errors).
