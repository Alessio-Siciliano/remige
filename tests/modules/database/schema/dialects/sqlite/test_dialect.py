"""La SQLiteDialect (con TableRebuilder): creazione, modifiche dirette e ricostruzione delle tabelle."""

from __future__ import annotations

import enum
import sqlite3
from datetime import date, datetime, time
from decimal import Decimal

import pytest

from remige import MigrationError
from remige.modules.database import Expression, IntegrityError, NotNullViolation, Schema, UniqueViolation

from ...conftest import Registro, definizione


@pytest.fixture
def prodotti(schema: Schema) -> Schema:
    with schema.create("prodotti") as table:
        table.id()
        table.integer("a")
        table.big_integer("b")
        table.small_integer("c")
        table.boolean("d").default(True)
        table.string("e", 50).nullable()
        table.char("f", 2).default("it")
        table.text("g").nullable().comment("ignorato")
        table.decimal("h", 10, 2).default(Decimal("1.50"))
        table.float("i").default(0.5)
        table.date("j").default(date(2026, 1, 2))
        table.time("k").default(time(9, 30))
        table.datetime("l").use_current()
        table.datetime_tz("m").default(datetime(2026, 1, 2, 3, 4, 5))
        table.json("n").default({"a": [1, 2]})
        table.uuid("o").nullable()
        table.binary("p").default(b"\x00\xff")
        table.foreign_id("q").nullable()
        table.comment("ignorato: SQLite non ha commenti")
    return schema


def test_create_scrive_la_tabella(prodotti: Schema, db: Registro) -> None:
    assert definizione(db, "prodotti") == (
        'CREATE TABLE "prodotti" (\n'
        '    "id" INTEGER PRIMARY KEY AUTOINCREMENT,\n'
        '    "a" INTEGER NOT NULL,\n'
        '    "b" BIGINT NOT NULL,\n'
        '    "c" SMALLINT NOT NULL,\n'
        '    "d" BOOLEAN NOT NULL DEFAULT 1,\n'
        '    "e" VARCHAR(50),\n'
        "    \"f\" CHAR(2) NOT NULL DEFAULT 'it',\n"
        '    "g" TEXT,\n'
        '    "h" NUMERIC(10, 2) NOT NULL DEFAULT 1.50,\n'
        '    "i" REAL NOT NULL DEFAULT 0.5,\n'
        "    \"j\" DATE NOT NULL DEFAULT '2026-01-02',\n"
        "    \"k\" TIME NOT NULL DEFAULT '09:30:00',\n"
        '    "l" DATETIME NOT NULL DEFAULT (CURRENT_TIMESTAMP),\n'
        "    \"m\" DATETIME NOT NULL DEFAULT '2026-01-02 03:04:05',\n"
        '    "n" TEXT NOT NULL DEFAULT \'{"a": [1, 2]}\',\n'
        '    "o" CHAR(36),\n'
        "    \"p\" BLOB NOT NULL DEFAULT X'00ff',\n"
        '    "q" BIGINT\n'
        ")"
    )
    db.execute("INSERT INTO prodotti (a, b, c) VALUES (1, 2, 3)")
    riga = db.fetch_one("SELECT d, f, h, i, j, n, p FROM prodotti")
    assert riga == {
        "d": 1,
        "f": "it",
        "h": 1.5,
        "i": 0.5,
        "j": "2026-01-02",
        "n": '{"a": [1, 2]}',
        "p": b"\x00\xff",
    }


class Stato(enum.Enum):
    BOZZA = "bozza"


@pytest.mark.parametrize(
    ("valore", "letterale"),
    [
        ("l'altro", "'l''altro'"),
        (None, "NULL"),
        (False, "0"),
        (-3, "-3"),
        (Stato.BOZZA, "'bozza'"),
        ([1], "'[1]'"),
        (Expression("1 + 1"), "(1 + 1)"),
    ],
)
def test_i_default(schema: Schema, db: Registro, valore: object, letterale: str) -> None:
    with schema.create("t") as table:
        table.text("x").nullable().default(valore)
    assert f'"x" TEXT DEFAULT {letterale}' in definizione(db, "t")


@pytest.mark.parametrize("valore", [float("nan"), Decimal("Infinity"), object()])
def test_i_default_che_non_si_possono_scrivere(schema: Schema, valore: object) -> None:
    with pytest.raises(MigrationError, match="non valido|Non so scrivere"), schema.create("t") as table:
        table.text("x").default(valore)


def test_create_con_indici_e_chiavi(schema: Schema, db: Registro) -> None:
    with schema.create("teams") as table:
        table.id()
    with schema.create("righe") as table:
        table.integer("ordine").primary()
        table.foreign_id("team_id").references("teams").cascade_on_delete()
        table.string("codice").unique()
        table.string("nome").index("righe_per_nome")
        table.integer("a")
        table.integer("b")
        table.unique(["a", "b"])
        table.index("a")
        table.foreign(["a", "b"], "chiave_doppia").references("altra", ["x", "y"]).on_update("cascade")
    assert definizione(db, "righe") == (
        'CREATE TABLE "righe" (\n'
        '    "ordine" INTEGER NOT NULL,\n'
        '    "team_id" BIGINT NOT NULL,\n'
        '    "codice" VARCHAR(255) NOT NULL,\n'
        '    "nome" VARCHAR(255) NOT NULL,\n'
        '    "a" INTEGER NOT NULL,\n'
        '    "b" INTEGER NOT NULL,\n'
        '    CONSTRAINT "righe_pkey" PRIMARY KEY ("ordine"),\n'
        '    CONSTRAINT "righe_team_id_foreign" FOREIGN KEY ("team_id") '
        'REFERENCES "teams" ("id") ON DELETE CASCADE,\n'
        '    CONSTRAINT "chiave_doppia" FOREIGN KEY ("a", "b") '
        'REFERENCES "altra" ("x", "y") ON UPDATE CASCADE\n'
        ")"
    )
    indici = db.fetch_all("SELECT name, sql FROM sqlite_master WHERE type = 'index' ORDER BY name")
    assert [i["sql"] for i in indici if i["sql"]] == [
        'CREATE UNIQUE INDEX "righe_a_b_unique" ON "righe" ("a", "b")',
        'CREATE INDEX "righe_a_index" ON "righe" ("a")',
        'CREATE UNIQUE INDEX "righe_codice_unique" ON "righe" ("codice")',
        'CREATE INDEX "righe_per_nome" ON "righe" ("nome")',
    ]


def test_create_con_chiave_primaria_su_piu_colonne(schema: Schema, db: Registro) -> None:
    with schema.create("righe") as table:
        table.integer("ordine")
        table.integer("riga")
        table.primary(["ordine", "riga"], "pk_righe")
    assert 'CONSTRAINT "pk_righe" PRIMARY KEY ("ordine", "riga")' in definizione(db, "righe")


def test_create_sbagliate(schema: Schema) -> None:
    with pytest.raises(MigrationError, match="non ha colonne"), schema.create("t"):
        pass
    with pytest.raises(MigrationError, match="change"), schema.create("t") as table:
        table.integer("x").change()
    with pytest.raises(MigrationError, match="references"), schema.create("t") as table:
        table.integer("x")
        table.foreign("x")
    with pytest.raises(MigrationError, match="Tipo 'geometria'"), schema.create("t") as table:
        table.column("x", "geometria")


def test_un_errore_nel_blocco_non_crea_nulla(schema: Schema) -> None:
    with pytest.raises(RuntimeError), schema.create("t") as table:
        table.integer("x")
        raise RuntimeError("interrotto")
    assert not schema.has_table("t")


# --- lettura, eliminazione, rinomina ------------------------------------------------------


def test_lettura_eliminazione_e_rinomina(schema: Schema, db: Registro) -> None:
    assert not schema.has_table("users") and schema.columns("users") == []
    with schema.create("users") as table:
        table.id()
        table.string("email")
    assert schema.has_table("USERS")  # SQLite non distingue maiuscole e minuscole
    assert schema.columns("users") == ["id", "email"]
    assert schema.has_column("users", "EMAIL") and not schema.has_column("users", "nome")
    with schema.table("users") as table:
        table.rename("utenti")
    assert schema.has_table("utenti") and not schema.has_table("users")
    with schema.table("utenti") as table:
        table.drop()
    with schema.table("utenti") as table:
        table.drop_if_exists()
    with pytest.raises(sqlite3.OperationalError), schema.table("utenti") as table:
        table.drop()


# --- modifiche dirette (ALTER TABLE) ------------------------------------------------------


@pytest.fixture
def utenti(schema: Schema, db: Registro) -> Schema:
    with schema.create("teams") as table:
        table.id()
    with schema.create("users") as table:
        table.id()
        table.string("email").unique()
        table.string("nome").nullable()
    db.execute("INSERT INTO teams DEFAULT VALUES")
    db.execute("INSERT INTO users (email, nome) VALUES ('ada@example.com', 'Ada')")
    db.sql.clear()
    return schema


def test_aggiungere_colonne_senza_ricostruire(utenti: Schema, db: Registro) -> None:
    with utenti.table("users") as table:
        table.integer("eta").nullable().index()
        table.boolean("attivo").default(True)
        table.foreign_id("team_id").nullable().references("teams").null_on_delete()
        table.string("codice").nullable().unique("users_codice")
    assert [sql for sql in db.sql if not sql.startswith("SELECT")] == [
        'ALTER TABLE "users" ADD COLUMN "eta" INTEGER',
        'CREATE INDEX "users_eta_index" ON "users" ("eta")',
        'ALTER TABLE "users" ADD COLUMN "attivo" BOOLEAN NOT NULL DEFAULT 1',
        'ALTER TABLE "users" ADD COLUMN "team_id" BIGINT CONSTRAINT "users_team_id_foreign" '
        'REFERENCES "teams" ("id") ON DELETE SET NULL',
        'ALTER TABLE "users" ADD COLUMN "codice" VARCHAR(255)',
        'CREATE UNIQUE INDEX "users_codice" ON "users" ("codice")',
    ]
    assert db.fetch_one("SELECT eta, attivo FROM users") == {"eta": None, "attivo": 1}
    [chiave] = db.fetch_all("SELECT * FROM pragma_foreign_key_list('users')")
    assert (chiave["table"], chiave["from"], chiave["on_delete"]) == ("teams", "team_id", "SET NULL")


def test_rinominare_colonne_e_indici(utenti: Schema, db: Registro) -> None:
    db.execute("CREATE INDEX IF NOT EXISTS main.users_per_nome ON users (nome)")
    with utenti.table("users") as table:
        table.rename_column("email", "mail")
        table.rename_index("users_email_unique", "users_mail_unique")
        table.rename_index("users_per_nome", "per_nome")
        table.index(["nome", "mail"])
        table.drop_index(["nome", "mail"])
        table.drop_unique("users_mail_unique")
    assert utenti.columns("users") == ["id", "mail", "nome"]
    assert definizione(db, "per_nome") == 'CREATE INDEX "per_nome" ON users (nome)'
    assert definizione(db, "users_mail_unique") == "None"
    assert not any("__remige_tmp" in sql for sql in db.sql)  # niente ricostruzioni


def test_rinominare_un_indice_che_non_si_puo(utenti: Schema, db: Registro) -> None:
    with pytest.raises(MigrationError, match="non esiste"), utenti.table("users") as table:
        table.rename_index("inesistente", "nuovo")
    db.execute("CREATE TABLE codici (codice TEXT UNIQUE)")
    with pytest.raises(MigrationError, match="vincolo"), utenti.table("codici") as table:
        table.rename_index("sqlite_autoindex_codici_1", "nuovo")


# --- ricostruzione ---------------------------------------------------------------------


def test_aggiungere_colonne_che_richiedono_la_ricostruzione(utenti: Schema, db: Registro) -> None:
    with utenti.table("users") as table:
        table.datetime("creato").use_current()
        table.integer("lunghezza").stored_as("length(email)")
        table.integer("numero").default(0)
    assert any(sql.startswith('CREATE TABLE "__remige_tmp_users"') for sql in db.sql)
    riga = db.fetch_one("SELECT email, nome, lunghezza, numero, creato IS NOT NULL AS c FROM users")
    assert riga == {"email": "ada@example.com", "nome": "Ada", "lunghezza": 15, "numero": 0, "c": 1}


def test_una_colonna_not_null_senza_default_su_una_tabella_piena_fallisce(utenti: Schema) -> None:
    with pytest.raises(NotNullViolation) as caught, utenti.table("users") as table:
        table.integer("obbligatoria")
    # la tabella vera, non quella provvisoria della ricostruzione: come su PostgreSQL
    assert str(caught.value) == "Valore obbligatorio mancante in users.obbligatoria."
    assert (caught.value.table, caught.value.columns) == ("users", ("obbligatoria",))
    assert isinstance(caught.value.__cause__, sqlite3.IntegrityError)  # quella del driver


def test_una_chiave_primaria_su_valori_ripetuti_nomina_la_tabella(utenti: Schema, db: Registro) -> None:
    db.execute("INSERT INTO users (email, nome) VALUES ('bob@example.com', 'Ada')")
    with pytest.raises(UniqueViolation) as caught, utenti.table("users") as table:
        table.drop_primary()
        table.primary(["nome"])
    assert (caught.value.table, caught.value.columns) == ("users", ("nome",))


def test_un_check_che_le_righe_non_rispettano_nomina_la_tabella(utenti: Schema) -> None:
    # SQLite non dice la tabella di un CHECK: è quella in ricostruzione
    with pytest.raises(IntegrityError) as caught, utenti.table("users") as table:
        table.check("length(nome) > 3", name="nome_lungo")
    assert type(caught.value) is IntegrityError
    assert str(caught.value) == "Vincolo di integrità violato nella tabella users (vincolo nome_lungo)."
    assert (caught.value.table, caught.value.constraint) == ("users", "nome_lungo")


def test_aggiungere_una_chiave_che_si_incrementa(schema: Schema, db: Registro) -> None:
    db.execute("CREATE TABLE note (testo TEXT)")
    db.execute("INSERT INTO note VALUES ('a'), ('b')")
    with schema.table("note") as table:
        table.id()
    assert db.fetch_all("SELECT id, testo FROM note ORDER BY id") == [
        {"id": 1, "testo": "a"},
        {"id": 2, "testo": "b"},
    ]


def test_change_conserva_tutto_il_resto(schema: Schema, db: Registro) -> None:
    db.execute("CREATE TABLE teams (id INTEGER PRIMARY KEY)")
    db.execute(
        """
        CREATE TABLE [users] (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            `email` TEXT NOT NULL /* un commento */ COLLATE NOCASE UNIQUE,
            "prezzo" TEXT DEFAULT -1 CHECK (prezzo <> '' OR prezzo || 'x' <= 'z'),
            team_id INTEGER CONSTRAINT fk_team REFERENCES teams (id) ON DELETE CASCADE NOT DEFERRABLE,
            doppio INTEGER GENERATED ALWAYS AS (id * 2) VIRTUAL,
            triplo AS (id * 3),
            nota TEXT CONSTRAINT nota_piena NOT NULL DEFAULT 'x' COLLATE BINARY,
            CHECK (length(email) > 3)
        )
        """
    )
    db.execute("CREATE INDEX users_prezzo ON users (prezzo) WHERE prezzo IS NOT NULL")
    db.execute(
        "CREATE TRIGGER pulisci AFTER DELETE ON users BEGIN DELETE FROM teams WHERE id = old.team_id; END"
    )
    db.execute("CREATE VIEW mail AS SELECT email FROM users")
    db.execute("INSERT INTO teams VALUES (1)")
    db.execute("INSERT INTO users (email, prezzo, team_id) VALUES ('ada@example.com', ' 12 ', 1)")
    db.execute("DELETE FROM users")
    db.execute("INSERT INTO users (email, prezzo, team_id) VALUES ('ada@example.com', ' 12 ', 1)")
    with schema.table("users") as table:
        table.integer("prezzo").nullable().change().using("trim(prezzo)")
        table.string("nota", 20).nullable().change()
        table.foreign_id("team_id").change()
    assert definizione(db, "users") == (
        'CREATE TABLE "users" (\n'
        "    id INTEGER PRIMARY KEY AUTOINCREMENT,\n"
        "    `email` TEXT NOT NULL /* un commento */ COLLATE NOCASE UNIQUE,\n"
        "    \"prezzo\" INTEGER CHECK (prezzo <> '' OR prezzo || 'x' <= 'z'),\n"
        '    "team_id" BIGINT NOT NULL '
        "CONSTRAINT fk_team REFERENCES teams (id) ON DELETE CASCADE NOT DEFERRABLE,\n"
        "    doppio INTEGER GENERATED ALWAYS AS (id * 2) VIRTUAL,\n"
        "    triplo AS (id * 3),\n"
        '    "nota" VARCHAR(20),\n'
        "    CHECK (length(email) > 3)\n"
        ")"
    )
    assert db.fetch_one("SELECT id, prezzo, doppio, triplo, nota FROM users") == {
        "id": 2,
        "prezzo": 12,
        "doppio": 4,
        "triplo": 6,
        "nota": "x",
    }
    assert definizione(db, "users_prezzo").startswith("CREATE INDEX users_prezzo")
    assert definizione(db, "pulisci").startswith("CREATE TRIGGER pulisci")
    assert db.fetch_all("SELECT * FROM mail") == [{"email": "ada@example.com"}]
    assert db.fetch_value("SELECT seq FROM sqlite_sequence WHERE name = 'users'") == 2
    db.execute("INSERT INTO users (email, team_id) VALUES ('bob@example.com', 1)")
    assert db.fetch_value("SELECT max(id) FROM users") == 3  # il contatore non riparte


def test_change_verso_una_chiave_che_si_incrementa(schema: Schema, db: Registro) -> None:
    db.execute("CREATE TABLE a (id BIGINT, nome TEXT, PRIMARY KEY (id ASC))")
    db.execute("CREATE TABLE b (id BIGINT PRIMARY KEY, nome TEXT)")
    db.execute("CREATE TABLE c (id BIGINT, nome TEXT, PRIMARY KEY (id, nome))")
    for tabella in ("a", "b"):
        db.execute(f"INSERT INTO {tabella} VALUES (7, 'x')")
        with schema.table(tabella) as table:
            table.id().change()
        assert definizione(db, tabella) == (
            f'CREATE TABLE "{tabella}" (\n    "id" INTEGER PRIMARY KEY AUTOINCREMENT,\n    nome TEXT\n)'
        )
        db.execute(f"INSERT INTO {tabella} (nome) VALUES ('y')")
        assert db.fetch_value(f"SELECT max(id) FROM {tabella}") == 8
    with (
        pytest.raises(sqlite3.OperationalError, match="more than one primary key"),
        schema.table("c") as table,
    ):
        table.id().change()


def test_le_opzioni_della_tabella_restano(schema: Schema, db: Registro) -> None:
    db.execute("CREATE TABLE k (chiave TEXT PRIMARY KEY, valore INTEGER) WITHOUT ROWID, STRICT")
    with schema.table("k") as table:
        table.text("valore").nullable().change()
    assert definizione(db, "k").endswith(") WITHOUT ROWID, STRICT")


def test_drop_column_toglie_indici_e_vincoli_che_la_usano(schema: Schema, db: Registro) -> None:
    db.execute(
        "CREATE TABLE t (a INTEGER, b INTEGER, c INTEGER, d INTEGER, "
        "CONSTRAINT uniche UNIQUE (a, b), CHECK (b > 0), CONSTRAINT b CHECK (c > 0))"
    )
    db.execute("CREATE INDEX t_b ON t (b)")
    db.execute("CREATE INDEX t_parziale ON t (c) WHERE b > 0")
    db.execute("CREATE INDEX t_c ON t (c)")
    db.execute("INSERT INTO t VALUES (1, 2, 3, 4)")
    with schema.table("t") as table:
        table.drop_column("b", "d")
    assert (
        definizione(db, "t")
        == 'CREATE TABLE "t" (\n    a INTEGER,\n    c INTEGER,\n    CONSTRAINT b CHECK (c > 0)\n)'
    )
    indici = db.fetch_all("SELECT name FROM sqlite_master WHERE type = 'index'")
    assert indici == [{"name": "t_c"}]
    assert db.fetch_all("SELECT * FROM t") == [{"a": 1, "c": 3}]
    with pytest.raises(MigrationError, match="'z' non esiste"), schema.table("t") as table:
        table.drop_column("z")


def test_chiavi_primarie(schema: Schema, db: Registro) -> None:
    db.execute("CREATE TABLE a (id INTEGER CONSTRAINT pk PRIMARY KEY AUTOINCREMENT, nome TEXT)")
    db.execute("CREATE TABLE b (id INTEGER, riga INTEGER, PRIMARY KEY (id, riga))")
    db.execute("CREATE TABLE c (id INTEGER NOT NULL)")
    with schema.table("a") as table:
        table.drop_primary()
    with schema.table("b") as table:
        table.drop_primary()
        table.primary("riga")
    assert definizione(db, "a") == 'CREATE TABLE "a" (\n    id INTEGER,\n    nome TEXT\n)'
    assert definizione(db, "b").endswith('CONSTRAINT "b_pkey" PRIMARY KEY ("riga")\n)')
    with pytest.raises(MigrationError, match="non ha una chiave primaria"), schema.table("c") as table:
        table.drop_primary()


def test_chiavi_esterne(schema: Schema, db: Registro) -> None:
    db.execute("CREATE TABLE p (id INTEGER PRIMARY KEY, x INTEGER, y INTEGER, UNIQUE (x, y))")
    db.execute(
        "CREATE TABLE f (a INTEGER CONSTRAINT fa REFERENCES p, b INTEGER REFERENCES p (id), "
        "x INTEGER, y INTEGER, z INTEGER, CHECK (x > 0), "
        "CONSTRAINT fxy FOREIGN KEY (x, y) REFERENCES p (x, y), FOREIGN KEY (z) REFERENCES p (id))"
    )
    with schema.table("f") as table:
        table.drop_foreign("fa")  # in linea, per nome
        table.drop_foreign(["b"])  # in linea, per colonna
        table.drop_foreign("FXY")  # di tabella, per nome
        table.drop_foreign(["z"])  # di tabella, per colonne
        table.foreign("x").references("p").cascade_on_delete()
    assert definizione(db, "f") == (
        'CREATE TABLE "f" (\n    a INTEGER,\n    b INTEGER,\n    x INTEGER,\n    y INTEGER,\n    z INTEGER,\n'
        "    CHECK (x > 0),\n"
        '    CONSTRAINT "f_x_foreign" FOREIGN KEY ("x") REFERENCES "p" ("id") ON DELETE CASCADE\n)'
    )
    with pytest.raises(MigrationError, match="'nessuna' non esiste"), schema.table("f") as table:
        table.drop_foreign("nessuna")


def test_piu_modifiche_diventano_una_sola_ricostruzione(utenti: Schema, db: Registro) -> None:
    with utenti.table("users") as table:
        table.text("nome").change()
        table.drop_column("email")
        table.rename_column("nome", "nominativo")  # diretta: chiude la prima ricostruzione
        table.text("nominativo").nullable().change()
    assert sum(sql.startswith('CREATE TABLE "__remige_tmp_users"') for sql in db.sql) == 2
    assert utenti.columns("users") == ["id", "nominativo"]


def test_ricostruire_una_tabella_che_non_esiste(schema: Schema) -> None:
    with pytest.raises(MigrationError, match="'fantasma' non esiste"), schema.table("fantasma") as table:
        table.drop_column("x")


def test_legacy_alter_table_torna_com_era(utenti: Schema, db: Registro) -> None:
    db.execute("PRAGMA legacy_alter_table = ON")
    with utenti.table("users") as table:
        table.string("nome", 100).nullable().change()
    assert db.fetch_value("PRAGMA legacy_alter_table") == 1
    db.execute("PRAGMA legacy_alter_table = OFF")
    with utenti.table("users") as table:
        table.text("email").change()
    assert db.fetch_value("PRAGMA legacy_alter_table") == 0


def test_senza_autoincrement_il_contatore_non_si_tocca(schema: Schema, db: Registro) -> None:
    db.execute("CREATE TABLE a (id INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT)")
    db.execute("CREATE TABLE b (id INTEGER PRIMARY KEY, nome TEXT)")
    db.execute("INSERT INTO a (nome) VALUES ('x')")
    with schema.table("b") as table:
        table.drop_column("nome")
    with schema.table("a") as table:
        table.integer("id").change()  # niente più AUTOINCREMENT: il contatore se ne va
    assert db.fetch_all("SELECT * FROM sqlite_sequence") == []
    assert (
        definizione(db, "a") == 'CREATE TABLE "a" (\n    "id" INTEGER NOT NULL PRIMARY KEY,\n    nome TEXT\n)'
    )


def test_collation_e_ricostruzioni_particolari(schema: Schema, db: Registro) -> None:
    db.execute("CREATE TABLE p (id INTEGER PRIMARY KEY)")
    db.execute("CREATE TABLE solo (x INTEGER)")
    db.execute("INSERT INTO solo VALUES (1)")
    with schema.table("solo") as table:
        table.drop_column("x")  # nessuna colonna in comune: niente da copiare
        table.string("nome").collation("NOCASE").default(Expression("'anonimo'"))
        table.foreign_id("p_id").default(Expression("1")).references("p")
    assert definizione(db, "solo") == (
        'CREATE TABLE "solo" (\n'
        '    "nome" VARCHAR(255) NOT NULL DEFAULT (\'anonimo\') COLLATE "NOCASE",\n'
        '    "p_id" BIGINT NOT NULL DEFAULT (1),\n'
        '    CONSTRAINT "solo_p_id_foreign" FOREIGN KEY ("p_id") REFERENCES "p" ("id")\n'
        ")"
    )
    assert db.fetch_all("SELECT * FROM solo") == []


def test_togliere_chiavi_in_linea_accanto_ad_altri_vincoli(schema: Schema, db: Registro) -> None:
    db.execute("CREATE TABLE p (id INTEGER PRIMARY KEY)")
    db.execute(
        "CREATE TABLE f (id INTEGER NOT NULL PRIMARY KEY, a INTEGER NOT NULL REFERENCES p, CHECK (a > 0))"
    )
    with schema.table("f") as table:
        table.drop_primary()
        table.drop_foreign(["a"])
    assert definizione(db, "f") == (
        'CREATE TABLE "f" (\n    id INTEGER NOT NULL,\n    a INTEGER NOT NULL,\n    CHECK (a > 0)\n)'
    )


# -- tipi, enum, CHECK, opzioni di tabella, indici, contatori e DROP COLUMN nativo --


def test_tipi_ed_enum(schema: Schema, db: Registro) -> None:
    with schema.create("t") as table:
        table.id().starting_value(1000)
        table.tiny_integer("a").default(1)
        table.medium_text("b").nullable()
        table.long_text("c").nullable()
        table.ip_address("d").nullable()
        table.mac_address("e").nullable()
        table.year("f").nullable()
        table.datetime("g", precision=3).nullable()  # SQLite non ha precisione: ignorata
        table.custom("h", "NUMERIC").nullable()
        table.enum("stato", ["bozza", "pubblicato"]).default("bozza")
    assert definizione(db, "t") == (
        'CREATE TABLE "t" (\n'
        '    "id" INTEGER PRIMARY KEY AUTOINCREMENT,\n'
        '    "a" TINYINT NOT NULL DEFAULT 1,\n'
        '    "b" TEXT,\n'
        '    "c" TEXT,\n'
        '    "d" VARCHAR(45),\n'
        '    "e" VARCHAR(17),\n'
        '    "f" INTEGER,\n'
        '    "g" DATETIME,\n'
        '    "h" NUMERIC,\n'
        "    \"stato\" VARCHAR(255) NOT NULL DEFAULT 'bozza' "
        "CONSTRAINT \"t_stato_check\" CHECK (\"stato\" IN ('bozza', 'pubblicato'))\n"
        ")"
    )
    db.execute("INSERT INTO t (stato) VALUES ('pubblicato')")
    assert db.fetch_value("SELECT id FROM t") == 1000
    with pytest.raises(IntegrityError) as caught:
        db.execute("INSERT INTO t (stato) VALUES ('altro')")
    assert caught.value.constraint == "t_stato_check"


def test_cambiare_un_enum_sostituisce_il_vincolo(schema: Schema, db: Registro) -> None:
    with schema.create("t") as table:
        table.integer("n").nullable()
        table.enum("stato", ["a", "b"])
    with schema.table("t") as table:
        table.enum("stato", ["a", "b", "c"]).change()
    sql = definizione(db, "t")
    assert sql.count("CHECK") == 1 and "'c'" in sql
    with schema.table("t") as table:
        table.string("stato").change()  # non più enum: il vincolo se ne va
    assert "CHECK" not in definizione(db, "t")


def test_opzioni(schema: Schema, db: Registro) -> None:
    with schema.create("k") as table:
        table.strict()
        table.without_rowid()
        table.unlogged()  # solo PostgreSQL: qui ignorata
        table.string("chiave").primary()
        table.decimal("prezzo").nullable()
        table.boolean("attivo").default(True)
        table.float("peso").nullable()
        table.binary("dati").nullable()
        table.custom("libero", "ANY").nullable()
    assert definizione(db, "k") == (
        'CREATE TABLE "k" (\n'
        '    "chiave" TEXT NOT NULL,\n'
        '    "prezzo" ANY,\n'
        '    "attivo" INTEGER NOT NULL DEFAULT 1,\n'
        '    "peso" REAL,\n'
        '    "dati" BLOB,\n'
        '    "libero" ANY,\n'
        '    CONSTRAINT "k_pkey" PRIMARY KEY ("chiave")\n'
        ") STRICT, WITHOUT ROWID"
    )
    with schema.table("k") as table:  # anche dopo, i tipi seguono la tabella STRICT
        table.string("nota").nullable()
    assert '"nota" TEXT' in definizione(db, "k")


def test_temporanea_e_if_not_exists(schema: Schema, db: Registro) -> None:
    with schema.create("t") as table:
        table.temporary()
        table.integer("a")
    assert db.sql[0].startswith('CREATE TEMPORARY TABLE "t"')
    with schema.create("u") as table:
        table.if_not_exists()
        table.integer("a").index()
    db.sql.clear()
    with schema.create("u") as table:  # c'è già: niente CREATE e niente indici
        table.if_not_exists()
        table.integer("a").index()
    assert [sql for sql in db.sql if not sql.startswith("SELECT")] == []


def test_check_e_drop_check(schema: Schema, db: Registro) -> None:
    db.execute(
        "CREATE TABLE t (a INTEGER CONSTRAINT a_pos CHECK (a > 0), b INTEGER, CONSTRAINT b_pos CHECK (b > 0))"
    )
    with schema.create("v") as table:
        table.integer("x")
        table.check("x < 10", "x_piccolo")
    assert 'CONSTRAINT "x_piccolo" CHECK (x < 10)' in definizione(db, "v")
    with schema.table("t") as table:
        table.check("a < b", "a_minore")
        table.drop_check("b_pos")
        table.drop_check("a_pos")
    assert definizione(db, "t") == (
        'CREATE TABLE "t" (\n    a INTEGER,\n    b INTEGER,\n    CONSTRAINT "a_minore" CHECK (a < b)\n)'
    )
    with pytest.raises(MigrationError, match="CHECK 'nessuno' non esiste"), schema.table("t") as table:
        table.drop_check("nessuno")


def test_indici(schema: Schema, db: Registro) -> None:
    db.execute("CREATE TABLE u (email TEXT, deleted_at TEXT)")
    with schema.table("u") as table:
        table.unique("email", where="deleted_at IS NULL")
        table.index(Expression("lower(email)"), "u_email_lower")
    assert definizione(db, "u_email_unique") == (
        'CREATE UNIQUE INDEX "u_email_unique" ON "u" ("email") WHERE deleted_at IS NULL'
    )
    assert definizione(db, "u_email_lower") == 'CREATE INDEX "u_email_lower" ON "u" (lower(email))'
    with pytest.raises(MigrationError, match="non ha metodi per gli indici"), schema.table("u") as table:
        table.index("email", algorithm="gin")
    with pytest.raises(MigrationError, match="spatial_index"), schema.table("u") as table:
        table.spatial_index("email")
    with pytest.raises(MigrationError, match="FTS5"), schema.table("u") as table:
        table.fulltext("email")


def test_drop_column_nativo(schema: Schema, db: Registro) -> None:
    db.execute(
        "CREATE TABLE t (id INTEGER PRIMARY KEY, a TEXT CHECK (a <> ''), b TEXT, c TEXT, CHECK (id > 0))"
    )
    db.execute("CREATE INDEX t_b ON t (b)")
    db.execute("INSERT INTO t VALUES (1, 'x', 'y', 'z')")
    db.sql.clear()
    with schema.table("t") as table:
        table.drop_column("a", "c")  # nessun indice o vincolo le usa: ALTER TABLE ... DROP COLUMN
    eseguite = [sql for sql in db.sql if not sql.startswith("SELECT")]
    assert eseguite == ['ALTER TABLE "t" DROP COLUMN "a"', 'ALTER TABLE "t" DROP COLUMN "c"']
    assert db.fetch_all("SELECT * FROM t") == [{"id": 1, "b": "y"}]
    db.sql.clear()
    with schema.table("t") as table:
        table.drop_column("b")  # ha un indice: la tabella si ricostruisce
    assert any(sql.startswith('CREATE TABLE "__remige_tmp_t"') for sql in db.sql)


@pytest.mark.parametrize(
    "tabella",
    [
        "CREATE TABLE t (id INTEGER, x INTEGER PRIMARY KEY)",
        "CREATE TABLE t (id INTEGER, x INTEGER UNIQUE)",
        "CREATE TABLE t (id INTEGER, x INTEGER REFERENCES p (id))",
        "CREATE TABLE t (id INTEGER, x INTEGER, CHECK (x > id))",
        "CREATE TABLE t (id INTEGER CHECK (id <> x), x INTEGER)",
    ],
)
def test_drop_column_che_richiede_la_ricostruzione(schema: Schema, db: Registro, tabella: str) -> None:
    db.execute("CREATE TABLE p (id INTEGER PRIMARY KEY)")
    db.execute(tabella)
    with schema.table("t") as table:
        table.drop_column("x")
    assert any(sql.startswith('CREATE TABLE "__remige_tmp_t"') for sql in db.sql)
    assert schema.columns("t") == ["id"]


def test_drop_column_dopo_una_ricostruzione_si_accoda(schema: Schema, db: Registro) -> None:
    db.execute("CREATE TABLE t (a INTEGER, b INTEGER)")
    db.sql.clear()
    with schema.table("t") as table:
        table.check("b > 0", "b_pos")
        table.drop_column("b")  # il CHECK appena aggiunto la usa: una sola ricostruzione
    assert sum(sql.startswith('CREATE TABLE "__remige_tmp_t"') for sql in db.sql) == 1
    assert schema.columns("t") == ["a"]


def test_starting_value_su_una_colonna_aggiunta(schema: Schema, db: Registro) -> None:
    db.execute("CREATE TABLE t (nome TEXT)")
    with schema.table("t") as table:
        table.increments("id").starting_value(50)
    db.execute("INSERT INTO t (nome) VALUES ('a')")
    assert db.fetch_value("SELECT id FROM t") == 50


def test_tables_e_drop_all_tables(schema: Schema, db: Registro) -> None:
    with schema.create("b") as table:
        table.id()
    with schema.create("a") as table:
        table.integer("x")
    db.execute("CREATE VIEW v AS SELECT * FROM a")
    assert schema.tables() == ["a", "b"]  # sqlite_sequence non conta
    assert schema.drop_all_tables() == ["a", "b"]
    assert db.fetch_all("SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'") == []


def test_versione_minima(db: Registro, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sqlite3, "sqlite_version_info", (3, 34, 1))
    monkeypatch.setattr(sqlite3, "sqlite_version", "3.34.1")
    with pytest.raises(MigrationError, match=r"SQLite 3\.35 o successivo \(questo Python ha la 3\.34\.1\)"):
        Schema(db, "sqlite").has_table("t")
