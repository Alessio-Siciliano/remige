"""Import, export e lettura dello schema su un PostgreSQL vero, anche da e verso SQLite.

Ogni test lavora in uno schema PostgreSQL tutto suo (``search_path``), eliminato alla fine.
"""

from __future__ import annotations

import sqlite3
import uuid
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path

import pytest

from remige import Application, Config, DatabaseProvider, MigrationError
from remige.modules.database import (
    AsyncConnection,
    Connection,
    Database,
    DataExporter,
    DataImporter,
    Expression,
    Migrator,
    Schema,
    reflect,
)

psycopg = pytest.importorskip("psycopg")


@pytest.fixture
def pg_url(postgres_url: str) -> Iterator[str]:
    """L'URL di uno schema PostgreSQL nuovo e vuoto, eliminato alla fine del test."""
    nome = f"remige_{uuid.uuid4().hex[:8]}"
    amministratore = psycopg.connect(postgres_url, autocommit=True)
    amministratore.execute(f'CREATE SCHEMA "{nome}"')
    separatore = "&" if "?" in postgres_url else "?"
    try:
        yield f"{postgres_url}{separatore}options=-csearch_path%3D{nome}"
    finally:
        amministratore.execute(f'DROP SCHEMA "{nome}" CASCADE')
        amministratore.close()


@pytest.fixture
def pg(pg_url: str) -> Iterator[Connection]:
    db = Database(pg_url).connect()
    yield db
    db.rollback()
    db.raw.close()


def sqlite_vuoto() -> Connection:
    """Un SQLite in memoria (con le chiavi esterne attive, come ogni connessione di Remige)."""
    return Database("sqlite:///:memory:").connect()


def crea_tabelle(schema: Schema, collation: str) -> None:
    """Tabelle con un po' di tutto: tipi, default, vincoli, indici, chiavi anche circolari."""
    with schema.create("teams") as table:
        table.id()
        table.string("nome", 80).unique()
        table.big_integer("capo_id").nullable()
    with schema.create("users") as table:
        table.id()
        table.string("email", 120).unique()
        table.enum("stato", ["attivo", "sospeso"]).default("attivo")
        table.decimal("credito", 10, 2).default(0)
        table.boolean("admin").default(False)
        table.json("preferenze").nullable()
        table.binary("avatar").nullable()
        table.big_integer("team_id").nullable().references("teams").null_on_delete()
        table.datetime("visto").use_current()
        table.string("nome").collation(collation)
        table.timestamps()
    with schema.table("teams") as table:
        table.foreign("capo_id").references("users")
    with schema.create("posts") as table:
        table.id()
        table.big_integer("user_id").references("users").cascade_on_delete()
        table.string("titolo")
        table.integer("voti").default(0)
        table.string("slug").stored_as("lower(titolo)")
        table.index(["titolo", "voti"])
        table.index("titolo", "posts_popolari", where="voti > 10")
        table.index(Expression("lower(titolo)"), "posts_titolo_lower")
        table.check("voti >= 0", "voti_positivi")
    with schema.create("tags") as table:
        table.string("nome", 40)
        table.big_integer("post_id").references("posts")
        table.primary(["nome", "post_id"])


def riempi(db: Connection) -> None:
    db.insert("teams", {"id": 1, "nome": "Analisti"})
    db.insert(
        "users",
        [
            {"id": 1, "email": "ada@x.it", "admin": True, "avatar": b"\x00\xff", "team_id": 1, "nome": "Ada"},
            {"id": 2, "email": "bob@x.it", "stato": "sospeso", "credito": 1.5, "nome": "O'Brien"},
        ],
    )
    db.update("teams", {"capo_id": 1}, {"id": 1})
    db.insert("posts", {"id": 1, "user_id": 1, "titolo": "Ciao; mondo", "voti": 12})
    db.insert("tags", {"nome": "intro", "post_id": 1})
    db.commit()


UTENTI = "SELECT id, email, stato, credito, admin, avatar, team_id, nome FROM users ORDER BY id"


def test_insert_update_delete_con_i_segnaposto_di_postgresql(pg: Connection) -> None:
    pg.execute("CREATE TABLE note (id SERIAL PRIMARY KEY, testo TEXT, letta BOOLEAN DEFAULT FALSE)")
    assert pg.insert("note", [{"testo": "a"}, {"testo": "b"}, {"testo": None}]) == 3
    assert pg.update("note", {"letta": True}, {"testo": ["a", "b"]}) == 2
    assert pg.delete("note", {"testo": None}) == 1
    assert pg.fetch_all("SELECT testo, letta FROM note ORDER BY id") == [
        {"testo": "a", "letta": True},
        {"testo": "b", "letta": True},
    ]


async def test_insert_update_delete_asincroni(pg_url: str) -> None:
    db: AsyncConnection = Database(pg_url).connect_async()
    try:
        await db.execute("CREATE TABLE note (id SERIAL PRIMARY KEY, testo TEXT)")
        assert await db.insert("note", {"testo": "a"}) == 1
        assert await db.update("note", {"testo": "b"}, {"id": 1}) == 1
        assert await db.fetch_value("SELECT testo FROM note") == "b"
        assert await db.delete("note", {"id": 1}) == 1
    finally:
        await db.rollback()
        await db.aclose()


def test_inspect_e_reflect_ricreano_le_stesse_tabelle(pg: Connection, pg_url: str) -> None:
    schema = Schema(pg, "postgresql")
    crea_tabelle(schema, "C")
    with schema.table("users") as table:
        table.comment("Gli utenti")
    pg.commit()
    nome_copia = f"copia_{uuid.uuid4().hex[:8]}"
    copia = Database(pg_url).connect()
    copia.execute(f'CREATE SCHEMA "{nome_copia}"')
    copia.execute(f'SET search_path TO "{nome_copia}"')
    try:
        destinazione = Schema(copia, "postgresql")
        for nome in ("teams", "users", "posts", "tags"):
            tabella = reflect(schema.inspect(nome), schema.dialect)
            if nome == "teams":  # riferimento circolare: la chiave verso users dopo
                tabella.operations = [o for o in tabella.operations if o.kind != "foreign"]
            destinazione.dialect.create(tabella)
        with destinazione.table("teams") as table:
            table.foreign("capo_id").references("users")
        for nome in ("teams", "users", "posts", "tags"):
            assert destinazione.inspect(nome) == schema.inspect(nome)
        info = schema.inspect("users")
        assert info.comment == "Gli utenti"
        assert info.column("stato").default == "'attivo'::character varying"
        assert schema.dialect.abstract_type(info.column("id")) == ("big_increments", {})
    finally:
        copia.rollback()
        copia.execute(f'DROP SCHEMA IF EXISTS "{nome_copia}" CASCADE')
        copia.commit()
        copia.raw.close()


def test_da_sqlite_a_postgresql_e_ritorno(pg: Connection) -> None:
    lite = sqlite_vuoto()
    crea_tabelle(Schema(lite, "sqlite"), "NOCASE")
    riempi(lite)
    sql = "\n".join(DataExporter(lite, "sqlite").export(dialect="postgresql"))
    assert sql.startswith("-- remige: dialect=postgresql")

    DataImporter(pg, "postgresql").run(sql)
    attesi = [
        {"id": 1, "email": "ada@x.it", "stato": "attivo", "credito": Decimal("0.00"), "admin": True,
         "avatar": b"\x00\xff", "team_id": 1, "nome": "Ada"},
        {"id": 2, "email": "bob@x.it", "stato": "sospeso", "credito": Decimal("1.50"), "admin": False,
         "avatar": None, "team_id": None, "nome": "O'Brien"},
    ]  # fmt: skip
    assert pg.fetch_all(UTENTI) == attesi
    assert pg.fetch_value("SELECT slug FROM posts") == "ciao; mondo"
    pg.insert("users", {"email": "nuovo@x.it", "nome": "Nuovo"})  # il contatore riparte da 3
    assert pg.fetch_value("SELECT max(id) FROM users") == 3
    pg.commit()

    ritorno = "\n".join(DataExporter(pg, "postgresql").export(dialect="sqlite"))
    copia = sqlite_vuoto()
    DataImporter(copia, "sqlite").run(ritorno)
    righe = copia.fetch_all(UTENTI)
    assert [riga["email"] for riga in righe] == ["ada@x.it", "bob@x.it", "nuovo@x.it"]
    assert righe[0]["admin"] == 1 and righe[0]["avatar"] == b"\x00\xff"
    copia.insert("users", {"email": "altro@x.it", "nome": "Altro"})
    assert copia.fetch_value("SELECT max(id) FROM users") == 4
    with pytest.raises(sqlite3.IntegrityError):  # i vincoli sono arrivati fin qui
        copia.insert("posts", {"user_id": 99, "titolo": "x"})
    lite.raw.close()
    copia.raw.close()


def test_un_file_per_tabella_con_chiavi_circolari(pg: Connection) -> None:
    """teams e users si riferiscono a vicenda: su PostgreSQL le chiavi arrivano nell'ultimo file."""
    lite = sqlite_vuoto()
    crea_tabelle(Schema(lite, "sqlite"), "NOCASE")
    riempi(lite)
    file = [
        (nome, "\n".join(righe)) for nome, righe in DataExporter(lite, "sqlite").export_files("postgresql")
    ]
    assert [nome for nome, _ in file][-1] == "005_foreign_keys.sql"
    DataImporter(pg, "postgresql").run_scripts(file)
    assert pg.fetch_value("SELECT capo_id FROM teams") == 1
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        pg.insert("posts", {"user_id": 99, "titolo": "x"})
    pg.rollback()

    ritorno = DataExporter(pg, "postgresql").export_files("sqlite")
    copia = sqlite_vuoto()
    DataImporter(copia, "sqlite").run_scripts([(nome, "\n".join(righe)) for nome, righe in ritorno])
    assert copia.fetch_value("SELECT capo_id FROM teams") == 1
    lite.raw.close()
    copia.raw.close()


def test_import_per_un_altro_database_si_ferma(pg: Connection) -> None:
    lite = sqlite_vuoto()
    lite.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    sql = "\n".join(DataExporter(lite, "sqlite").export())
    with pytest.raises(Exception, match="SQL per sqlite, ma il database è postgresql"):
        DataImporter(pg, "postgresql").run(sql)
    assert not Schema(pg, "postgresql").has_table("t")
    lite.raw.close()


def progetto(url: str, cartella: Path) -> Application:
    config = Config(
        {
            "DATABASE_URL": url,
            "MIGRATIONS_PATH": str(cartella / "migrations"),
            "SEEDERS_PATH": str(cartella / "seeders"),
        }
    )
    return Application(providers=[DatabaseProvider], config=config)


MIGRAZIONE = """\
from remige.modules.database import Connection, Migration


class CreaStati(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("stati") as table:
            table.id()
            table.string("nome", 40).unique()
            table.boolean("finale").default(False)
        db.insert("stati", [{"nome": "bozza"}, {"nome": "pubblicato", "finale": True}])

    def down(self, db: Connection) -> None:
        with self.schema.table("stati") as table:
            table.drop()
"""


def test_script_di_installazione_da_sqlite_per_postgresql(pg_url: str, tmp_path: Path) -> None:
    (tmp_path / "migrations").mkdir()
    (tmp_path / "migrations" / "2026_01_01_000000_crea_stati.py").write_text(MIGRAZIONE, encoding="utf-8")
    sviluppo = progetto(f"sqlite:///{tmp_path / 'dev.db'}", tmp_path)
    assert sviluppo.console.run(["migrate"]) == 0
    file = tmp_path / "install.sql"
    comando = ["migrate", "--pretend", "--output", str(file), "--dialect", "postgresql"]
    assert sviluppo.console.run(comando) == 0
    assert 'INSERT INTO "stati" ("nome", "finale") VALUES (\'pubblicato\', TRUE)' in file.read_text()

    produzione = progetto(pg_url, tmp_path)
    assert produzione.console.run(["db:import", str(file)]) == 0
    with produzione.scope():
        migrator = produzione.resolve(Migrator)
        assert migrator.ran() == {"2026_01_01_000000_crea_stati": 1}
        assert migrator.db.fetch_all("SELECT nome, finale FROM stati ORDER BY id") == [
            {"nome": "bozza", "finale": False},
            {"nome": "pubblicato", "finale": True},
        ]
        rollback = tmp_path / "rollback.sql"
    assert produzione.console.run(["migrate:rollback", "--pretend", "--output", str(rollback)]) == 0
    assert 'DROP TABLE "stati";' in rollback.read_text()


def test_schema_import_dal_database_e_da_un_file(pg_url: str, pg: Connection, tmp_path: Path) -> None:
    crea_tabelle(Schema(pg, "postgresql"), "C")
    pg.commit()
    app = progetto(pg_url, tmp_path)
    with app.scope():
        migrator = app.resolve(Migrator)
        file, tabelle, registrata = migrator.generate("crea_tabelle")
        assert tabelle == ["teams", "users", "posts", "tags"] and registrata
        sorgente = file.read_text()
        assert 'table.foreign("capo_id").references("users")' in sorgente
        assert 'table.string("slug").stored_as("lower((titolo)::text)")' not in sorgente

        sql = tmp_path / "legacy.sql"
        sql.write_text(
            "CREATE TABLE prodotti (id bigserial PRIMARY KEY, nome text NOT NULL DEFAULT 'x', "
            "prezzo numeric(8,2) CHECK (prezzo > 0), creato timestamptz DEFAULT now());\n"
            "CREATE INDEX prodotti_nome ON prodotti USING hash (nome);\n",
            encoding="utf-8",
        )
        file, tabelle, registrata = migrator.generate("crea_prodotti", file=sql)
        assert (tabelle, registrata) == (["prodotti"], False)
        sorgente = file.read_text()
        assert 'table.index("nome", name="prodotti_nome", algorithm="hash")' in sorgente
        assert 'table.datetime_tz("creato").nullable().use_current()' in sorgente
        assert not Schema(migrator.db, "postgresql").has_table("prodotti")  # il file non tocca il database

        sql.write_text("CREATE TABLE rotta (", encoding="utf-8")
        with pytest.raises(MigrationError, match="legacy.sql"):
            migrator.generate("rotta", file=sql)


def test_seeder_dalle_righe_di_una_tabella(pg_url: str, tmp_path: Path) -> None:
    (tmp_path / "migrations").mkdir()
    (tmp_path / "migrations" / "2026_01_01_000000_crea_stati.py").write_text(MIGRAZIONE, encoding="utf-8")
    app = progetto(pg_url, tmp_path)
    assert app.console.run(["migrate"]) == 0
    assert app.console.run(["make:seeder", "StatiSeeder", "--from-table", "stati"]) == 0
    sorgente = (tmp_path / "seeders" / "stati_seeder.py").read_text()
    assert '{"id": 2, "nome": "pubblicato", "finale": True}' in sorgente

    with app.scope():
        db = app.resolve(Connection)
        db.execute("DELETE FROM stati")
        db.commit()
    assert app.console.run(["db:seed", "--class", "StatiSeeder"]) == 0
    with app.scope():
        db = app.resolve(Connection)
        db.insert("stati", {"nome": "archiviato"})  # sync_auto_increment: il contatore è dopo il 2
        assert db.fetch_value("SELECT id FROM stati WHERE nome = 'archiviato'") == 3
        db.commit()
