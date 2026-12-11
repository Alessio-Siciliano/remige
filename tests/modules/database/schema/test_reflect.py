"""``reflect``: da una tabella letta dal database alla :class:`Table` che la crea."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest

from remige import MigrationError
from remige.modules.database import Connection, Expression, Schema
from remige.modules.database.schema import (
    CheckInfo,
    Column,
    ColumnInfo,
    ForeignKeyInfo,
    IndexInfo,
    PostgresDialect,
    Table,
    TableInfo,
    reflect,
)
from remige.modules.database.schema.reflect import (
    default_value,
    enum_columns,
    enum_values,
    portable,
    read_tables,
)

from .conftest import FintoPostgres, Registro, definizione


@pytest.fixture
def altro() -> Iterator[Schema]:
    """Un secondo SQLite in memoria, dove ricreare le tabelle lette dal primo."""
    connessione = Connection(sqlite3.connect(":memory:", autocommit=False))
    yield Schema(connessione, "sqlite")
    connessione.raw.close()


@pytest.fixture
def articoli(schema: Schema) -> Schema:
    with schema.create("teams") as table:
        table.id()
        table.string("nome", 80).collation("NOCASE").unique()
    with schema.create("articoli") as table:
        table.id()
        table.string("titolo", 120)
        table.enum("stato", ["bozza", "pubblicato"]).default("bozza")
        table.decimal("prezzo", 10, 2).default(Decimal("1.5"))
        table.boolean("attivo").default(True)
        table.text("nota").nullable()
        table.datetime("creato").use_current()
        table.integer("doppio").stored_as("length(titolo) * 2")
        table.integer("triplo").virtual_as("length(titolo) * 3")
        table.foreign_id("team_id").references("teams").cascade_on_delete()
        table.index(["titolo", "stato"])
        table.index("nota", "articoli_nota_piena", where="nota IS NOT NULL")
        table.index(Expression("lower(titolo)"), "articoli_titolo_lower")
        table.check("prezzo >= 0", "prezzo_positivo")
    with schema.create("righe") as table:
        table.integer("ordine_id")
        table.integer("riga")
        table.primary(["ordine_id", "riga"])
    return schema


def colonne(table: Table) -> dict[str, Column]:
    return {column.name: column for column in table.columns}


def operazioni(table: Table, kind: str) -> list[Any]:
    return [operation for operation in table.operations if operation.kind == kind]


class Ignorante(PostgresDialect):
    """Un dialetto che non riconosce nessun tipo dalle colonne: tutto ``custom``."""

    def abstract_type(self, column: ColumnInfo) -> tuple[str, dict[str, Any]]:
        return "custom", {"sql_type": column.sql_type}


def ignorante() -> Ignorante:
    return Ignorante(FintoPostgres(), FintoPostgres())


def test_una_tabella_letta_e_ricreata_altrove_e_identica(articoli: Schema, altro: Schema) -> None:
    for nome in ("teams", "articoli", "righe"):
        originale = articoli.inspect(nome)
        altro.dialect.create(reflect(originale, articoli.dialect))
        assert altro.inspect(nome) == originale
        assert definizione(altro.db, nome) == definizione(articoli.db, nome)


def test_reflect_riconosce_tipi_default_e_vincoli(articoli: Schema) -> None:
    table = reflect(articoli.inspect("articoli"), articoli.dialect)
    assert table.name == "articoli" and table.creating
    c = colonne(table)
    assert c["id"].type == "big_increments" and c["id"].auto_increment
    assert (c["titolo"].type, c["titolo"].params) == ("string", {"length": 120})
    assert (c["stato"].type, c["stato"].params) == ("enum", {"values": ["bozza", "pubblicato"]})
    assert c["stato"].default_value == "bozza"
    assert c["prezzo"].default_value == Decimal("1.5") and isinstance(c["prezzo"].default_value, Decimal)
    assert c["attivo"].default_value is True
    assert c["nota"].is_nullable and not c["nota"].has_default
    assert c["creato"].default_value == Expression("CURRENT_TIMESTAMP")
    assert c["doppio"].generated == ("length(titolo) * 2", True)
    assert c["triplo"].generated == ("length(titolo) * 3", False)
    # il vincolo dell'enum lo riscrive enum(): non diventa un check
    assert [(o.name, o.expression) for o in operazioni(table, "check")] == [
        ("prezzo_positivo", "prezzo >= 0")
    ]
    # i nomi automatici non si ripetono: li rigenera lo schema builder
    indici = operazioni(table, "index")
    assert [(o.name, o.columns, o.where) for o in indici] == [
        ("articoli_titolo_stato_index", ["titolo", "stato"], None),
        ("articoli_nota_piena", ["nota"], "nota IS NOT NULL"),
        ("articoli_titolo_lower", [Expression("lower(titolo)")], None),
    ]
    (chiave,) = operazioni(table, "foreign")
    assert chiave.name is None and chiave.foreign.name is None
    assert (chiave.foreign.on_table, chiave.foreign.on_columns) == ("teams", ["id"])
    assert (chiave.foreign.delete_action, chiave.foreign.update_action) == ("cascade", None)
    assert operazioni(table, "primary") == []


def test_reflect_con_la_collation_sullo_stesso_database(articoli: Schema) -> None:
    nome = colonne(reflect(articoli.inspect("teams"), articoli.dialect))["nome"]
    assert nome.collation_name == "NOCASE"


def test_reflect_per_un_altro_database_perde_la_collation(articoli: Schema) -> None:
    info = articoli.inspect("articoli")
    table = reflect(articoli.inspect("teams"), articoli.dialect, same_database=False)
    assert colonne(table)["nome"].collation_name is None
    # su SQLite portable_expression non toglie nulla
    copia = reflect(info, articoli.dialect, same_database=False)
    assert colonne(copia)["doppio"].generated == ("length(titolo) * 2", True)
    assert [o.expression for o in operazioni(copia, "check")] == ["prezzo >= 0"]
    assert operazioni(copia, "index")[2].columns == [Expression("lower(titolo)")]


def test_reflect_chiave_primaria_composta_e_nominata() -> None:
    info = TableInfo(
        "righe",
        [ColumnInfo("a", "INTEGER", nullable=False), ColumnInfo("b", "INTEGER", nullable=False)],
        primary=["a", "b"],
        primary_name="righe_chiave",
    )
    (primaria,) = operazioni(reflect(info, ignorante()), "primary")
    assert (primaria.columns, primaria.name) == (["a", "b"], "righe_chiave")
    info.primary_name = "righe_pkey"  # il nome di default non si ripete
    (primaria,) = operazioni(reflect(info, ignorante()), "primary")
    assert primaria.name is None


def test_reflect_chiave_primaria_su_una_colonna_non_incrementale() -> None:
    info = TableInfo("zii", [ColumnInfo("codice", "TEXT", nullable=False)], primary=["codice"])
    table = reflect(info, ignorante())
    (primaria,) = operazioni(table, "primary")
    assert primaria.columns == ["codice"] and primaria.name is None
    assert not colonne(table)["codice"].is_nullable


def test_reflect_indici_unici_chiavi_nominate_e_commenti() -> None:
    info = TableInfo(
        "figli",
        [
            ColumnInfo("x", "TEXT"),
            ColumnInfo("y", "TEXT", comment="la y"),
            ColumnInfo("padre", "INTEGER"),
        ],
        indexes=[
            IndexInfo("", ["x", "y"], unique=True),
            IndexInfo("figli_x_unique", ["x"], unique=True),
            IndexInfo("figli_y_cercata", ["y"], algorithm="hash"),
        ],
        foreign_keys=[
            ForeignKeyInfo("figli_al_padre", ["padre"], "padri", ["id"], on_update="cascade"),
        ],
        checks=[
            CheckInfo(None, "x <> y"),
            CheckInfo("figli_x_check", "x IN (1, 2)"),  # sembra un enum, ma non è di stringhe
        ],
        comment="i figli",
    )
    table = reflect(info, ignorante())
    assert table.table_comment == "i figli"
    c = colonne(table)
    assert c["y"].comment_text == "la y" and c["x"].comment_text is None
    assert c["x"].type == "custom" and c["x"].params == {"sql_type": "TEXT"}
    assert [(o.name, o.columns) for o in operazioni(table, "unique")] == [
        ("figli_x_y_unique", ["x", "y"]),
        ("figli_x_unique", ["x"]),
    ]
    (indice,) = operazioni(table, "index")
    assert (indice.name, indice.algorithm) == ("figli_y_cercata", "hash")
    (chiave,) = operazioni(table, "foreign")
    assert chiave.foreign.name == "figli_al_padre" and chiave.foreign.update_action == "cascade"
    assert chiave.foreign.delete_action is None
    assert [(o.name, o.expression) for o in operazioni(table, "check")] == [
        ("figli_check_1", "x <> y"),
        ("figli_x_check", "x IN (1, 2)"),
    ]


def test_reflect_increments_su_postgres_non_ha_default_ne_nullable(pg: FintoPostgres) -> None:
    info = TableInfo(
        "stati",
        [ColumnInfo("id", "integer", nullable=False, default="nextval('x')", auto_increment=True)],
        primary=["id"],
    )
    table = reflect(info, PostgresDialect(pg, pg))
    colonna = colonne(table)["id"]
    assert colonna.type == "increments" and colonna.auto_increment and not colonna.has_default
    assert operazioni(table, "primary") == []


def test_read_tables(articoli: Schema) -> None:
    dialetto = articoli.dialect
    assert list(read_tables(dialetto)) == ["articoli", "righe", "teams"]
    assert list(read_tables(dialetto, skip="righe")) == ["articoli", "teams"]
    lette = read_tables(dialetto, ["TEAMS", "righe"])
    assert list(lette) == ["teams", "righe"]
    assert lette["teams"] == articoli.inspect("teams")


def test_read_tables_tabella_mancante(articoli: Schema) -> None:
    with pytest.raises(MigrationError, match="La tabella 'clienti' non esiste."):
        read_tables(articoli.dialect, ["teams", "clienti"])


def test_read_tables_senza_tabelle(schema: Schema, db: Registro) -> None:
    with pytest.raises(MigrationError, match="Nessuna tabella nel database."):
        read_tables(schema.dialect)
    with schema.create("migrations") as table:
        table.id()
    with pytest.raises(MigrationError, match="Nessuna tabella"):
        read_tables(schema.dialect, skip="migrations")


def test_portable_toglie_i_cast_di_postgres(pg: FintoPostgres) -> None:
    info = TableInfo(
        "articoli",
        [
            ColumnInfo("titolo", "text", default="'bozza'::character varying"),
            ColumnInfo("lungo", "integer", generated=("length((titolo)::text)", True)),
            ColumnInfo("chiave", "text", default="lower(('A'::character varying)::text)"),
            ColumnInfo("nota", "text"),
        ],
        indexes=[
            IndexInfo("i1", [Expression("lower((titolo)::text)"), "nota"], where="(nota)::text <> ''::text"),
            IndexInfo("i2", ["nota"]),
        ],
        checks=[CheckInfo("c", "(titolo)::text <> 'x::text'::text")],
    )
    copia = portable(info, PostgresDialect(pg, pg))
    assert copia.column("titolo").default == "'bozza'::character varying"  # un letterale: resta
    assert copia.column("lungo").generated == ("length((titolo))", True)
    assert copia.column("chiave").default == "lower(('A'))"
    assert copia.column("nota").default is None
    assert copia.indexes[0].columns == [Expression("lower((titolo))"), "nota"]
    assert copia.indexes[0].where == "(nota) <> ''"
    assert copia.indexes[1].where is None
    assert copia.checks[0].expression == "(titolo) <> 'x::text'"
    # l'originale non cambia
    assert info.column("lungo").generated == ("length((titolo)::text)", True)
    assert info.checks[0].expression == "(titolo)::text <> 'x::text'::text"


@pytest.mark.parametrize(
    ("default", "kind", "atteso"),
    [
        ("CURRENT_TIMESTAMP", "datetime", Expression("CURRENT_TIMESTAMP")),
        ("current_timestamp(3)", "datetime", Expression("CURRENT_TIMESTAMP")),
        ("now()", "datetime_tz", Expression("CURRENT_TIMESTAMP")),
        ("LOCALTIMESTAMP", "datetime", Expression("CURRENT_TIMESTAMP")),
        ("datetime('now')", "datetime", Expression("CURRENT_TIMESTAMP")),
        ("(datetime('now'))", "datetime", Expression("CURRENT_TIMESTAMP")),
        ("gen_random_uuid()", "uuid", Expression("gen_random_uuid()")),
        ("1", "boolean", True),
        ("0", "boolean", False),
        ("'1'", "boolean", True),
        ("'0'", "boolean", False),
        ("'t'", "boolean", True),
        ("'f'", "boolean", False),
        ("true", "boolean", True),
        ("false", "boolean", False),
        ("'si'", "boolean", "si"),
        ("2", "decimal", Decimal("2")),
        ("1.5", "decimal", Decimal("1.5")),
        ("'x'", "decimal", "x"),
        ("1", "integer", 1),
        ("'bozza'::character varying", "string", "bozza"),
        ("NULL", "string", None),
    ],
)
def test_default_value(default: str, kind: str, atteso: Any) -> None:
    valore = default_value(ColumnInfo("c", "?", default=default), kind)
    assert valore == atteso
    assert type(valore) is type(atteso)


def test_enum_columns_solo_con_il_vincolo_dello_schema_builder() -> None:
    info = TableInfo(
        "articoli",
        [ColumnInfo("stato", "text"), ColumnInfo("tipo", "text"), ColumnInfo("voto", "integer")],
        checks=[
            CheckInfo("articoli_stato_check", "\"stato\" IN ('bozza', 'pubblicato')"),
            CheckInfo("altro_nome", "tipo IN ('a', 'b')"),
            CheckInfo("articoli_voto_check", "voto >= 0"),
        ],
    )
    assert enum_columns(info) == {"stato": ["bozza", "pubblicato"]}


@pytest.mark.parametrize(
    ("espressione", "atteso"),
    [
        ("\"stato\" IN ('bozza', 'pubblicato')", ["bozza", "pubblicato"]),
        ("stato IN ('a')", ["a"]),
        ("\"stato\" in ('l''altro', 'b')", ["l'altro", "b"]),
        (
            "((stato)::text = ANY ((ARRAY['a'::character varying, 'b'::character varying])::text[]))",
            ["a", "b"],
        ),
        ("(stato = ANY (ARRAY['x'::text, 'y'::text]))", ["x", "y"]),
        ('"stato" IN (1, 2)', None),
        ("stato >= 'a'", None),
        ("altra IN ('a', 'b')", None),
    ],
)
def test_enum_values(espressione: str, atteso: list[str] | None) -> None:
    assert enum_values(espressione, "stato") == atteso


@pytest.mark.parametrize(
    ("default", "atteso"),
    [
        ("12345678901234567.89", Decimal("12345678901234567.89")),
        ("1.50", Decimal("1.50")),
        ("'1.50'::numeric", Decimal("1.50")),
        ("(-3.10)", Decimal("-3.10")),
        ("'abc'", "abc"),
    ],
)
def test_il_default_di_un_decimal_non_perde_cifre(default: str, atteso: object) -> None:
    assert default_value(ColumnInfo("p", "NUMERIC(20, 2)", default=default), "decimal") == atteso
