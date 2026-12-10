"""Esempio 03 — Web server con FastAPI.

Cosa mostra
-----------
Remige dentro un vero web server. FastAPI gestisce le richieste HTTP, Remige le
dipendenze: ``RemigeMiddleware`` apre uno scope per ogni richiesta, quindi ogni
richiesta riceve la propria connessione, chiusa alla fine della risposta.

    StatoService   un servizio che usa la connessione della richiesta
    Stato          il "ponte" tra FastAPI e Remige: dice a FastAPI di chiedere
                   lo StatoService al container di Remige

Prima installa le dipendenze dell'esempio (Remige non ne ha)::

    pip install fastapi uvicorn

Poi avvia il server (dalla radice del progetto)::

    uvicorn examples.03_fastapi:api --reload
    # oppure: python examples/03_fastapi.py

e apri http://127.0.0.1:8000/ : risponde ``{"tabelle": 0}``.
"""

from __future__ import annotations

import sqlite3
from typing import Annotated

from fastapi import Depends, FastAPI

from remige import Application, resolve
from remige.asgi import RemigeMiddleware

# --- 1. Il servizio -----------------------------------------------------------


class StatoService:
    """Riceve nel costruttore la connessione della richiesta corrente."""

    def __init__(self, db: sqlite3.Connection) -> None:
        self.db = db

    def tabelle(self) -> int:
        return int(self.db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0])


# --- 2. L'Application di Remige ----------------------------------------------

app = Application()

# Connessione SCOPED: una per richiesta HTTP.
# check_same_thread=False serve perché FastAPI esegue gli endpoint `def` in un thread separato,
# mentre Remige chiude la connessione alla fine della richiesta, nel thread principale.
app.scoped(sqlite3.Connection, lambda: sqlite3.connect(":memory:", check_same_thread=False))

# StatoService non va registrato: è una classe concreta, il container la costruisce da solo.

# --- 3. Il server FastAPI ----------------------------------------------------

api = FastAPI(title="Remige + FastAPI")

# Il middleware apre uno scope Remige per ogni richiesta e lo chiude alla fine della risposta.
api.add_middleware(RemigeMiddleware, application=app)

# Dipendenza FastAPI: "per questo parametro, chiedi StatoService al container di Remige".
# `resolve()` lo prende dallo scope che il middleware ha aperto per questa richiesta.
Stato = Annotated[StatoService, Depends(lambda: resolve(StatoService))]


@api.get("/")
def index(stato: Stato) -> dict[str, int]:
    return {"tabelle": stato.tabelle()}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(api)
