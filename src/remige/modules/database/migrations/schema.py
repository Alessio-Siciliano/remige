"""Lo schema del database in un file SQL: ``schema:dump`` lo scrive, ``migrate`` lo carica.

Dopo molte migrazioni, ``remige schema:dump`` salva lo schema attuale in
``database/schema/<database>-schema.sql`` (impostazione ``SCHEMA_PATH``), insieme
all'elenco delle migrazioni già eseguite. Su un database vuoto ``migrate`` carica prima
quel file, poi esegue solo le migrazioni successive: un database nuovo (test, CI, un
collega) non deve rieseguire tutta la storia. Con ``--prune`` le migrazioni già nel file
vengono cancellate.

- **SQLite**: lo schema si legge da ``sqlite_master``; non servono programmi esterni.
- **PostgreSQL**: si usano ``pg_dump`` e ``psql``, il client ufficiale, che deve essere
  installato (es. ``apt install postgresql-client``) con una versione almeno pari a quella
  del server. La password passa nella variabile d'ambiente ``PGPASSWORD``, mai sulla
  riga di comando, dove la vedrebbe chiunque sul server con ``ps``.
"""

from __future__ import annotations

import os
import subprocess
from datetime import datetime
from typing import Any
from urllib.parse import unquote, urlsplit

from ....exceptions import MigrationError
from ..connection import Connection
from ..drivers import without_password

POSTGRES = ("postgresql", "postgres")


def dialect(scheme: str) -> str:
    """Il nome del database nel file dello schema: ``sqlite`` o ``postgresql``."""
    return "postgresql" if scheme in POSTGRES else scheme


def table_exists(db: Connection, scheme: str, table: str) -> bool:
    """``True`` se la tabella esiste (``table`` è già validato: solo lettere, cifre e ``_``)."""
    if scheme == "sqlite":
        query = f"SELECT count(*) FROM sqlite_master WHERE type = 'table' AND name = '{table}'"
    elif scheme in POSTGRES:
        query = (
            f"SELECT count(*) FROM pg_tables WHERE schemaname = current_schema() AND tablename = '{table}'"
        )
    else:
        query = f"SELECT count(*) FROM information_schema.tables WHERE table_name = '{table}'"
    return bool(db.fetch_value(query))


def dump(db: Connection, url: str, scheme: str, table: str, ran: dict[str, int]) -> str:
    """Il contenuto del file: lo schema e le righe della tabella delle migrazioni."""
    header = (
        f"-- Schema {dialect(scheme)} generato da `remige schema:dump` il {datetime.now():%Y-%m-%d %H:%M}.\n"
    )
    if scheme == "sqlite":
        rows = db.fetch_all(
            "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' ORDER BY rowid"
        )
        body = "".join(f"{row['sql']};\n\n" for row in rows)
        target = table
    elif scheme in POSTGRES:
        body = _run_client(["pg_dump", "--schema-only", "--no-owner", "--no-privileges"], url).stdout
        # pg_dump svuota il search_path: le righe vanno nella tabella con il suo schema
        target = f'"{db.fetch_value("SELECT current_schema()")}"."{table}"'
    else:
        raise MigrationError(f"schema:dump non è supportato per il database '{scheme}'.")
    inserts = "".join(
        f"INSERT INTO {target} (migration, batch) VALUES ('{name}', {batch});\n"
        for name, batch in ran.items()
    )
    return header + "\n" + body.rstrip() + "\n\n" + inserts


def load(db: Connection, url: str, scheme: str, sql: str, file: str) -> None:
    """Esegue il file dello schema in un'unica transazione."""
    if scheme == "sqlite":
        raw: Any = db.raw
        try:
            raw.executescript(sql)  # con autocommit=False tutto resta nella transazione aperta
            db.commit()
        except Exception as exc:
            db.rollback()
            raise MigrationError(f"Impossibile caricare lo schema '{file}': {exc}") from exc
    elif scheme in POSTGRES:
        db.commit()  # chiude la transazione di lettura prima di lasciare il lavoro a psql
        _run_client(
            [
                "psql",
                "--quiet",
                "--no-psqlrc",
                "--single-transaction",
                "--set",
                "ON_ERROR_STOP=1",
                "--file",
                file,
            ],
            url,
        )
    else:
        raise MigrationError(f"Il caricamento dello schema non è supportato per il database '{scheme}'.")


def _run_client(command: list[str], url: str) -> subprocess.CompletedProcess[str]:
    """Esegue ``pg_dump``/``psql`` sul database dell'URL, con la password nell'ambiente."""
    parts = urlsplit(url)
    env = dict(os.environ)
    if parts.password is not None:
        env["PGPASSWORD"] = unquote(parts.password)
    target = without_password(url).replace(":***@", "@", 1)
    try:
        result = subprocess.run(  # noqa: S603 - comando fisso, URL passato come argomento
            [*command, "--dbname", target], capture_output=True, text=True, env=env, check=False
        )
    except FileNotFoundError:
        raise MigrationError(
            f"Serve il programma '{command[0]}' del client PostgreSQL: installalo "
            "(es. `apt install postgresql-client`) con la stessa versione del server."
        ) from None
    if result.returncode != 0:
        raise MigrationError(f"'{command[0]}' è fallito: {result.stderr.strip()}")
    return result
