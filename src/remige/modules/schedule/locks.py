"""I lucchetti dello scheduler, in una tabella del database: ``without_overlapping``.

Un lucchetto è una riga con un nome: chi riesce a inserirla l'ha preso, gli altri trovano il
nome già occupato. Funziona tra processi e server diversi, perché il database è lo stesso per
tutti. La tabella si crea con ``remige schedule:table`` e poi ``remige migrate``.
"""

from __future__ import annotations

import os
import socket
import time
import uuid
from typing import TYPE_CHECKING

from ..database.connection import quote

if TYPE_CHECKING:
    from ..database import Database


class LockTableError(RuntimeError):
    """La tabella dei lucchetti non risponde: di solito non è stata creata."""


class ScheduleLocks:
    """I lucchetti nella tabella ``SCHEDULE_TABLE`` (default ``schedule_locks``)."""

    def __init__(self, database: Database, table: str = "schedule_locks") -> None:
        self.database = database
        self.table = table
        #: chi tiene i lucchetti presi da questo processo: macchina, processo e un suffisso a caso.
        self.owner = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"

    def acquire(self, name: str, seconds: int, now: int | None = None) -> bool:
        """Prende il lucchetto ``name`` per ``seconds`` secondi; ``False`` se è già di qualcun altro.

        Prima libera i lucchetti scaduti (anche di processi che si sono fermati senza liberarli).
        """
        now = int(time.time()) if now is None else now
        table = quote(self.table)
        db = self.database.connect()
        try:
            db.execute(self._sql(f"DELETE FROM {table} WHERE expires_at <= ?"), (now,))
            row = db.fetch_one(
                self._sql(
                    f"INSERT INTO {table} (name, owner, expires_at) VALUES (?, ?, ?) "
                    "ON CONFLICT (name) DO NOTHING RETURNING name"
                ),
                (name, self.owner, now + seconds),
            )
            db.commit()
        except Exception as exc:
            db.rollback()
            raise LockTableError(
                f"I lucchetti dello scheduler non funzionano ({exc}). La tabella '{self.table}' "
                "esiste? Si crea con: remige schedule:table, poi remige migrate."
            ) from exc
        finally:
            db.close()
        return row is not None

    def release(self, name: str, keep_until: int = 0, now: int | None = None) -> None:
        """Libera il lucchetto ``name``, se è di questo processo.

        Con ``keep_until`` (secondi Unix) nel futuro non lo cancella: lo tiene fino a quel
        momento (es. la fine del minuto, così gli altri server non rifanno l'attività).
        """
        now = int(time.time()) if now is None else now
        table = quote(self.table)
        db = self.database.connect()
        try:
            if keep_until > now:
                sql = f"UPDATE {table} SET expires_at = ? WHERE name = ? AND owner = ?"
                db.execute(self._sql(sql), (keep_until, name, self.owner))
            else:
                db.execute(self._sql(f"DELETE FROM {table} WHERE name = ? AND owner = ?"), (name, self.owner))
            db.commit()
        finally:
            db.close()

    def _sql(self, sql: str) -> str:
        return sql.replace("?", self.database.placeholder)
