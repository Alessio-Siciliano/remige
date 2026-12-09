"""Web server FastAPI con Remige: uno scope isolato per ogni richiesta HTTP.

Richiede:  pip install fastapi uvicorn
Esegui con:  uvicorn examples.03_fastapi:api --reload   (dalla radice del progetto)
    oppure:  python examples/03_fastapi.py
"""

from __future__ import annotations

import sqlite3

from fastapi import FastAPI

from remige import Application, with_db
from remige.http import RemigeMiddleware

# --- Application Remige e servizi --------------------------------------------
app = Application()
# Una connessione per richiesta. check_same_thread=False: FastAPI esegue gli endpoint `def`
# in un threadpool e Remige la chiude a fine richiesta, anche da un altro thread.
app.register("db", lambda: sqlite3.connect(":memory:", check_same_thread=False), scope="scoped")


@with_db()
def conta_tabelle(db: sqlite3.Connection | None = None) -> int:
    assert db is not None  # iniettata da @with_db
    return int(db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0])


# --- Servizio FastAPI ---------------------------------------------------------
api = FastAPI(title="Remige + FastAPI")
api.add_middleware(RemigeMiddleware, application=app)


@api.get("/")
def index() -> dict[str, int]:
    # Il middleware ha già aperto lo scope: @with_db riceve la connessione di questa richiesta.
    return {"tabelle": conta_tabelle()}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(api)
