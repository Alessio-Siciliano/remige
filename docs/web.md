# Integrazione web (ASGI)

`RemigeMiddleware` apre uno **scope Remige per ogni richiesta HTTP** (e per ogni connessione
WebSocket). Funziona con qualsiasi framework ASGI (FastAPI, Starlette, Litestar, ...) e non
aggiunge dipendenze a Remige.

```python
from typing import Annotated

from fastapi import Depends, FastAPI
from remige import Application, resolve
from remige.asgi import RemigeMiddleware

app = Application(providers=[DatabaseProvider])

api = FastAPI()
api.add_middleware(RemigeMiddleware, application=app)

Utenti = Annotated[UserService, Depends(lambda: resolve(UserService))]

@api.get("/utenti")
def utenti(service: Utenti) -> list[str]:
    return service.nomi()      # UserService riceve la connessione di questa richiesta
```

`resolve(Tipo)` prende il servizio dallo scope aperto dal middleware: in questo modo FastAPI
gestisce l'endpoint e Remige le dipendenze.

## Cosa fa

- **`http` / `websocket`**: la richiesta gira dentro `app.scope_async()`. A fine risposta le
  risorse `scoped` vengono chiuse, anche se l'endpoint solleva un'eccezione.
- **`lifespan`**: allo spegnimento del server chiama `app.shutdown_async()`, che chiude gli
  `app_singleton`. Per gestirlo da te: `RemigeMiddleware(..., shutdown_on_lifespan=False)`.

## Endpoint sincroni e thread

FastAPI esegue gli endpoint `def` in un threadpool: il contesto (e quindi lo scope) viene copiato
nel thread, quindi `resolve()` e `@transactional` funzionano. La connessione però può essere chiusa da un
thread diverso da quello che l'ha creata: il driver SQLite incluso usa già `check_same_thread=False`.

## `async def` o `def`?

| Endpoint | Database | Perché |
|---|---|---|
| `async def` | `AsyncConnection` (`await db.fetch_all(...)`) | la query non blocca l'event loop |
| `def` | `Connection` | gira già in un thread, la query bloccante va bene |

Una `Connection` sincrona dentro un `async def` funziona, ma ferma **tutte** le richieste finché
la query non finisce: è l'errore da evitare. Vedi
[Connessioni asincrone](moduli.md#connessioni-asincrone).

Esempio completo: [`examples/03_fastapi.py`](../examples/03_fastapi.py).
