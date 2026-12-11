"""La lettura dell'SQL di ``sqlite_master``: token, colonne, vincoli e indici."""

from __future__ import annotations

import pytest

from remige import MigrationError
from remige.modules.database.schema.dialects.sqlite import parser as parse


def test_i_token_e_i_nomi() -> None:
    tokens = parse.tokenize("a \"b\"\"c\" [d e] `f``g` 'h' X'0F' 1.5e3 -- commento\n /* altro */ <=")
    assert [(t.kind, t.identifier) for t in tokens] == [
        ("word", "a"),
        ("quoted", 'b"c'),
        ("quoted", "d e"),
        ("quoted", "f`g"),
        ("string", "h"),
        ("blob", None),
        ("number", None),
        ("punct", None),
        ("punct", None),
    ]


def test_la_tabella_si_divide_in_colonne_vincoli_e_opzioni() -> None:
    sql = "CREATE TABLE t (a INT, b NUMERIC(10, 2), CHECK (a > b), PRIMARY KEY (a)) WITHOUT ROWID"
    tabella = parse.parse_table(sql)
    assert [parse.span(sql, item) for item in tabella.items] == [
        "a INT",
        "b NUMERIC(10, 2)",
        "CHECK (a > b)",
        "PRIMARY KEY (a)",
    ]
    assert parse.span(sql, tabella.options) == "WITHOUT ROWID"
    with pytest.raises(MigrationError, match="non leggibile"):
        parse.parse_table("CREATE TABLE t (a INT")


def test_i_vincoli_di_una_colonna() -> None:
    testo = (
        "prezzo DECIMAL(10, 2) CONSTRAINT positivo CHECK (prezzo > 0) NOT NULL ON CONFLICT FAIL "
        "DEFAULT -1 NULL COLLATE NOCASE "
        "REFERENCES t (id) ON DELETE SET NULL ON UPDATE SET DEFAULT NOT DEFERRABLE "
        "GENERATED ALWAYS AS (1) STORED AS (2) PRIMARY KEY DESC AUTOINCREMENT UNIQUE"
    )
    nome, tipo, vincoli = parse.split_column(parse.tokenize(testo))
    assert (nome, parse.span(testo, tipo)) == ("prezzo", "DECIMAL(10, 2)")
    assert [(v.keyword, v.name, parse.span(testo, v.tokens)) for v in vincoli] == [
        ("CHECK", "positivo", "CONSTRAINT positivo CHECK (prezzo > 0)"),
        ("NOT NULL", None, "NOT NULL ON CONFLICT FAIL"),
        ("DEFAULT", None, "DEFAULT -1"),
        ("NULL", None, "NULL"),
        ("COLLATE", None, "COLLATE NOCASE"),
        ("REFERENCES", None, "REFERENCES t (id) ON DELETE SET NULL ON UPDATE SET DEFAULT NOT DEFERRABLE"),
        ("GENERATED", None, "GENERATED ALWAYS AS (1) STORED"),
        ("AS", None, "AS (2)"),
        ("PRIMARY", None, "PRIMARY KEY DESC AUTOINCREMENT"),
        ("UNIQUE", None, "UNIQUE"),
    ]
    # un NOT che non apre NOT NULL fa parte del tipo (o del vincolo prima)
    assert parse.span("x NOT", parse.split_column(parse.tokenize("x NOT"))[1]) == "NOT"


def test_colonne_di_chiavi_e_nomi() -> None:
    chiave = parse.tokenize("CONSTRAINT fk FOREIGN KEY ([A], b DESC) REFERENCES t (x, y)")
    assert parse.foreign_columns(chiave) == ["a", "b"]
    assert parse.constraint_name(chiave) == "fk" and parse.table_constraint(chiave) == "FOREIGN"
    primaria = parse.tokenize("PRIMARY KEY (id ASC, riga)")
    assert parse.primary_columns(primaria) == ["id", "riga"]
    assert parse.constraint_name(primaria) is None and parse.table_constraint(primaria) == "PRIMARY"
    assert parse.mentions(parse.tokenize("CHECK (\"Prezzo\" > 'prezzo')"), "prezzo")
    assert not parse.mentions(parse.tokenize("CHECK (costo > 'prezzo')"), "prezzo")
    assert not parse.same_name(None, "x")


@pytest.mark.parametrize(
    "sql",
    [
        "CREATE INDEX vecchio ON t (a)",
        "CREATE UNIQUE INDEX IF NOT EXISTS vecchio ON t (a)",
        'CREATE INDEX main."vecchio" ON t (a)',
    ],
)
def test_rinominare_un_indice(sql: str) -> None:
    assert parse.rename_index(sql, 'nuovo"').replace("main.", "").endswith('"nuovo""" ON t (a)')


def test_le_colonne_di_un_indice() -> None:
    sql = "CREATE INDEX i ON main.t (a, lower(b)) WHERE c > 0"
    assert [t.text for t in parse.index_columns(sql)] == [
        "(",
        "a",
        ",",
        "lower",
        "(",
        "b",
        ")",
        ")",
        "WHERE",
        "c",
        ">",
        "0",
    ]
