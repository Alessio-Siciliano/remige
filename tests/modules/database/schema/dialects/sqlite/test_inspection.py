"""La struttura di una tabella SQLite, letta dai ``PRAGMA`` e dal testo della ``CREATE TABLE``."""

from __future__ import annotations

from typing import Any

import pytest

from remige import MigrationError
from remige.modules.database import Expression, Schema
from remige.modules.database.schema import (
    CheckInfo,
    ColumnInfo,
    ForeignKeyInfo,
    IndexInfo,
    SQLiteDialect,
)
from remige.modules.database.schema.dialects.sqlite.inspection import abstract_type, index_parts

from ...conftest import Registro


@pytest.fixture
def figli(db: Registro, schema: Schema) -> Schema:
    db.execute("CREATE TABLE padri (a INTEGER, b INTEGER, PRIMARY KEY (a, b))")
    db.execute("CREATE TABLE zii (codice TEXT PRIMARY KEY)")
    db.execute(
        """CREATE TABLE Figli (
            id INTEGER NOT NULL,
            pa INTEGER, pb INTEGER,
            zio TEXT CONSTRAINT figli_zio_fk REFERENCES zii ON DELETE SET NULL ON UPDATE NO ACTION,
            zio2 TEXT REFERENCES zii (codice) ON UPDATE CASCADE,
            voto INTEGER CONSTRAINT voto_positivo CHECK (voto >= 0) DEFAULT 0,
            nome TEXT COLLATE NOCASE,
            x TEXT, y TEXT,
            somma INTEGER AS (voto + 1),
            CONSTRAINT figli_chiave PRIMARY KEY (id),
            CONSTRAINT figli_padre_fk FOREIGN KEY (PA, pb) REFERENCES padri ON DELETE RESTRICT,
            CHECK (voto < (100)),
            UNIQUE (x, y)
        )"""
    )
    db.execute("CREATE INDEX figli_expr ON Figli (lower(nome), voto DESC) WHERE voto > 0")
    db.execute('CREATE UNIQUE INDEX "figli_nome_u" ON Figli ("nome")')
    return schema


def test_la_tabella_mancante(schema: Schema) -> None:
    with pytest.raises(MigrationError, match="La tabella 'nessuna' non esiste."):
        schema.inspect("nessuna")


def test_colonne(figli: Schema) -> None:
    info = figli.inspect("figli")  # il nome si cerca senza maiuscole, e si legge com'è
    assert info.name == "Figli"
    assert info.primary == ["id"] and info.primary_name == "figli_chiave"
    assert info.column("id") == ColumnInfo("id", "INTEGER", nullable=False, auto_increment=True)
    assert info.column("pa") == ColumnInfo("pa", "INTEGER")
    assert info.column("voto") == ColumnInfo("voto", "INTEGER", default="0")
    assert info.column("nome").collation == "NOCASE"
    assert info.column("somma").generated == ("voto + 1", False)
    assert info.stored_columns == ["id", "pa", "pb", "zio", "zio2", "voto", "nome", "x", "y"]
    assert info.comment is None


def test_vincoli_check_di_colonna_e_di_tabella(figli: Schema) -> None:
    assert figli.inspect("figli").checks == [
        CheckInfo("voto_positivo", "voto >= 0"),
        CheckInfo(None, "voto < (100)"),
    ]


def test_chiavi_esterne(figli: Schema) -> None:
    assert figli.inspect("figli").foreign_keys == [
        # REFERENCES zii senza colonne: la chiave primaria di zii; NO ACTION è il default
        ForeignKeyInfo("figli_zio_fk", ["zio"], "zii", ["codice"], on_delete="set null"),
        ForeignKeyInfo(None, ["zio2"], "zii", ["codice"], on_update="cascade"),
        # PRIMARY KEY (a, b): le colonne riferite in ordine di chiave
        ForeignKeyInfo("figli_padre_fk", ["pa", "pb"], "padri", ["a", "b"], on_delete="restrict"),
    ]


def test_indici(figli: Schema) -> None:
    assert figli.inspect("figli").indexes == [
        IndexInfo("", ["x", "y"], unique=True),  # dal vincolo UNIQUE: il nome lo sceglie SQLite
        IndexInfo("figli_expr", [Expression("lower(nome)"), Expression("voto DESC")], where="voto > 0"),
        IndexInfo("figli_nome_u", ["nome"], unique=True),
    ]


def test_la_chiave_primaria_non_intera_non_e_un_indice(figli: Schema) -> None:
    info = figli.inspect("zii")
    assert info.primary == ["codice"] and info.primary_name is None
    assert info.column("codice") == ColumnInfo("codice", "TEXT", nullable=False)
    assert info.indexes == []


def test_chiave_primaria_composta(figli: Schema) -> None:
    info = figli.inspect("padri")
    assert info.primary == ["a", "b"]
    assert [(c.name, c.nullable, c.auto_increment) for c in info.columns] == [
        ("a", False, False),
        ("b", False, False),
    ]


def test_tabella_dello_schema_builder(schema: Schema) -> None:
    with schema.create("utenti") as table:
        table.id()
        table.string("email", 80).unique()
        table.string("nome").collation("NOCASE").nullable()
        table.integer("anni").default(18)
        table.integer("doppio").stored_as("anni * 2")
        table.check("anni >= 0", "anni_positivi")
    with schema.create("post") as table:
        table.id()
        table.foreign_id("utente_id").references("utenti").cascade_on_delete()
        table.integer("revisore_id").nullable()
        table.foreign("revisore_id", "post_revisore").references("utenti").on_update("cascade")
    utenti = schema.inspect("utenti")
    assert utenti.column("id").auto_increment and utenti.primary == ["id"]
    assert utenti.column("email").sql_type == "VARCHAR(80)"
    assert utenti.column("nome").collation == "NOCASE" and utenti.column("nome").nullable
    assert utenti.column("anni").default == "18"
    assert utenti.column("doppio").generated == ("anni * 2", True)
    assert utenti.checks == [CheckInfo("anni_positivi", "anni >= 0")]
    assert utenti.indexes == [IndexInfo("utenti_email_unique", ["email"], unique=True)]
    assert schema.inspect("post").foreign_keys == [
        ForeignKeyInfo("post_utente_id_foreign", ["utente_id"], "utenti", ["id"], on_delete="cascade"),
        ForeignKeyInfo("post_revisore", ["revisore_id"], "utenti", ["id"], on_update="cascade"),
    ]


@pytest.mark.parametrize(
    ("sql", "colonne", "where"),
    [
        ('CREATE INDEX i ON t ("a", b)', ["a", "b"], None),
        ("CREATE INDEX i ON t (a COLLATE NOCASE)", [Expression("a COLLATE NOCASE")], None),
        ("CREATE INDEX i ON t (substr(a, 1, 2), b)", [Expression("substr(a, 1, 2)"), "b"], None),
        ("CREATE INDEX i ON t ('a')", [Expression("'a'")], None),
        ("CREATE INDEX i ON t (a) WHERE a IS NOT NULL AND (b > 1)", ["a"], "a IS NOT NULL AND (b > 1)"),
        ("CREATE INDEX i ON t (a)  where  b", ["a"], "b"),
        ("CREATE INDEX i ON t (a", ["a"], None),
    ],
)
def test_index_parts(sql: str, colonne: list[Any], where: str | None) -> None:
    assert index_parts(sql) == (colonne, where)


@pytest.mark.parametrize(
    ("sql_type", "atteso"),
    [
        ("INTEGER", ("integer", {})),
        ("int", ("integer", {})),
        ("BIGINT", ("big_integer", {})),
        ("SMALLINT", ("small_integer", {})),
        ("TINYINT", ("tiny_integer", {})),
        ("BOOLEAN", ("boolean", {})),
        ("TEXT", ("text", {})),
        ("REAL", ("float", {})),
        ("DOUBLE", ("float", {})),
        ("double precision", ("float", {})),
        ("FLOAT", ("float", {})),
        ("DATE", ("date", {})),
        ("TIME", ("time", {})),
        ("DATETIME", ("datetime", {})),
        ("TIMESTAMP", ("datetime", {})),
        ("BLOB", ("binary", {})),
        ("JSON", ("json", {})),
        (" VARCHAR(80) ", ("string", {"length": 80})),
        ("CHARACTER VARYING(10)", ("string", {"length": 10})),
        ("CHAR(2)", ("char", {"length": 2})),
        ("character( 3 )", ("char", {"length": 3})),
        ("NUMERIC(10, 2)", ("decimal", {"precision": 10, "scale": 2})),
        ("DECIMAL(5)", ("decimal", {"precision": 5, "scale": 0})),
        ("NUMERIC", ("custom", {"sql_type": "NUMERIC"})),
        ("VARCHAR", ("custom", {"sql_type": "VARCHAR"})),
        ("VARCHAR(1, 2)", ("custom", {"sql_type": "VARCHAR(1, 2)"})),
        ("CHAR(1, 2)", ("custom", {"sql_type": "CHAR(1, 2)"})),
        ("INTEGER(4)", ("custom", {"sql_type": "INTEGER(4)"})),
        ("UUID", ("custom", {"sql_type": "UUID"})),
        ("", ("custom", {"sql_type": ""})),
        ("VARCHAR(x)", ("custom", {"sql_type": "VARCHAR(x)"})),
        ("mio-tipo", ("custom", {"sql_type": "mio-tipo"})),
    ],
)
def test_abstract_type(sql_type: str, atteso: tuple[str, dict[str, Any]]) -> None:
    assert abstract_type(ColumnInfo("c", sql_type)) == atteso


def test_abstract_type_di_un_auto_incremento() -> None:
    assert abstract_type(ColumnInfo("id", "INTEGER", auto_increment=True)) == ("big_increments", {})


def test_il_dialetto_usa_inspect_e_abstract_type(figli: Schema, db: Registro) -> None:
    dialetto = SQLiteDialect(db, db)
    assert dialetto.inspect("padri") == figli.inspect("padri")
    assert dialetto.abstract_type(ColumnInfo("c", "VARCHAR(3)")) == ("string", {"length": 3})
    assert dialetto.portable_expression("lower(a)") == "lower(a)"
    assert dialetto.after_data_sql(figli.inspect("padri")) == []


def test_due_chiavi_esterne_sulle_stesse_colonne_hanno_ognuna_il_suo_nome(db: Registro) -> None:
    db.execute("CREATE TABLE u (id INTEGER PRIMARY KEY)")
    db.execute(
        "CREATE TABLE q (a INTEGER CONSTRAINT q_a_col REFERENCES u (id), "
        "CONSTRAINT q_a_tab FOREIGN KEY (a) REFERENCES u (id) ON UPDATE CASCADE)"
    )
    chiavi = SQLiteDialect(db, db).inspect("q").foreign_keys
    nomi = [(chiave.name, chiave.on_update) for chiave in chiavi]
    assert nomi == [("q_a_col", None), ("q_a_tab", "cascade")]


def test_gli_spazi_ripetuti_nel_tipo_non_contano() -> None:
    assert abstract_type(ColumnInfo("x", "double  precision")) == ("float", {})
