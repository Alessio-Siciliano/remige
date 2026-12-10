"""Remige su un PostgreSQL vero: connessioni, transazioni, pool e migrazioni."""

from __future__ import annotations

import shutil
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

from remige import Application, Config, DatabaseProvider, MigrationError, transactional
from remige.modules.database import AsyncConnection, Connection, Database, Migrator


class UtentePostgres:
    def __init__(self, db: Connection) -> None:
        self.db = db

    @transactional(Connection)
    def crea(self, tabella: str, nome: str) -> None:
        self.db.execute(f"INSERT INTO {tabella} (name) VALUES (%s)", (nome,))

    @transactional(Connection)
    def crea_e_fallisci(self, tabella: str, nome: str) -> None:
        self.crea(tabella, nome)  # transazione annidata: si unisce a questa
        raise ValueError("errore dopo l'insert")


@pytest.fixture
def app_postgres(postgres_url: str) -> Application:
    """Un'applicazione collegata al PostgreSQL di prova."""
    return Application(providers=[DatabaseProvider], config=Config({"DATABASE_URL": postgres_url}))


@pytest.fixture
def tabella(app_postgres: Application) -> Iterator[str]:
    """Una tabella con nome univoco, creata per il test ed eliminata alla fine."""
    nome = f"utenti_{uuid.uuid4().hex[:8]}"
    with app_postgres.scope():
        db = app_postgres.resolve(Connection)
        db.execute(f"CREATE TABLE {nome} (id SERIAL PRIMARY KEY, name TEXT)")
        db.commit()
    yield nome
    with app_postgres.scope():
        db = app_postgres.resolve(Connection)
        db.execute(f"DROP TABLE {nome}")
        db.commit()


def test_commit_rollback_e_righe_come_dizionari(app_postgres: Application, tabella: str) -> None:
    with app_postgres.scope():
        servizio = app_postgres.resolve(UtentePostgres)
        servizio.crea(tabella, "Ada")
        with pytest.raises(ValueError, match="errore dopo l'insert"):
            servizio.crea_e_fallisci(tabella, "Bob")
    with app_postgres.scope():  # nuova richiesta, nuova connessione
        db = app_postgres.resolve(Connection)
        assert db.fetch_all(f"SELECT id, name FROM {tabella}") == [{"id": 1, "name": "Ada"}]
        assert db.fetch_value(f"SELECT count(*) FROM {tabella} WHERE name LIKE 'A%'") == 1
        assert db.fetch_one(f"SELECT name FROM {tabella} WHERE id = %s", (99,)) is None


async def test_connessione_asincrona(app_postgres: Application, tabella: str) -> None:
    async with app_postgres.scope_async():
        db = app_postgres.resolve(AsyncConnection)
        await db.execute(f"INSERT INTO {tabella} (name) VALUES (%s)", ("Ada",))
        await db.commit()
    async with app_postgres.scope_async():
        db = app_postgres.resolve(AsyncConnection)
        assert await db.fetch_all(f"SELECT name FROM {tabella}") == [{"name": "Ada"}]


def test_pool_riusa_le_connessioni(postgres_url: str) -> None:
    config = Config({"DATABASE_URL": postgres_url, "DB_POOL": "true", "DB_POOL_MAX": "2"})
    app = Application(providers=[DatabaseProvider], config=config)
    pid: list[int] = []
    for _ in range(6):
        with app.scope():
            pid.append(app.resolve(Connection).fetch_value("SELECT pg_backend_pid()"))
    app.shutdown()
    assert len(set(pid)) <= 2  # 6 richieste, al massimo DB_POOL_MAX connessioni del server


async def test_pool_asincrono(postgres_url: str) -> None:
    config = Config({"DATABASE_URL": postgres_url, "DB_POOL": "true", "DB_POOL_MAX": "2"})
    app = Application(providers=[DatabaseProvider], config=config)
    pid: list[int] = []
    for _ in range(6):
        async with app.scope_async():
            pid.append(await app.resolve(AsyncConnection).fetch_value("SELECT pg_backend_pid()"))
    await app.shutdown_async()
    assert len(set(pid)) <= 2
    assert app.resolve(Database)._async_pool is None  # pyright: ignore[reportPrivateUsage]


def test_migrazioni(postgres_url: str, tmp_path: Path) -> None:
    """``migrate``, ``rollback`` e ``fresh`` con l'SQL di PostgreSQL (DDL transazionale, CASCADE)."""
    tabella = f"utenti_{uuid.uuid4().hex[:8]}"
    registro = f"migrations_{uuid.uuid4().hex[:8]}"
    (tmp_path / "2026_01_01_000000_crea.py").write_text(
        "from remige.modules.database import Connection, Migration\n\n\n"
        "class Crea(Migration):\n"
        "    def up(self, db: Connection) -> None:\n"
        f'        db.execute("CREATE TABLE {tabella} (id SERIAL PRIMARY KEY)")\n\n'
        "    def down(self, db: Connection) -> None:\n"
        f'        db.execute("DROP TABLE {tabella}")\n',
        encoding="utf-8",
    )
    (tmp_path / "2026_01_02_000000_rotta.py").write_text(
        "from remige.modules.database import Connection, Migration\n\n\n"
        "class Rotta(Migration):\n"
        "    def up(self, db: Connection) -> None:\n"
        f'        db.execute("CREATE TABLE {tabella}_tmp (id INTEGER)")\n'
        '        raise RuntimeError("boom")\n',
        encoding="utf-8",
    )
    config = Config(
        {"DATABASE_URL": postgres_url, "MIGRATIONS_PATH": str(tmp_path), "MIGRATIONS_TABLE": registro}
    )
    app = Application(providers=[DatabaseProvider], config=config)
    esiste = f"SELECT count(*) FROM pg_tables WHERE tablename LIKE '{tabella}%'"
    try:
        with app.scope():
            migrator = app.resolve(Migrator)
            with pytest.raises(MigrationError, match="boom"):
                migrator.migrate()
            assert migrator.db.fetch_value(esiste) == 1  # la tabella della migrazione fallita non resta
            (tmp_path / "2026_01_02_000000_rotta.py").unlink()
            assert migrator.rollback() == ["2026_01_01_000000_crea"]
            assert migrator.db.fetch_value(esiste) == 0
    finally:
        with app.scope():
            db = app.resolve(Connection)
            db.execute(f"DROP TABLE IF EXISTS {tabella}, {tabella}_tmp, {registro}")
            db.commit()


@pytest.mark.skipif(shutil.which("pg_dump") is None, reason="serve il client PostgreSQL (pg_dump, psql)")
def test_schema_dump_e_caricamento(postgres_url: str, tmp_path: Path) -> None:
    """``schema:dump --prune`` con pg_dump, poi ``migrate:fresh`` ricarica lo schema con psql."""
    tabella = f"prodotti_{uuid.uuid4().hex[:8]}"
    registro = f"migrations_{uuid.uuid4().hex[:8]}"
    migrazioni = tmp_path / "migrations"
    migrazioni.mkdir()
    (migrazioni / "2026_01_01_000000_crea.py").write_text(
        "from remige.modules.database import Connection, Migration\n\n\n"
        "class Crea(Migration):\n"
        "    def up(self, db: Connection) -> None:\n"
        f'        db.execute("CREATE TABLE {tabella} (id SERIAL PRIMARY KEY, nome TEXT)")\n',
        encoding="utf-8",
    )
    config = Config(
        {
            "DATABASE_URL": postgres_url,
            "MIGRATIONS_PATH": str(migrazioni),
            "MIGRATIONS_TABLE": registro,
            "SCHEMA_PATH": str(tmp_path / "schema"),
        }
    )
    app = Application(providers=[DatabaseProvider], config=config)
    try:
        with app.scope():
            migrator = app.resolve(Migrator)
            migrator.migrate()
            file, cancellate = migrator.dump(prune=True)
            assert cancellate == ["2026_01_01_000000_crea"]
            assert f"CREATE TABLE public.{tabella}" in file.read_text()
            db = migrator.db
            db.execute(f"DROP TABLE {tabella}")
            db.execute(f"DROP TABLE {registro}")
            db.commit()
            assert migrator.migrate() == []  # carica lo schema: tabella e registro tornano
            assert migrator.loaded_schema == file
            assert migrator.ran() == {"2026_01_01_000000_crea": 1}
            db.execute(f"INSERT INTO {tabella} (nome) VALUES (%s)", ("sedia",))
            assert db.fetch_value(f"SELECT id FROM {tabella}") == 1  # anche la sequenza SERIAL c'è
            db.rollback()
    finally:
        with app.scope():
            db = app.resolve(Connection)
            db.execute(f"DROP TABLE IF EXISTS {tabella}, {registro}")
            db.commit()
