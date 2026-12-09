# Integrazione web (ASGI)

`RemigeMiddleware` apre uno **scope Remige per ogni richiesta HTTP** (e per ogni connessione
WebSocket). Funziona con qualsiasi framework ASGI (FastAPI, Starlette, Litestar, ...) e non
aggiunge dipendenze a Remige.

```python
from fastapi import FastAPI
from remige import Application, with_db
from remige.http import RemigeMiddleware

app = Application()
app.register("db", crea_connessione, scope="scoped")

api = FastAPI()
api.add_middleware(RemigeMiddleware, application=app)

@api.get("/utenti")
def utenti():
    return lista_utenti()      # un servizio con @with_db: riceve la connessione della richiesta
```

## Cosa fa

- **`http` / `websocket`**: la richiesta gira dentro `app.scope_async()`. A fine risposta le
  risorse `scoped` vengono chiuse, anche se l'endpoint solleva un'eccezione.
- **`lifespan`**: allo spegnimento del server chiama `app.shutdown()`, che chiude gli
  `app_singleton`. Per gestirlo da te: `RemigeMiddleware(..., shutdown_on_lifespan=False)`.

## Endpoint sincroni e thread

FastAPI esegue gli endpoint `def` in un threadpool: il contesto (e quindi lo scope) viene copiato
nel thread, quindi `@inject` e `@with_db` funzionano. La connessione però può essere chiusa da un
thread diverso da quello che l'ha creata: con `sqlite3` usa `check_same_thread=False`.

Esempio completo: [`examples/03_fastapi.py`](../examples/03_fastapi.py).
