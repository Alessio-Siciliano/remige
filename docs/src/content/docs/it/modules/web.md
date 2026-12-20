---
title: "Integrazione web"
---

Remige non è un framework web: gestisce le **dipendenze**, e lascia richieste, routing e
risposte al framework che preferisci. Il ponte è `RemigeMiddleware`, che apre uno **scope per
ogni richiesta HTTP** (e per ogni connessione WebSocket). Funziona con qualsiasi framework
ASGI (FastAPI, Starlette, Litestar, ...) e non aggiunge dipendenze a Remige.

## Con FastAPI

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Un progetto nuovo, già con FastAPI</span>


`remige new shop --fastapi` crea un progetto con `main.py` già collegato a Remige e un
test per l'API: vedi [Creare un progetto](../getting-started/installation.md#con-fastapi).

</div>
</div>

Un'API completa, in un file:

```python title="main.py"
import sqlite3
from typing import Annotated

from fastapi import Depends, FastAPI

from remige import Application, resolve
from remige.asgi import RemigeMiddleware


class StatusService:
    """Riceve nel costruttore la connessione della richiesta corrente."""

    def __init__(self, db: sqlite3.Connection) -> None:
        self.db = db

    def tables(self) -> int:
        return int(self.db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0])


app = Application()
# una connessione per richiesta; check_same_thread=False perché FastAPI esegue
# gli endpoint `def` in un thread, e Remige la chiude a fine richiesta
app.scoped(sqlite3.Connection, lambda: sqlite3.connect("app.db", check_same_thread=False))

api = FastAPI(title="Remige + FastAPI")
api.add_middleware(RemigeMiddleware, application=app)  # (1)

Status = Annotated[StatusService, Depends(lambda: resolve(StatusService))]  # (2)


@api.get("/")
def index(status: Status) -> dict[str, int]:
    return {"tables": status.tables()}
```

1.  Uno scope Remige per ogni richiesta: aperto all'arrivo, chiuso a fine risposta (anche se
    l'endpoint solleva un'eccezione).
2.  Il ponte tra FastAPI e Remige: "per questo parametro, chiedi `StatusService` al container".
    `resolve()` lo prende dallo scope che il middleware ha aperto per **questa** richiesta.

```bash
pip install fastapi uvicorn
uvicorn main:api --reload
```

Apri `http://127.0.0.1:8000/`: risponde `{"tables": 0}`.

### Il comando `uvicorn`

| Parte | Cosa vuol dire |
|---|---|
| `uvicorn` | il server ASGI: Remige non è un server, uvicorn riceve le richieste HTTP e le passa a FastAPI (con `RemigeMiddleware` che apre uno scope per ogni richiesta) |
| `main:api` | "nel modulo `main` (`main.py`) prendi la variabile `api`": l'oggetto `FastAPI` costruito da `create_api(app)`, con la `app` di `bootstrap/app.py` (vedi [Come si usa Remige](../getting-started/how-it-works.md#unapi-web-mainpy-e-uvicorn)) |
| `--reload` | riavvia il server quando salvi un file: **solo per lo sviluppo** |
| (default) `127.0.0.1:8000` | raggiungibile solo dal tuo computer: apri <http://127.0.0.1:8000/> e `/docs` |

In sviluppo e in produzione:

```bash
# sviluppo
uvicorn main:api --reload

# produzione (Deploy, Docker)
uvicorn main:api --host 0.0.0.0 --port 8000 --workers 4
```

- **Niente `--reload` in produzione**: controlla i file sul disco e gira in un processo solo.
- **`--host 0.0.0.0`**: ascolta su tutte le interfacce di rete, così il server è raggiungibile da fuori il container o la macchina.
- **`--workers 4`**: avvia 4 processi, **ognuno con la sua `Application`**, quindi i singleton, `CACHE_DRIVER=memory` e il pool di connessioni sono per processo (vedi [Cache](cache.md) e [Deploy](../getting-started/deployment.md#il-server-web)).

### Un alias per ogni servizio

Il `Depends(lambda: resolve(...))` si scrive una volta, in un modulo di alias:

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

Così FastAPI gestisce l'endpoint, e Remige costruisce i servizi con tutte le loro dipendenze.

## Con Starlette (o un altro framework ASGI)

Il middleware è ASGI puro: si aggiunge come qualsiasi middleware, e nell'endpoint i servizi si
prendono con `resolve()`.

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

## Cosa fa il middleware

| Evento ASGI | Cosa fa Remige |
|---|---|
| `http`, `websocket` | la richiesta gira dentro `app.scope_async()`; a fine risposta le risorse `scoped` vengono chiuse, anche se l'endpoint solleva un'eccezione. Le righe del log della richiesta hanno il suo [`trace_id`](logging.md#seguire-un-lavoro-trace_id-e-span_id): continua quello dell'intestazione `traceparent`, se arriva |
| `lifespan` (spegnimento) | chiama `app.shutdown_async()`, che chiude gli `app_singleton` (pool, client HTTP, ...) |

Per gestire tu lo spegnimento: `RemigeMiddleware(..., shutdown_on_lifespan=False)`.

## Endpoint sincroni e thread

FastAPI esegue gli endpoint `def` in un threadpool. Il contesto, e quindi lo scope, viene
copiato nel thread: `resolve()` e `@transactional` funzionano. La connessione però può essere
chiusa da un thread diverso da quello che l'ha aperta: il driver SQLite di Remige usa già
`check_same_thread=False`, e con `sqlite3` diretto va passato a mano (come nell'esempio sopra).

## `async def` o `def`?

| Endpoint | Database | Perché |
|---|---|---|
| `async def` | `AsyncConnection` (`await db.fetch_all(...)`) | la query non blocca l'event loop |
| `def` | `Connection` | gira già in un thread: una query bloccante va bene |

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
<span class="title">Una `Connection` sincrona in un `async def`</span>


Funziona, ma mentre la query gira ferma **tutte** le richieste del processo. È l'errore da
evitare: negli endpoint `async def` usa `AsyncConnection`. Vedi
[Connessioni asincrone](../database/getting-started.md#connessioni-asincrone).

</div>
</div>

## Più processi

Un server con più worker (`uvicorn --workers 4`) avvia più processi, ognuno con la sua
`Application`: i singleton, la cache in memoria e il pool di connessioni sono **per processo**.
Vedi [Deploy](../getting-started/deployment.md#il-server-web).
