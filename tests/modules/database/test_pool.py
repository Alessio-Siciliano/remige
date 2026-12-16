"""Pool di connessioni (``DB_POOL=true``): prestito e restituzione, impostazioni e chiusura.

Nessun server vero: i pool sono finti, e per il pool di PostgreSQL ``psycopg_pool`` è
simulato. Su un PostgreSQL vero: ``tests/integration``.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
import sys
import threading
import types
from collections.abc import Iterator
from typing import Any, cast

import pytest

from remige import Application, Config, ConfigError, DatabaseProvider
from remige.modules.database import (
    AsyncConnection,
    AsyncDBAPIConnection,
    Connection,
    Database,
    DBAPIConnection,
    PoolSettings,
    connect_sqlite,
    connect_sqlite_async,
    pool_postgres,
    pool_postgres_async,
)

#: le connessioni SQLite aperte dai finti di questo file: le chiude la fixture a fine test
#: (da Python 3.13 una connessione dimenticata aperta solleva un ResourceWarning).
APERTE: list[sqlite3.Connection] = []


def nuova_connessione(url: str = "") -> sqlite3.Connection:
    conn = connect_sqlite("sqlite:///:memory:")
    APERTE.append(conn)
    return conn


async def nuova_connessione_async(url: str = "") -> AsyncDBAPIConnection:
    conn = await connect_sqlite_async("sqlite:///:memory:")
    APERTE.append(cast(Any, conn)._raw)  # la connessione sqlite3 dentro quella asincrona
    return conn


class PoolFinto:
    """Un pool sincrono che tiene il conto di prestiti, restituzioni e chiusura."""

    creati = 0

    def __init__(self, url: str, settings: PoolSettings) -> None:
        type(self).creati += 1
        self.settings = settings
        self.libere: list[DBAPIConnection] = []
        self.prestate = 0
        self.chiuso = False

    def getconn(self) -> DBAPIConnection:
        self.prestate += 1
        return self.libere.pop() if self.libere else nuova_connessione()

    def putconn(self, conn: DBAPIConnection) -> None:
        self.prestate -= 1
        self.libere.append(conn)

    def close(self) -> None:
        self.chiuso = True


class PoolAsyncFinto:
    """La versione asincrona, che si apre con ``await`` come ``AsyncConnectionPool``."""

    aperture = 0
    fallisci = False

    def __init__(self) -> None:
        self.libere: list[AsyncDBAPIConnection] = []
        self.prestate = 0
        self.chiuso = False

    @classmethod
    async def apri(cls, url: str, settings: PoolSettings) -> PoolAsyncFinto:
        cls.aperture += 1
        await asyncio.sleep(0.01)  # le richieste arrivate insieme aspettano qui
        if cls.fallisci:
            raise OSError("database irraggiungibile")
        return cls()

    async def getconn(self) -> AsyncDBAPIConnection:
        self.prestate += 1
        return self.libere.pop() if self.libere else await nuova_connessione_async()

    async def putconn(self, conn: AsyncDBAPIConnection) -> None:
        self.prestate -= 1
        self.libere.append(conn)

    async def close(self) -> None:
        self.chiuso = True


@pytest.fixture(autouse=True)
def driver_finto(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Lo schema ``finto://`` con i pool finti; i registri tornano come prima alla fine."""
    for registro in ("drivers", "async_drivers", "pool_drivers", "async_pool_drivers", "pool_requirements"):
        monkeypatch.setattr(Database, registro, dict(getattr(Database, registro)))
    monkeypatch.setattr(PoolFinto, "creati", 0)
    monkeypatch.setattr(PoolAsyncFinto, "aperture", 0)
    monkeypatch.setattr(PoolAsyncFinto, "fallisci", False)
    Database.register_driver(
        "finto",
        nuova_connessione,
        async_driver=nuova_connessione_async,
        pool=PoolFinto,
        async_pool=PoolAsyncFinto.apri,
    )
    yield
    while APERTE:
        APERTE.pop().close()


def con_pool(**impostazioni: str) -> Application:
    config = Config({"DATABASE_URL": "finto://db", "DB_POOL": "true", **impostazioni})
    return Application(providers=[DatabaseProvider], config=config)


def pool_di(app: Application) -> PoolFinto:
    return cast(PoolFinto, app.resolve(Database)._pool)  # pyright: ignore[reportPrivateUsage]


# -- impostazioni -----------------------------------------------------------------------


def test_senza_db_pool_non_c_e_pool() -> None:
    assert PoolSettings.from_config(Config({})) is None
    assert PoolSettings.from_config(Config({"DB_POOL": "false"})) is None


def test_impostazioni_del_pool() -> None:
    config = Config({"DB_POOL": "true", "DB_POOL_MIN": "2", "DB_POOL_MAX": "20", "DB_POOL_TIMEOUT": "5"})
    assert PoolSettings.from_config(config) == PoolSettings(min_size=2, max_size=20, timeout=5.0)
    assert PoolSettings.from_config(Config({"DB_POOL": "1"})) == PoolSettings(1, 10, 30.0)


@pytest.mark.parametrize(
    ("impostazioni", "errore"),
    [
        ({"DB_POOL_MIN": "5", "DB_POOL_MAX": "2"}, "DB_POOL_MIN"),
        ({"DB_POOL_MAX": "0"}, "DB_POOL_MAX"),
        ({"DB_POOL_MIN": "-1"}, "DB_POOL_MIN"),
        ({"DB_POOL_TIMEOUT": "0"}, "DB_POOL_TIMEOUT"),
        ({"DB_POOL_MAX": "tanti"}, "must be an integer"),
    ],
)
def test_impostazioni_sbagliate_fermano_l_avvio(impostazioni: dict[str, str], errore: str) -> None:
    with pytest.raises(ConfigError, match=errore):
        con_pool(**impostazioni)


def test_database_senza_pool() -> None:
    config = Config({"DATABASE_URL": "sqlite:///:memory:", "DB_POOL": "true"})
    with pytest.raises(ConfigError, match="non è disponibile per il database 'sqlite'"):
        Application(providers=[DatabaseProvider], config=config)


def test_il_pacchetto_del_pool_e_controllato_all_avvio() -> None:
    Database.pool_requirements["finto"] = ("pacchetto_inesistente", "pip install pacchetto-inesistente")
    with pytest.raises(ConfigError, match="pip install pacchetto-inesistente"):
        con_pool()


# -- pool sincrono ----------------------------------------------------------------------


def test_le_richieste_riusano_le_connessioni() -> None:
    app = con_pool()
    connessioni: list[DBAPIConnection] = []
    for _ in range(3):
        with app.scope():
            db = app.resolve(Connection)
            assert db.fetch_value("SELECT 1") == 1
            connessioni.append(db.raw)
    assert connessioni[0] is connessioni[1] is connessioni[2]  # sempre la stessa, mai chiusa
    pool = pool_di(app)
    assert PoolFinto.creati == 1
    assert pool.prestate == 0
    assert pool.settings == PoolSettings()


def test_le_modifiche_non_confermate_non_passano_alla_richiesta_dopo() -> None:
    app = con_pool()
    with app.scope():
        db = app.resolve(Connection)
        db.execute("CREATE TABLE t (x INTEGER)")
        db.commit()
        db.execute("INSERT INTO t VALUES (1)")  # nessun commit
    with app.scope():
        assert app.resolve(Connection).fetch_value("SELECT count(*) FROM t") == 0


async def test_anche_in_async_si_annulla_prima_di_restituire() -> None:
    app = con_pool()
    async with app.scope_async():
        db = app.resolve(AsyncConnection)
        await db.execute("CREATE TABLE t (x INTEGER)")
        await db.commit()
        await db.execute("INSERT INTO t VALUES (1)")
    async with app.scope_async():
        assert await app.resolve(AsyncConnection).fetch_value("SELECT count(*) FROM t") == 0


def test_una_connessione_rotta_torna_comunque_al_pool() -> None:
    app = con_pool()
    db = app.resolve(Database).connect()
    db.raw.close()  # il rollback fallirà
    db.close()
    assert pool_di(app).prestate == 0


async def test_una_connessione_asincrona_rotta_torna_comunque_al_pool() -> None:
    database = con_pool().resolve(Database)
    db = database.connect_async()
    raw = await db.raw()
    await raw.close()
    await db.aclose()
    pool = cast(PoolAsyncFinto, database._async_pool)  # pyright: ignore[reportPrivateUsage]
    assert pool.prestate == 0


def test_due_richieste_insieme_hanno_connessioni_diverse() -> None:
    app = con_pool()
    with app.scope():
        prima = app.resolve(Connection).raw
        with app.scope():
            assert app.resolve(Connection).raw is not prima
            assert pool_di(app).prestate == 2
    assert pool_di(app).prestate == 0


def test_close_restituisce_una_volta_sola() -> None:
    app = con_pool()
    db = app.resolve(Database).connect()
    db.close()
    db.close()
    assert pool_di(app).prestate == 0
    assert len(pool_di(app).libere) == 1


def test_il_pool_si_crea_una_volta_anche_con_piu_thread() -> None:
    database = con_pool().resolve(Database)
    partenza = threading.Barrier(8)

    def richiesta() -> None:
        partenza.wait()
        database.connect().close()

    threads = [threading.Thread(target=richiesta) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert PoolFinto.creati == 1


def test_shutdown_chiude_il_pool() -> None:
    app = con_pool()
    with app.scope():
        app.resolve(Connection)
    pool = pool_di(app)
    app.shutdown()
    assert pool.chiuso


# -- pool asincrono ---------------------------------------------------------------------


async def test_pool_asincrono_presta_e_riprende() -> None:
    app = con_pool()
    connessioni: list[AsyncDBAPIConnection] = []
    for _ in range(2):
        async with app.scope_async():
            db = app.resolve(AsyncConnection)
            assert await db.fetch_value("SELECT 1") == 1
            connessioni.append(await db.raw())
    assert connessioni[0] is connessioni[1]
    pool = cast(PoolAsyncFinto, app.resolve(Database)._async_pool)  # pyright: ignore[reportPrivateUsage]
    assert pool.prestate == 0
    await app.shutdown_async()
    assert pool.chiuso


async def test_le_prime_richieste_insieme_aprono_un_solo_pool() -> None:
    app = con_pool()

    async def richiesta() -> Any:
        async with app.scope_async():
            return await app.resolve(AsyncConnection).fetch_value("SELECT 1")

    assert await asyncio.gather(*(richiesta() for _ in range(5))) == [1] * 5
    assert PoolAsyncFinto.aperture == 1


async def test_se_l_apertura_fallisce_la_richiesta_dopo_riprova() -> None:
    app = con_pool()
    PoolAsyncFinto.fallisci = True
    async with app.scope_async():
        with pytest.raises(OSError, match="irraggiungibile"):
            await app.resolve(AsyncConnection).fetch_value("SELECT 1")
    PoolAsyncFinto.fallisci = False
    async with app.scope_async():
        assert await app.resolve(AsyncConnection).fetch_value("SELECT 1") == 1
    assert PoolAsyncFinto.aperture == 2


async def test_connessione_restituita_dopo_la_chiusura_del_pool() -> None:
    database = con_pool().resolve(Database)
    db = database.connect_async()
    raw = await db.raw()
    await database.aclose()
    await db.aclose()  # il pool non c'è più: la connessione viene chiusa
    with pytest.raises(sqlite3.ProgrammingError):
        await raw.execute("SELECT 1")


async def test_shutdown_sincrono_avvisa_se_il_pool_e_asincrono(caplog: pytest.LogCaptureFixture) -> None:
    app = con_pool()
    async with app.scope_async():
        await app.resolve(AsyncConnection).fetch_value("SELECT 1")
    with caplog.at_level(logging.WARNING, logger="remige"):
        app.resolve(Database).close()
    assert "shutdown_async" in caplog.text
    [avviso] = [r for r in caplog.records if r.levelname == "WARNING"]
    assert avviso.__dict__["event.name"] == "remige.service.not_closed"
    assert avviso.__dict__["remige.service.name"] == "database"


async def test_senza_pool_asincrono_apre_connessioni_normali() -> None:
    del Database.async_pool_drivers["finto"]
    app = con_pool()
    async with app.scope_async():
        assert await app.resolve(AsyncConnection).fetch_value("SELECT 1") == 1
    assert PoolAsyncFinto.aperture == 0


# -- PostgreSQL: psycopg_pool simulato ---------------------------------------------------


class ConnectionPoolFinto:
    """Registra gli argomenti con cui viene creato, come ``psycopg_pool.ConnectionPool``."""

    def __init__(self, url: str, **opzioni: Any) -> None:
        self.url = url
        self.opzioni = opzioni
        self.aperto = False

    @staticmethod
    def check_connection(conn: Any) -> None: ...

    async def open(self) -> None:
        self.aperto = True


@pytest.fixture
def psycopg_finto(monkeypatch: pytest.MonkeyPatch) -> None:
    modulo = types.ModuleType("psycopg_pool")
    modulo.ConnectionPool = ConnectionPoolFinto  # type: ignore[attr-defined]
    modulo.AsyncConnectionPool = ConnectionPoolFinto  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "psycopg_pool", modulo)
    monkeypatch.setitem(sys.modules, "psycopg", types.ModuleType("psycopg"))


@pytest.mark.usefixtures("psycopg_finto")
async def test_pool_postgres_usa_psycopg_pool() -> None:
    impostazioni = PoolSettings(min_size=2, max_size=8, timeout=3)
    pool = cast(ConnectionPoolFinto, pool_postgres("postgresql://db/app", impostazioni))
    assert pool.url == "postgresql://db/app"
    assert pool.opzioni["min_size"] == 2
    assert pool.opzioni["max_size"] == 8
    assert pool.opzioni["timeout"] == 3
    assert pool.opzioni["check"] is ConnectionPoolFinto.check_connection  # scarta le connessioni cadute

    pool_async = cast(ConnectionPoolFinto, await pool_postgres_async("postgresql://db/app", impostazioni))
    assert pool_async.opzioni["open"] is False  # si apre dentro l'event loop...
    assert pool_async.aperto  # ... con await


@pytest.mark.usefixtures("psycopg_finto")
def test_postgres_con_pool_si_avvia() -> None:
    config = Config({"DATABASE_URL": "postgresql://db/app", "DB_POOL": "true"})
    app = Application(providers=[DatabaseProvider], config=config)
    assert app.resolve(Database).pool_settings == PoolSettings()


@pytest.mark.usefixtures("psycopg_finto")
async def test_senza_psycopg_pool_spiega_cosa_installare(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(cast(dict[str, Any], sys.modules), "psycopg_pool", None)
    config = Config({"DATABASE_URL": "postgresql://db/app", "DB_POOL": "true"})
    with pytest.raises(ConfigError, match=r"psycopg_pool.*remige\[postgres\]"):
        Application(providers=[DatabaseProvider], config=config)
    with pytest.raises(ConfigError, match="psycopg_pool"):
        pool_postgres("postgresql://db/app", PoolSettings())
    with pytest.raises(ConfigError, match="psycopg_pool"):
        await pool_postgres_async("postgresql://db/app", PoolSettings())


def test_chiudere_un_database_senza_pool_non_fa_nulla() -> None:
    database = Database("sqlite:///:memory:")
    database.close()
    assert database.pool_settings is None


async def test_shutdown_async_senza_pool_asincrono_chiude_quello_sincrono() -> None:
    app = con_pool()
    with app.scope():
        app.resolve(Connection)
    pool = pool_di(app)
    await app.shutdown_async()
    assert pool.chiuso
