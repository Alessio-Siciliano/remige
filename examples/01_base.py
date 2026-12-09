"""Esempio base di Remige: registrazione servizi, scope e decoratori.

Esegui con:  python examples/01_base.py
(dalla radice del progetto, con `src` nel PYTHONPATH oppure Remige installato).
"""

from __future__ import annotations

import sqlite3

from remige import Application, inject, with_db

app = Application()

# --- Registrazione dei servizi -------------------------------------------------
# db: una connessione nuova per ogni richiesta/contesto (scope "scoped").
app.register("db", lambda: sqlite3.connect(":memory:"), scope="scoped")
# config: un'unica istanza per tutta l'applicazione (scope "app_singleton").
app.register("config", lambda: {"app_name": "Esempio Remige"}, scope="app_singleton")


@with_db()
def crea_utente(nome: str, db: sqlite3.Connection | None = None) -> None:
    assert db is not None  # iniettata da @with_db
    cur = db.cursor()
    cur.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT)")
    cur.execute("INSERT INTO users (name) VALUES (?)", (nome,))
    print(f"[DB] Utente '{nome}' inserito (connessione scoped id={id(db)}).")


@inject("config")
def stampa_banner(config: dict[str, str] | None = None) -> None:
    assert config is not None  # iniettato da @inject
    print(f"== {config['app_name']} ==")


if __name__ == "__main__":
    app.run_in_context(stampa_banner)

    print("\n--- Richiesta 1 (connessione scoped A) ---")
    app.run_in_context(crea_utente, "Alice")

    print("\n--- Richiesta 2 (connessione scoped B, diversa dalla A) ---")
    app.run_in_context(crea_utente, "Bob")

    app.shutdown()
