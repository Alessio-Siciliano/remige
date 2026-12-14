"""AsyncConnection: la connessione per il codice async, che non blocca l'event loop.

Gira su SQLite (sqlite3 in un thread); PostgreSQL è simulato. Su un PostgreSQL vero:
``tests/integration``.
"""

from __future__ import annotations

import asyncio
import sqlite3
import sys
import threading
import types
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from remige import Application, AsyncResourceError, Config, ConfigError, DatabaseProvider, transactional
from remige.modules.database import AsyncConnection, Database


class UtenteRepository:
    def __init__(self, db: AsyncConnection) -> None:
        self.db = db

    @transactional(AsyncConnection)
    async def crea(self, tabella: str, nome: str, segnaposto: str) -> None:
        await self.db.execute(f"INSERT INTO {tabella} (name) VALUES ({segnaposto})", (nome,))

    @transactional(AsyncConnection)
    async def crea_e_fallisci(self, tabella: str, nome: str, segnaposto: str) -> None:
        await self.crea(tabella, nome, segnaposto)  # annidata: si unisce a questa transazione
        raise ValueError("errore dopo l'insert")

    @transactional(AsyncConnection)
    def sincrono(self) -> None:
        raise AssertionError("non deve partire: la connessione è asincrona")


@dataclass
class Ambiente:
    app: Application
    tabella: str
    segnaposto: str


@pytest.fixture
def ambiente(tmp_path: Path) -> Iterator[Ambiente]:
    url = f"sqlite:///{tmp_path / 'test.db'}"
    app = Application(providers=[DatabaseProvider], config=Config({"DATABASE_URL": url}))
    tabella = f"utenti_{uuid.uuid4().hex[:8]}"
    _esegui(app, f"CREATE TABLE {tabella} (id INTEGER PRIMARY KEY, name TEXT)")
    yield Ambiente(app, tabella, "?")
    _esegui(app, f"DROP TABLE {tabella}")


def _esegui(app: Application, sql: str) -> None:
    """Prepara il database con una connessione sincrona."""
    db = app.resolve(Database).connect()
    db.execute(sql)
    db.commit()
    db.close()


async def test_query_commit_e_rollback(ambiente: Ambiente) -> None:
    tabella, s = ambiente.tabella, ambiente.segnaposto
    async with ambiente.app.scope_async():
        repo = ambiente.app.resolve(UtenteRepository)
        await repo.crea(tabella, "Ada", s)
        with pytest.raises(ValueError, match="errore dopo l'insert"):
            await repo.crea_e_fallisci(tabella, "Bob", s)

    async with ambiente.app.scope_async():  # nuova richiesta, nuova connessione: Ada c'è, Bob no
        db = ambiente.app.resolve(AsyncConnection)
        assert await db.fetch_all(f"SELECT id, name FROM {tabella}") == [{"id": 1, "name": "Ada"}]
        assert await db.fetch_one(f"SELECT name FROM {tabella} WHERE id = {s}", (1,)) == {"name": "Ada"}
        assert await db.fetch_one(f"SELECT name FROM {tabella} WHERE id = {s}", (99,)) is None
        assert await db.fetch_value(f"SELECT count(*) FROM {tabella} WHERE name LIKE 'A%'") == 1
        assert await db.fetch_value(f"SELECT name FROM {tabella} WHERE id = {s}", (99,)) is None


async def test_aperta_al_primo_uso_e_chiusa_a_fine_scope(ambiente: Ambiente) -> None:
    async with ambiente.app.scope_async():
        db = ambiente.app.resolve(AsyncConnection)
        assert db is ambiente.app.resolve(AsyncConnection)  # una per richiesta
        assert db._raw is None  # pyright: ignore[reportPrivateUsage]  # nessun collegamento finché non serve
        await db.commit()  # senza connessione aperta non fanno nulla
        await db.rollback()
        assert await db.fetch_value("SELECT 1") == 1
        assert db._raw is not None  # pyright: ignore[reportPrivateUsage]
    assert db._raw is None  # pyright: ignore[reportPrivateUsage]  # chiusa da scope_async
    await db.aclose()  # già chiusa: non fa nulla


def test_in_un_metodo_sincrono_solleva_un_errore_chiaro(ambiente: Ambiente) -> None:
    with ambiente.app.scope(), pytest.raises(AsyncResourceError):
        ambiente.app.resolve(UtenteRepository).sincrono()


def test_database_senza_driver_asincrono(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Database, "async_drivers", {})
    with pytest.raises(ConfigError, match="driver asincrono"):
        Database("sqlite:///:memory:").connect_async()


async def test_postgres_async_usa_psycopg(monkeypatch: pytest.MonkeyPatch) -> None:
    """psycopg simulato: ``AsyncConnection.connect(url)`` riceve l'URL, nessun server vero."""
    chiamate: list[str] = []

    class FintaAsyncConnection:
        @staticmethod
        async def connect(url: str) -> FintaAsyncConnection:
            chiamate.append(url)
            return FintaAsyncConnection()

        async def close(self) -> None:
            chiamate.append("close")

    finto = types.ModuleType("psycopg")
    finto.AsyncConnection = FintaAsyncConnection  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "psycopg", finto)
    db = Database("postgresql://db/app").connect_async()
    assert isinstance(await db.raw(), FintaAsyncConnection)
    await db.aclose()
    assert chiamate == ["postgresql://db/app", "close"]


async def test_postgres_async_senza_l_extra(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "psycopg", types.ModuleType("psycopg"))
    db = Database("postgresql://utente:segreta@db/app")  # il pacchetto c'è: il controllo passa
    monkeypatch.setitem(sys.modules, "psycopg", None)  # ... ma l'import poi fallisce
    with pytest.raises(ConfigError, match=r"remige\[postgres\]") as errore:
        await db.connect_async().fetch_value("SELECT 1")
    assert "segreta" not in str(errore.value)


async def test_insert_update_delete_senza_sql(ambiente: Ambiente) -> None:
    tabella = ambiente.tabella
    async with ambiente.app.scope_async():
        db = ambiente.app.resolve(AsyncConnection)
        assert await db.insert(tabella, {"name": "Ada"}) == 1
        assert await db.insert(tabella, [{"name": "Bob"}, {"id": 10}]) == 2
        assert await db.insert(tabella, []) == 0
        assert await db.update(tabella, {"name": "Eva"}, where={"name": None}) == 1
        assert await db.delete(tabella, where={"name": ["Ada", "Bob"]}) == 2
        assert await db.fetch_all(f"SELECT id, name FROM {tabella}") == [{"id": 10, "name": "Eva"}]
        with pytest.raises(ValueError, match="where vuoto"):
            await db.delete(tabella, where={})
        with pytest.raises(ValueError, match="nessuna colonna"):
            await db.update(tabella, {}, where={"id": 10})


async def test_insert_update_delete_con_il_segnaposto_del_driver() -> None:
    """Una connessione asincrona finta registra l'SQL: il segnaposto è quello del driver."""
    query: list[tuple[str, object]] = []

    class CursoreFinto:
        description = None
        rowcount = 3

        async def fetchall(self) -> list[object]:
            return []

        async def fetchone(self) -> object:
            return None

    class RawFinta:
        async def execute(self, sql: str, params: object = None) -> CursoreFinto:
            query.append((sql, params))
            return CursoreFinto()

        async def commit(self) -> None: ...
        async def rollback(self) -> None: ...
        async def close(self) -> None: ...

    async def apri() -> RawFinta:
        return RawFinta()

    db = AsyncConnection(apri, placeholder="%s")
    assert await db.insert('t"x', [{"a": 1}, {"b": 2}]) == 2
    assert await db.update("t", {"a": 1}, where={"b": None, "c": {5}}) == 3
    assert await db.delete("t", where={"a": 1}) == 3
    assert query == [
        ('INSERT INTO "t""x" ("a") VALUES (%s)', [1]),
        ('INSERT INTO "t""x" ("b") VALUES (%s)', [2]),
        ('UPDATE "t" SET "a" = %s WHERE "b" IS NULL AND "c" IN (%s)', [1, 5]),
        ('DELETE FROM "t" WHERE "a" = %s', [1]),
    ]


async def test_leggere_e_poi_scrivere_mentre_un_altra_connessione_scrive(tmp_path: Path) -> None:
    """Come con Connection (#46): la transazione che ha solo letto riparte, invece di fallire."""
    database = Database(f"sqlite:///{tmp_path / 'app.sqlite3'}")
    setup = database.connect()
    setup.execute("CREATE TABLE t (x INTEGER)")
    setup.commit()
    setup.close()
    a, b = database.connect_async(), database.connect_async()

    await a.fetch_value("SELECT count(*) FROM t")
    await b.insert("t", {"x": 1})
    await b.commit()  # SQLITE_BUSY_SNAPSHOT per a, senza la ripartenza
    await a.insert("t", {"x": 2})
    await a.commit()

    await a.fetch_value("SELECT count(*) FROM t")
    await b.insert("t", {"x": 3})  # b tiene il lucchetto: SQLITE_BUSY per a, senza la ripartenza
    timer = threading.Timer(0.02, lambda: asyncio.run(b.commit()))
    timer.start()
    await a.insert("t", {"x": 4})
    await a.commit()
    timer.join()

    assert await a.fetch_value("SELECT count(*) FROM t") == 4
    await a.aclose()
    await b.aclose()


async def test_se_l_altra_non_lascia_il_lucchetto_l_errore_arriva_dopo_l_attesa(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    connect = sqlite3.connect

    def veloce(*args: Any, **kwargs: Any) -> sqlite3.Connection:  # 50 ms invece di 5 s
        connessione: sqlite3.Connection = connect(*args, **{**kwargs, "timeout": 0.05})
        return connessione

    monkeypatch.setattr(sqlite3, "connect", veloce)
    database = Database(f"sqlite:///{tmp_path / 'app.sqlite3'}")
    setup = database.connect()
    setup.execute("CREATE TABLE t (x INTEGER)")
    setup.commit()
    setup.close()
    a, b = database.connect_async(), database.connect_async()
    await a.fetch_value("SELECT count(*) FROM t")
    await b.insert("t", {"x": 1})  # e non lascia il lucchetto

    with pytest.raises(sqlite3.OperationalError, match="database is locked"):
        await a.insert("t", {"x": 2})

    await b.rollback()
    await a.aclose()
    await b.aclose()
