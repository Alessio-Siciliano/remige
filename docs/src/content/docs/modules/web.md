---
title: "Web integration"
---

Remige is not a web framework: it manages **dependencies**, and leaves requests, routing and
responses to the framework you prefer. The bridge is `RemigeMiddleware`, which opens a **scope
for every HTTP request** (and for every WebSocket connection). It works with any ASGI framework
(FastAPI, Starlette, Litestar, ...) and adds no dependencies to Remige.

## With FastAPI

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">A new project, already with FastAPI</span>


`remige new shop --fastapi` creates a project with `main.py` already connected to Remige
and a test for the API: see [Creating a project](../getting-started/installation.md#with-fastapi).

</div>
</div>

A complete API, in one file:

```python title="main.py"
import sqlite3
from typing import Annotated

from fastapi import Depends, FastAPI

from remige import Application, resolve
from remige.asgi import RemigeMiddleware


class StatusService:
    """Receives the current request's connection in its constructor."""

    def __init__(self, db: sqlite3.Connection) -> None:
        self.db = db

    def tables(self) -> int:
        return int(self.db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0])


app = Application()
# one connection per request; check_same_thread=False because FastAPI runs
# `def` endpoints in a thread, and Remige closes it at the end of the request
app.scoped(sqlite3.Connection, lambda: sqlite3.connect("app.db", check_same_thread=False))

api = FastAPI(title="Remige + FastAPI")
api.add_middleware(RemigeMiddleware, application=app)  # (1)

Status = Annotated[StatusService, Depends(lambda: resolve(StatusService))]  # (2)


@api.get("/")
def index(status: Status) -> dict[str, int]:
    return {"tables": status.tables()}
```

1.  One Remige scope per request: opened when it arrives, closed when the response ends (even if
    the endpoint raises an exception).
2.  The bridge between FastAPI and Remige: "for this parameter, ask the container for
    `StatusService`". `resolve()` takes it from the scope the middleware opened for **this**
    request.

```bash
pip install fastapi uvicorn
uvicorn main:api --reload
```

Open `http://127.0.0.1:8000/`: it answers `{"tables": 0}`.

### The `uvicorn` command

| Part | What it means |
|---|---|
| `uvicorn` | the ASGI server: Remige isn't a server, uvicorn receives the HTTP requests and passes them to FastAPI (with `RemigeMiddleware` opening a scope per request) |
| `main:api` | "in the module `main` (`main.py`) take the variable `api`": the `FastAPI` object made by `create_api(app)`, with the `app` of `bootstrap/app.py` (see [How Remige is used](../getting-started/how-it-works.md#a-web-api-mainpy-and-uvicorn)) |
| `--reload` | restarts the server when you save a file: **development only** |
| (default) `127.0.0.1:8000` | only reachable from your machine: open <http://127.0.0.1:8000/> and `/docs` |

In development and in production:

```bash
# development
uvicorn main:api --reload

# production (Deployment, Docker)
uvicorn main:api --host 0.0.0.0 --port 8000 --workers 4
```

- **No `--reload` in production**: it watches files on disk and runs a single process.
- **`--host 0.0.0.0`**: listens on every network interface so the server is reachable from outside the container or machine.
- **`--workers 4`**: starts 4 processes, **each with its own `Application`**, so singletons, `CACHE_DRIVER=memory` and the database pool are per process (see [Cache](cache.md) and [Deployment](../getting-started/deployment.md#the-web-server)).

### One alias per service

The `Depends(lambda: resolve(...))` is written once, in an alias module:

```python title="app/deps.py"
from typing import Annotated

from fastapi import Depends
from remige import resolve

Catalog = Annotated[CatalogService, Depends(lambda: resolve(CatalogService))]
Orders = Annotated[OrderService, Depends(lambda: resolve(OrderService))]
```

```python
@api.post("/orders")
def create_order(orders: Orders, catalog: Catalog) -> dict[str, int]:
    ...
```

This way FastAPI handles the endpoint, and Remige builds the services with all their
dependencies.

## With Starlette (or another ASGI framework)

The middleware is pure ASGI: you add it like any other middleware, and in the endpoint you get
services with `resolve()`.

```python
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from remige import resolve
from remige.asgi import RemigeMiddleware


async def products(request: Request) -> JSONResponse:
    catalog = resolve(CatalogService)
    return JSONResponse(await catalog.all())


web = Starlette(
    routes=[Route("/products", products)],
    middleware=[Middleware(RemigeMiddleware, application=app)],
)
```

## What the middleware does

| ASGI event | What Remige does |
|---|---|
| `http`, `websocket` | the request runs inside `app.scope_async()`; when the response ends the `scoped` resources are closed, even if the endpoint raises an exception. The request's log lines have its [`trace_id`](logging.md#following-a-piece-of-work-trace_id-and-span_id): it continues the one of the `traceparent` header, if it arrives |
| `lifespan` (shutdown) | calls `app.shutdown_async()`, which closes the `app_singleton`s (pools, HTTP clients, ...) |

To handle shutdown yourself: `RemigeMiddleware(..., shutdown_on_lifespan=False)`.

## Sync endpoints and threads

FastAPI runs `def` endpoints in a threadpool. The context, and therefore the scope, is copied
into the thread: `resolve()` and `@transactional` work. The connection, however, may be closed
by a different thread from the one that opened it: Remige's SQLite driver already uses
`check_same_thread=False`, while with plain `sqlite3` you have to pass it yourself (as in the
example above).

## `async def` or `def`?

| Endpoint | Database | Why |
|---|---|---|
| `async def` | `AsyncConnection` (`await db.fetch_all(...)`) | the query does not block the event loop |
| `def` | `Connection` | it already runs in a thread: a blocking query is fine |

```python title="app/services/catalog.py"
from remige.modules.database import AsyncConnection


class CatalogService:
    def __init__(self, db: AsyncConnection) -> None:
        self.db = db

    async def all(self) -> list[dict[str, object]]:
        return await self.db.fetch_all("SELECT name, price FROM products")
```

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">A sync `Connection` in an `async def`</span>


It works, but while the query runs it stalls **every** request in the process. This is the
mistake to avoid: in `async def` endpoints use `AsyncConnection`. See
[Async connections](../database/getting-started.md#async-connections).

</div>
</div>

## Multiple processes

A server with several workers (`uvicorn --workers 4`) starts several processes, each with its
own `Application`: singletons, the in-memory cache and the connection pool are **per process**.
See [Deployment](../getting-started/deployment.md#the-web-server).
