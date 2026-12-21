"""The cache in a database table: :class:`DatabaseCache` (``CACHE_DRIVER=database``).

Every process and every pod reads and writes the same table, so they see the same values. The
table (``CACHE_TABLE``, default ``cache``) is created with ``remige cache:table`` and then
``remige migrate``, and has three columns:

    ``key``         the key (primary key: finding it is instant)
    ``value``       the value, as JSON text
    ``expires_at``  when it expires, in Unix milliseconds (``NULL``: never)

Expired rows are no longer read, but stay in the table until ``remige cache:prune`` deletes
them (or until the same key is written again). The atomic operations (``add``, ``increment``,
the locks) are a single SQL statement ``INSERT ... ON CONFLICT``: the database guarantees that
two pods trying together don't step on each other's toes.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Literal

from .._signed import InvalidSignature, SignedText
from ..database.connection import quote
from ..security.keys import CACHE_PURPOSE, Keys
from .base import MAX_INTEGER, MIN_INTEGER, Cache, CacheError, out_of_range

if TYPE_CHECKING:
    from ..database import Database

#: how many keys per query, at most, in ``many`` and ``set_many``.
CHUNK = 500

Mode = Literal["rows", "count", "value", "none"]
Statement = tuple[str, list[Any]]


class DatabaseCache(Cache):
    """The cache in the database table ``table``, shared by every process.

    The values are signed with ``APP_KEY``: one written into the table by someone else (or
    changed) is never read, it counts as missing. Integers are the exception: ``increment``
    adds to them in SQL, and a number can't make the cache import or build anything.

    Args:
        database: the database (the one of ``DATABASE_URL``).
        keys: the keys that sign the values (``APP_KEY``, ``APP_PREVIOUS_KEYS``).
        table: the name of the table (``CACHE_TABLE``).
        default_ttl: the default duration in seconds (``None``: no expiry).
        clock: the Unix time in seconds; replaceable in tests to make time pass.
    """

    def __init__(
        self,
        database: Database,
        keys: Keys,
        table: str = "cache",
        default_ttl: float | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        super().__init__(default_ttl, clock)
        self.database = database
        self.table = table
        self._signed = SignedText(keys, CACHE_PURPOSE)

    # -- the signature ---------------------------------------------------------------------------

    def _seal(self, text: str) -> str:
        """The text to save: signed, unless it's an integer (``increment`` adds to it in SQL)."""
        return text if _INTEGER.fullmatch(text) else self._signed.sign(text)

    def _open(self, found: dict[str, str]) -> dict[str, str]:
        """The values read, without the ones whose signature isn't valid: for the cache they're missing."""
        opened: dict[str, str] = {}
        for key, text in found.items():
            if _INTEGER.fullmatch(text):
                opened[key] = text
                continue
            try:
                opened[key] = self._signed.open(text)
            except InvalidSignature:
                continue
        return opened

    # -- the SQL -------------------------------------------------------------------------------

    @property
    def _t(self) -> str:
        return quote(self.table)

    def _sql(self, sql: str) -> str:
        return sql.replace("?", self.database.placeholder)

    def _expired(self) -> str:
        """The condition "the existing row has expired", inside an ``ON CONFLICT``."""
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
        # if the key is there but expired it replaces it; if it's there and still valid it touches nothing
        sql = (
            f'INSERT INTO {self._t} ("key", "value", "expires_at") VALUES (?, ?, ?) '
            'ON CONFLICT ("key") DO UPDATE SET "value" = excluded."value", '
            f'"expires_at" = excluded."expires_at" WHERE {self._expired()}'
        )
        return self._sql(sql), [key, text, None if expires_at is None else _ms(expires_at), _ms(now)]

    def _increment_sql(self, key: str, by: int, expires_at: float | None, now: float) -> Statement:
        # missing: creates it with `by`; there but expired: starts again from `by`; there: adds,
        # without changing the expiry. All in one statement, so no count is lost. If it's there
        # and doesn't hold an integer, or the sum would leave the 64-bit range (SQLite would turn
        # it into a REAL), the WHERE updates nothing, and RETURNING gives no rows.
        t = self._t
        # the range checked before the sum, so it never overflows: CASE, because PostgreSQL
        # doesn't promise to check "is an integer" before the CAST
        bound, limit = ("<=", MAX_INTEGER - by) if by >= 0 else (">=", MIN_INTEGER - by)
        in_range = f'CASE WHEN {self._integer()} THEN CAST({t}."value" AS BIGINT) {bound} ? ELSE 1 = 0 END'
        sql = (
            f'INSERT INTO {t} ("key", "value", "expires_at") VALUES (?, ?, ?) '
            'ON CONFLICT ("key") DO UPDATE SET '
            f'"value" = CASE WHEN {self._expired()} THEN excluded."value" '
            f'ELSE CAST(CAST({t}."value" AS BIGINT) + ? AS TEXT) END, '
            f'"expires_at" = CASE WHEN {self._expired()} THEN excluded."expires_at" '
            f'ELSE {t}."expires_at" END '
            f"WHERE {self._expired()} OR {in_range} "
            'RETURNING "value"'
        )
        at = None if expires_at is None else _ms(expires_at)
        return self._sql(sql), [key, str(by), at, _ms(now), by, _ms(now), _ms(now), limit]

    def _integer(self) -> str:
        """The condition "the existing row holds an integer", inside an ``ON CONFLICT``.

        An integer is stored as its JSON text (``41``, ``-3``): ``"41"``, ``1.5`` and ``true``
        aren't. On PostgreSQL casting one of these to ``BIGINT`` is an error, on SQLite it gives
        0: that's why the check comes before the sum.
        """
        value = f'{self._t}."value"'
        if self.database.scheme == "sqlite":
            # SQLite has no regular expressions: an integer stays the same there and back
            return f"CAST(CAST({value} AS INTEGER) AS TEXT) = {value}"
        return f"{value} ~ '^-{{0,1}}[0-9]+$'"  # no "?": _sql would take it for a parameter

    def _delete_sql(self, key: str, text: str | None) -> Statement:
        if text is None:
            return self._sql(f'DELETE FROM {self._t} WHERE "key" = ?'), [key]
        return self._sql(f'DELETE FROM {self._t} WHERE "key" = ? AND "value" = ?'), [key, text]

    def _prune_sql(self, now: float) -> Statement:
        sql = f'DELETE FROM {self._t} WHERE "expires_at" IS NOT NULL AND "expires_at" <= ?'
        return self._sql(sql), [_ms(now)]

    # -- the basic operations ------------------------------------------------------------------

    def _read(self, keys: list[str], now: float) -> dict[str, str]:
        return self._open(_found(self._run(self._read_sql(keys, now), "rows")))

    def _write(self, items: dict[str, str], expires_at: float | None) -> None:
        self._run(self._write_sql(self._sealed(items), expires_at), "none")

    def _add(self, key: str, text: str, expires_at: float | None, now: float) -> bool:
        return bool(self._run([self._add_sql(key, self._seal(text), expires_at, now)], "count"))

    def _increment(self, key: str, by: int, expires_at: float | None, now: float) -> int:
        row = self._run([self._increment_sql(key, by, expires_at, now)], "value")
        return _counted(key, row, None if row else self._read([key], now).get(key))

    def _delete(self, key: str, text: str | None = None) -> bool:
        return bool(self._run([self._delete_sql(key, None if text is None else self._seal(text))], "count"))

    def _clear(self) -> None:
        self._run([(f"DELETE FROM {self._t}", [])], "none")

    def _prune(self, now: float) -> int:
        return int(self._run([self._prune_sql(now)], "count"))

    async def _read_async(self, keys: list[str], now: float) -> dict[str, str]:
        return self._open(_found(await self._run_async(self._read_sql(keys, now), "rows")))

    async def _write_async(self, items: dict[str, str], expires_at: float | None) -> None:
        await self._run_async(self._write_sql(self._sealed(items), expires_at), "none")

    async def _add_async(self, key: str, text: str, expires_at: float | None, now: float) -> bool:
        return bool(await self._run_async([self._add_sql(key, self._seal(text), expires_at, now)], "count"))

    async def _increment_async(self, key: str, by: int, expires_at: float | None, now: float) -> int:
        row = await self._run_async([self._increment_sql(key, by, expires_at, now)], "value")
        return _counted(key, row, None if row else (await self._read_async([key], now)).get(key))

    async def _delete_async(self, key: str, text: str | None = None) -> bool:
        sealed = None if text is None else self._seal(text)
        return bool(await self._run_async([self._delete_sql(key, sealed)], "count"))

    def _sealed(self, items: dict[str, str]) -> dict[str, str]:
        return {key: self._seal(text) for key, text in items.items()}

    # -- running ------------------------------------------------------------------------------

    def _run(self, statements: list[Statement], mode: Mode) -> Any:
        """Runs the statements on one connection (from the pool, if any) and commits: one operation."""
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
        """Like :meth:`_run`, with the async connection."""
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
            f"The cache in the database doesn't answer (table '{self.table}': {exc}). Does the table "
            "exist? Create it with: remige cache:table, then remige migrate."
        )


#: an integer as JSON writes it (``41``, ``-3``): the values ``increment`` adds to, saved unsigned.
_INTEGER = re.compile(r"-?(?:0|[1-9][0-9]*)")


def _ms(seconds: float) -> int:
    """Unix seconds -> whole milliseconds, as in the ``expires_at`` column."""
    return round(seconds * 1000)


def _counted(key: str, row: Any, current: str | None) -> int:
    """The result of ``increment``. No row: the key doesn't hold an integer, or (``current`` is
    one) the sum would leave the range of a 64-bit integer."""
    if row is None:
        if current is not None and _INTEGER.fullmatch(current):
            raise OverflowError(out_of_range(key))
        raise TypeError(f"increment(): the key {key!r} doesn't hold an integer.")
    return int(row[0])


def _found(rows: list[Any]) -> dict[str, str]:
    return {str(row[0]): str(row[1]) for row in rows}
