"""Remige su un PostgreSQL vero: connessioni, transazioni, pool e migrazioni."""

from __future__ import annotations

import shutil
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

from remige import Application, Config, DatabaseProvider, MigrationError, transactional
from remige.modules.database import AsyncConnection, Connection, Database, Expression, Migrator, Schema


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


def test_colonna_obbligatoria_su_tabella_piena_dice_cosa_fare(postgres_url: str, tmp_path: Path) -> None:
    """Lo stesso messaggio di SQLite, che invece ricostruisce la tabella (#32)."""
    tabella = f"utenti_{uuid.uuid4().hex[:8]}"
    registro = f"migrations_{uuid.uuid4().hex[:8]}"
    (tmp_path / "2026_01_01_000000_eta.py").write_text(
        "from remige.modules.database import Connection, Migration\n\n\n"
        "class Eta(Migration):\n"
        "    def up(self, db: Connection) -> None:\n"
        f'        with self.schema.table("{tabella}") as table:\n'
        '            table.integer("age")\n',
        encoding="utf-8",
    )
    config = Config(
        {"DATABASE_URL": postgres_url, "MIGRATIONS_PATH": str(tmp_path), "MIGRATIONS_TABLE": registro}
    )
    app = Application(providers=[DatabaseProvider], config=config)
    try:
        with app.scope():
            db = app.resolve(Connection)
            db.execute(f"CREATE TABLE {tabella} (id SERIAL PRIMARY KEY)")
            db.execute(f"INSERT INTO {tabella} DEFAULT VALUES")
            db.commit()
            with pytest.raises(MigrationError) as caught:
                app.resolve(Migrator).migrate()
        assert str(caught.value) == (
            f"La migrazione '2026_01_01_000000_eta' (up) è fallita: Valore obbligatorio mancante in"
            f" {tabella}.age. Le righe già nella tabella hanno bisogno di un valore: a una colonna"
            " nuova dai un default(...) o nullable(); prima di rendere obbligatoria una colonna con"
            " change(), riempi le righe in cui è vuota."
        )
    finally:
        with app.scope():
            db = app.resolve(Connection)
            db.execute(f"DROP TABLE IF EXISTS {tabella}, {registro}")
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


def test_schema_builder(postgres_url: str, tmp_path: Path) -> None:
    """Lo schema builder su PostgreSQL: creare, cambiare tipi e identità, chiavi, rollback e --pretend."""
    suffisso = uuid.uuid4().hex[:8]
    teams, users, registro = f"teams_{suffisso}", f"users_{suffisso}", f"migrations_{suffisso}"
    (tmp_path / "2026_01_01_000000_crea.py").write_text(
        "from remige.modules.database import Connection, Migration\n\n\n"
        "class Crea(Migration):\n"
        "    def up(self, db: Connection) -> None:\n"
        f'        with self.schema.create("{teams}") as table:\n'
        "            table.id()\n"
        '            table.string("nome").unique().comment("il nome")\n'
        f'        with self.schema.create("{users}") as table:\n'
        '            table.big_integer("id")\n'
        f'            table.foreign_id("team_id").references("{teams}").cascade_on_delete()\n'
        '            table.text("prezzo").nullable()\n'
        '            table.json("dati").default({"a": 1})\n'
        "            table.timestamps()\n"
        f"        db.execute(\"INSERT INTO {teams} (nome) VALUES ('a')\")\n"
        f"        db.execute(\"INSERT INTO {users} (id, team_id, prezzo) VALUES (7, 1, ' 12 ')\")\n\n"
        "    def down(self, db: Connection) -> None:\n"
        f'        with self.schema.table("{users}") as table:\n'
        "            table.drop()\n"
        f'        with self.schema.table("{teams}") as table:\n'
        "            table.drop()\n",
        encoding="utf-8",
    )
    (tmp_path / "2026_01_02_000000_cambia.py").write_text(
        "from remige.modules.database import Connection, Migration\n\n\n"
        "class Cambia(Migration):\n"
        "    def up(self, db: Connection) -> None:\n"
        f'        with self.schema.table("{users}") as table:\n'
        "            table.id().change()\n"
        '            table.integer("prezzo").nullable().change().using("trim(prezzo)::integer")\n'
        '            table.rename_column("dati", "extra")\n'
        f'            table.drop_foreign(["team_id"])\n'
        "            table.drop_timestamps()\n"
        '            table.string("nick", 20).nullable().unique()\n\n'
        "    def down(self, db: Connection) -> None:\n"
        f'        with self.schema.table("{users}") as table:\n'
        '            table.big_integer("id").change()\n'
        '            table.text("prezzo").nullable().change()\n'
        '            table.rename_column("extra", "dati")\n'
        '            table.drop_column("nick")\n'
        "            table.timestamps()\n"
        f'            table.foreign("team_id").references("{teams}")\n',
        encoding="utf-8",
    )
    config = Config(
        {"DATABASE_URL": postgres_url, "MIGRATIONS_PATH": str(tmp_path), "MIGRATIONS_TABLE": registro}
    )
    app = Application(providers=[DatabaseProvider], config=config)
    try:
        with app.scope():
            migrator = app.resolve(Migrator)
            [(_, crea), (_, cambia)] = migrator.pretend_migrate()
            assert crea[0].startswith(f'CREATE TABLE "{teams}"')
            assert f'ALTER TABLE "{users}" RENAME COLUMN "dati" TO "extra"' in cambia
            assert migrator.migrate(step=True) == ["2026_01_01_000000_crea", "2026_01_02_000000_cambia"]
            db = migrator.db
            db.execute(f"INSERT INTO {users} (team_id, nick) VALUES (99, 'x')")  # chiave esterna tolta
            assert db.fetch_all(f"SELECT id, prezzo, extra FROM {users} ORDER BY id") == [
                {"id": 7, "prezzo": 12, "extra": {"a": 1}},
                {"id": 8, "prezzo": None, "extra": {"a": 1}},  # l'identità riparte dopo il 7
            ]
            db.execute(f"DELETE FROM {users} WHERE id = 8")
            db.commit()
            assert app.resolve(Migrator).rollback() == ["2026_01_02_000000_cambia"]
            colonne = db.fetch_all(
                "SELECT column_name, data_type, is_identity FROM information_schema.columns "
                f"WHERE table_name = '{users}' ORDER BY ordinal_position"
            )
            assert [(c["column_name"], c["data_type"], c["is_identity"]) for c in colonne] == [
                ("id", "bigint", "NO"),
                ("team_id", "bigint", "NO"),
                ("prezzo", "text", "NO"),
                ("dati", "jsonb", "NO"),
                ("created_at", "timestamp without time zone", "NO"),
                ("updated_at", "timestamp without time zone", "NO"),
            ]
            assert app.resolve(Migrator).rollback() == ["2026_01_01_000000_crea"]
    finally:
        with app.scope():
            db = app.resolve(Connection)
            db.execute(f"DROP TABLE IF EXISTS {users}, {teams}, {registro}")
            db.commit()


def test_schema_builder_tipi_vincoli_e_indici(app_postgres: Application) -> None:
    """Enum, CHECK, indici parziali/su espressioni/full-text, contatori e opzioni su un server vero."""
    nome = f"articoli_{uuid.uuid4().hex[:8]}"
    with app_postgres.scope():
        db = app_postgres.resolve(Connection)
        schema = Schema(db, "postgresql")
        try:
            with schema.create(nome) as table:
                table.unlogged()
                table.id().starting_value(100)
                table.enum("stato", ["bozza", "pubblicato"]).default("bozza")
                table.string("titolo")
                table.text("testo").nullable()
                table.decimal("prezzo").default(0)
                table.ip_address("ip").nullable()
                table.mac_address("mac").nullable()
                table.datetime_tz("creato", precision=3).use_current()
                table.custom("tag", "TEXT[]").nullable()
                table.soft_deletes()
                table.check("prezzo >= 0", f"{nome}_prezzo_positivo")
                table.unique("titolo", where="deleted_at IS NULL")
                table.index(Expression("lower(titolo)"), f"{nome}_titolo_lower")
                table.index("tag", algorithm="gin")
                table.fulltext(["titolo", "testo"], language="italian")
            with schema.create(nome) as table:  # c'è già: non fa nulla
                table.if_not_exists()
                table.integer("x")
            db.commit()
            db.execute(f"INSERT INTO {nome} (titolo, ip) VALUES ('Ciao mondo', '10.0.0.1')")
            assert db.fetch_value(f"SELECT id FROM {nome}") == 100
            with pytest.raises(Exception, match="check"):
                db.execute(f"INSERT INTO {nome} (titolo, stato) VALUES ('b', 'altro')")
            db.rollback()

            db.execute(f"INSERT INTO {nome} (titolo, ip) VALUES ('Ciao mondo', '10.0.0.1')")
            with schema.table(nome) as table:
                table.enum("stato", ["bozza", "pubblicato", "archiviato"]).default("bozza").change()
                table.drop_check(f"{nome}_prezzo_positivo")
                table.check("prezzo < 1000", f"{nome}_prezzo_massimo")
            db.execute(f"UPDATE {nome} SET stato = 'archiviato', prezzo = -1")
            trovati = db.fetch_value(
                f"SELECT count(*) FROM {nome} "
                "WHERE to_tsvector('italian', coalesce(titolo, '') || ' ' || coalesce(testo, '')) "
                "@@ to_tsquery('italian', 'mondo')"
            )
            assert trovati == 1
            with schema.table(nome) as table:
                table.string("stato").change()  # non più enum: il vincolo se ne va
            db.execute(f"UPDATE {nome} SET stato = 'qualsiasi'")
            db.commit()
            assert nome in schema.tables()
        finally:
            db.rollback()
            db.execute(f'DROP TABLE IF EXISTS "{nome}"')
            db.commit()


def test_query_builder(app_postgres: Application, tabella: str) -> None:
    """Il query builder con i segnaposto %s, RETURNING, ilike e un % scritto a mano."""
    with app_postgres.scope():
        db = app_postgres.resolve(Connection)
        users = db.table(tabella)
        new_id = users.insert_get_id({"name": "Ada"})
        assert users.insert([{"name": "bruno"}, {"name": "Carla"}]) == 2
        assert new_id == 1
        assert db.table(tabella).where("name", "ilike", "B%").pluck("name") == ["bruno"]
        assert db.table(tabella).where_raw("name NOT LIKE 'C%'").where("id", ">", 0).count() == 2
        assert db.table(tabella).where_raw("name LIKE 'A%'").value("name") == "Ada"
        page = db.table(tabella).order_by("id").paginate(page=2, per_page=2)
        assert ([row["name"] for row in page.items], page.total) == (["Carla"], 3)
        assert db.table(tabella).where("id", new_id).update({"name": Expression("upper(name)")}) == 1
        assert db.table(tabella).find(new_id) == {"id": 1, "name": "ADA"}
        assert db.table(tabella).where_in("id", [2, 3]).delete() == 2
        db.commit()


async def test_query_builder_asincrono(app_postgres: Application, tabella: str) -> None:
    async with app_postgres.scope_async():
        db = app_postgres.resolve(AsyncConnection)
        new_id = await db.table(tabella).insert_get_id({"name": "Ada"})
        assert await db.table(tabella).where("id", new_id).value("name") == "Ada"
        assert await db.table(tabella).where("name", "like", "A%").count() == 1
        await db.commit()
