"""La cache in una tabella del database: :class:`DatabaseCache` (``CACHE_DRIVER=database``).

Tutti i processi e tutti i pod leggono e scrivono la stessa tabella, quindi vedono gli stessi
valori. La tabella (``CACHE_TABLE``, default ``cache``) si crea con ``remige cache:table`` e
poi ``remige migrate``, e ha tre colonne:

    ``key``         la chiave (chiave primaria: cercarla è immediato)
    ``value``       il valore, come testo JSON
    ``expires_at``  quando scade, in millisecondi Unix (``NULL``: mai)

Le righe scadute non si leggono più, ma restano nella tabella finché ``remige cache:prune``
non le cancella (o finché la stessa chiave non viene riscritta). Le operazioni atomiche
(``add``, ``increment``, i lucchetti) sono una sola istruzione SQL ``INSERT ... ON CONFLICT``:
è il database a garantire che due pod che ci provano insieme non si pestino i piedi.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Literal

from ..database.connection import quote
from .base import Cache, CacheError

if TYPE_CHECKING:
    from ..database import Database

#: quante chiavi per query, al massimo, in ``many`` e ``set_many``.
CHUNK = 500

Mode = Literal["rows", "count", "value", "none"]
Statement = tuple[str, list[Any]]


class DatabaseCache(Cache):
    """La cache nella tabella ``table`` del database, condivisa da tutti i processi.

    Args:
        database: il database (quello di ``DATABASE_URL``).
        table: il nome della tabella (``CACHE_TABLE``).
        default_ttl: la durata predefinita in secondi (``None``: nessuna scadenza).
        clock: l'ora Unix in secondi; sostituibile nei test per far passare il tempo.
    """

    def __init__(
        self,
        database: Database,
        table: str = "cache",
        default_ttl: float | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        super().__init__(default_ttl, clock)
        self.database = database
        self.table = table

    # -- l'SQL ---------------------------------------------------------------------------------

    @property
    def _t(self) -> str:
        return quote(self.table)

    def _sql(self, sql: str) -> str:
        return sql.replace("?", self.database.placeholder)

    def _expired(self) -> str:
        """La condizione "la riga che c'è già è scaduta", dentro un ``ON CONFLICT``."""
        return f'{self._t}."expires_at" IS NOT NULL AND {self._t}."expires_at" <= ?'

    def _read_sql(self, keys: list[str], now: float) -> list[Statement]:
        statements = []
        for start in range(0, len(keys), CHUNK):
            chunk = keys[start : start + CHUNK]
            marks = ", ".join("?" for _ in chunk)
            sql = (
                f'SELECT "key", "value" FROM {self._t} WHERE "key" IN ({marks}) '
                'AND ("expires_at" IS NULL OR "expires_at" > ?)'
            )
            statements.append((self._sql(sql), [*chunk, _ms(now)]))
        return statements

    def _write_sql(self, items: dict[str, str], expires_at: float | None) -> list[Statement]:
        statements = []
        rows = list(items.items())
        at = None if expires_at is None else _ms(expires_at)
        for start in range(0, len(rows), CHUNK):
            chunk = rows[start : start + CHUNK]
            marks = ", ".join("(?, ?, ?)" for _ in chunk)
            sql = (
                f'INSERT INTO {self._t} ("key", "value", "expires_at") VALUES {marks} '
                'ON CONFLICT ("key") DO UPDATE SET "value" = excluded."value", '
                '"expires_at" = excluded."expires_at"'
            )
            statements.append((self._sql(sql), [value for key, text in chunk for value in (key, text, at)]))
        return statements

    def _add_sql(self, key: str, text: str, expires_at: float | None, now: float) -> Statement:
        # se la chiave c'è ma è scaduta la sostituisce; se c'è e vale ancora non tocca niente
        sql = (
            f'INSERT INTO {self._t} ("key", "value", "expires_at") VALUES (?, ?, ?) '
            'ON CONFLICT ("key") DO UPDATE SET "value" = excluded."value", '
            f'"expires_at" = excluded."expires_at" WHERE {self._expired()}'
        )
        return self._sql(sql), [key, text, None if expires_at is None else _ms(expires_at), _ms(now)]

    def _increment_sql(self, key: str, by: int, expires_at: float | None, now: float) -> Statement:
        # manca: la crea con `by`; c'è ma è scaduta: riparte da `by`; c'è: somma, senza
        # cambiare la scadenza. Tutto in una istruzione, quindi nessun conto va perso. Se c'è e
        # non contiene un intero il WHERE non aggiorna niente, e RETURNING non dà righe.
        t = self._t
        sql = (
            f'INSERT INTO {t} ("key", "value", "expires_at") VALUES (?, ?, ?) '
            'ON CONFLICT ("key") DO UPDATE SET '
            f'"value" = CASE WHEN {self._expired()} THEN excluded."value" '
            f'ELSE CAST(CAST({t}."value" AS BIGINT) + ? AS TEXT) END, '
            f'"expires_at" = CASE WHEN {self._expired()} THEN excluded."expires_at" '
            f'ELSE {t}."expires_at" END '
            f"WHERE {self._expired()} OR {self._integer()} "
            'RETURNING "value"'
        )
        at = None if expires_at is None else _ms(expires_at)
        return self._sql(sql), [key, str(by), at, _ms(now), by, _ms(now), _ms(now)]

    def _integer(self) -> str:
        """La condizione "la riga che c'è già contiene un intero", dentro un ``ON CONFLICT``.

        Un intero si salva come il suo testo JSON (``41``, ``-3``): ``"41"``, ``1.5`` e ``true``
        non lo sono. Su PostgreSQL convertire uno di questi in ``BIGINT`` è un errore, su SQLite
        dà 0: per questo il controllo viene prima della somma.
        """
        value = f'{self._t}."value"'
        if self.database.scheme == "sqlite":
            # SQLite non ha le espressioni regolari: un intero resta uguale andata e ritorno
            return f"CAST(CAST({value} AS INTEGER) AS TEXT) = {value}"
        return f"{value} ~ '^-{{0,1}}[0-9]+$'"  # niente "?": _sql lo prenderebbe per un parametro

    def _delete_sql(self, key: str, text: str | None) -> Statement:
        if text is None:
            return self._sql(f'DELETE FROM {self._t} WHERE "key" = ?'), [key]
        return self._sql(f'DELETE FROM {self._t} WHERE "key" = ? AND "value" = ?'), [key, text]

    def _prune_sql(self, now: float) -> Statement:
        sql = f'DELETE FROM {self._t} WHERE "expires_at" IS NOT NULL AND "expires_at" <= ?'
        return self._sql(sql), [_ms(now)]

    # -- le operazioni di base -----------------------------------------------------------------

    def _read(self, keys: list[str], now: float) -> dict[str, str]:
        return _found(self._run(self._read_sql(keys, now), "rows"))

    def _write(self, items: dict[str, str], expires_at: float | None) -> None:
        self._run(self._write_sql(items, expires_at), "none")

    def _add(self, key: str, text: str, expires_at: float | None, now: float) -> bool:
        return bool(self._run([self._add_sql(key, text, expires_at, now)], "count"))

    def _increment(self, key: str, by: int, expires_at: float | None, now: float) -> int:
        return _counted(key, self._run([self._increment_sql(key, by, expires_at, now)], "value"))

    def _delete(self, key: str, text: str | None = None) -> bool:
        return bool(self._run([self._delete_sql(key, text)], "count"))

    def _clear(self) -> None:
        self._run([(f"DELETE FROM {self._t}", [])], "none")

    def _prune(self, now: float) -> int:
        return int(self._run([self._prune_sql(now)], "count"))

    async def _read_async(self, keys: list[str], now: float) -> dict[str, str]:
        return _found(await self._run_async(self._read_sql(keys, now), "rows"))

    async def _write_async(self, items: dict[str, str], expires_at: float | None) -> None:
        await self._run_async(self._write_sql(items, expires_at), "none")

    async def _add_async(self, key: str, text: str, expires_at: float | None, now: float) -> bool:
        return bool(await self._run_async([self._add_sql(key, text, expires_at, now)], "count"))

    async def _increment_async(self, key: str, by: int, expires_at: float | None, now: float) -> int:
        return _counted(key, await self._run_async([self._increment_sql(key, by, expires_at, now)], "value"))

    async def _delete_async(self, key: str, text: str | None = None) -> bool:
        return bool(await self._run_async([self._delete_sql(key, text)], "count"))

    # -- eseguire ------------------------------------------------------------------------------

    def _run(self, statements: list[Statement], mode: Mode) -> Any:
        """Esegue le istruzioni con una connessione (dal pool, se c'è) e conferma: un'operazione."""
        try:
            db = self.database.connect()
        except Exception as exc:
            raise self._error(exc) from exc
        try:
            rows: list[Any] = []
            result: Any = 0
            for sql, params in statements:
                cursor = db.execute(sql, params)
                if mode == "rows":
                    rows.extend(cursor.fetchall())
                elif mode == "count":
                    result += cursor.rowcount
                elif mode == "value":
                    result = cursor.fetchone()
            db.commit()
        except Exception as exc:
            db.rollback()
            raise self._error(exc) from exc
        finally:
            db.close()
        return rows if mode == "rows" else result

    async def _run_async(self, statements: list[Statement], mode: Mode) -> Any:
        """Come :meth:`_run`, con la connessione asincrona."""
        try:
            db = self.database.connect_async()
        except Exception as exc:
            raise self._error(exc) from exc
        try:
            rows: list[Any] = []
            result: Any = 0
            for sql, params in statements:
                cursor = await db.execute(sql, params)
                if mode == "rows":
                    rows.extend(await cursor.fetchall())
                elif mode == "count":
                    result += cursor.rowcount
                elif mode == "value":
                    result = await cursor.fetchone()
            await db.commit()
        except Exception as exc:
            await db.rollback()
            raise self._error(exc) from exc
        finally:
            await db.aclose()
        return rows if mode == "rows" else result

    def _error(self, exc: Exception) -> CacheError:
        return CacheError(
            f"La cache nel database non risponde (tabella '{self.table}': {exc}). La tabella esiste? "
            "Si crea con: remige cache:table, poi remige migrate."
        )


def _ms(seconds: float) -> int:
    """Secondi Unix -> millisecondi interi, come nella colonna ``expires_at``."""
    return round(seconds * 1000)


def _counted(key: str, row: Any) -> int:
    """Il risultato di ``increment``: nessuna riga vuol dire che la chiave non contiene un intero."""
    if row is None:
        raise TypeError(f"increment(): la chiave {key!r} non contiene un intero.")
    return int(row[0])


def _found(rows: list[Any]) -> dict[str, str]:
    return {str(row[0]): str(row[1]) for row in rows}
