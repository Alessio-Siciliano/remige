"""La struttura di una tabella PostgreSQL, senza un server: il catalogo risponde con righe finte."""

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
    PostgresDialect,
    TableInfo,
)
from remige.modules.database.schema.dialects.postgres.inspection import (
    _closes_at_end,
    _unwrap,
    abstract_type,
    check_expression,
    inspect_table,
    without_casts,
)

from ...conftest import FintoPostgres


class Catalogo(FintoPostgres):
    """Un PostgreSQL finto che risponde a ``fetch_all`` con le righe di ``elenchi``: il pezzo di
    query (``pg_attribute``, ``pg_constraint``, ``pg_index``) → le righe."""

    def __init__(self, elenchi: dict[str, list[dict[str, Any]]], commento: str | None = None) -> None:
        super().__init__({"to_regclass(%s) IS NOT NULL": True, "obj_description": commento})
        self.elenchi = elenchi
        self.letture: list[tuple[str, Any]] = []

    def fetch_value(self, sql: str, params: Any = ()) -> Any:
        self.letture.append((sql, params))
        return super().fetch_value(sql, params)

    def fetch_all(self, sql: str, params: Any = (), *, into: Any = None) -> Any:
        self.letture.append((sql, params))
        # pg_index prima di pg_attribute: la query degli indici nomina anche pg_attribute
        for pezzo in ("pg_index", "pg_constraint", "pg_attribute"):
            if f"FROM {pezzo}" in sql:
                return self.elenchi.get(pezzo, [])
        raise AssertionError(f"query inattesa: {sql}")  # pragma: no cover


def colonna(name: str, sql_type: str, **valori: Any) -> dict[str, Any]:
    riga = {
        "name": name,
        "sql_type": sql_type,
        "nullable": False,
        "default_sql": None,
        "identity": "",
        "generated": "",
        "collation": None,
        "comment": None,
    }
    return {**riga, **valori}


def vincolo(name: str, kind: str, columns: list[str], **valori: Any) -> dict[str, Any]:
    riga = {
        "name": name,
        "kind": kind,
        "definition": None,
        "columns": columns,
        "on_table": None,
        "on_columns": [],
        "on_delete": " ",
        "on_update": " ",
    }
    return {**riga, **valori}


def indice(name: str, definitions: list[str], names: list[str | None], **valori: Any) -> dict[str, Any]:
    riga = {"name": name, "is_unique": False, "algorithm": "btree", "where_sql": None}
    return {**riga, "definitions": definitions, "names": names, **valori}


@pytest.fixture
def catalogo() -> Catalogo:
    return Catalogo(
        {
            "pg_attribute": [
                colonna("id", "bigint", identity="d"),
                colonna("codice", "integer", default_sql="nextval('articoli_codice_seq'::regclass)"),
                colonna(
                    "titolo",
                    "character varying(120)",
                    default_sql="'bozza'::character varying",
                    collation="C",
                    comment="il titolo",
                ),
                colonna("nota", "text", nullable=True),
                colonna("doppio", "integer", generated="s", default_sql="(codice * 2)"),
                colonna("triplo", "integer", generated="v", default_sql="((codice * 3))"),
                colonna("team_id", "bigint"),
            ],
            "pg_constraint": [
                vincolo("articoli_pkey", "p", ["id"]),
                vincolo("articoli_titolo_nota_unique", "u", ["titolo", "nota"]),
                vincolo(
                    "articoli_team_id_foreign",
                    "f",
                    ["team_id"],
                    on_table="teams",
                    on_columns=["id"],
                    on_delete="c",
                    on_update="a",
                ),
                vincolo("doppio_positivo", "c", [], definition="CHECK ((doppio >= 0)) NOT VALID"),
            ],
            "pg_index": [
                indice("articoli_nota_index", ['"nota"'], ["nota"], where_sql="(nota IS NOT NULL)"),
                indice(
                    "articoli_ricerca",
                    ["lower((titolo)::text)", "team_id", "(codice + 1)"],
                    [None, "team_id", None],
                    algorithm="gin",
                    is_unique=True,
                ),
                indice("articoli_codice_index", ['"Codice"'], ["codice"], algorithm="hash"),
            ],
        },
        commento="gli articoli",
    )


def test_la_tabella_mancante() -> None:
    lettore = Catalogo({})
    lettore.risposte["to_regclass(%s) IS NOT NULL"] = False
    with pytest.raises(MigrationError, match="La tabella 'nessuna' non esiste."):
        inspect_table(lettore, "nessuna")


def test_il_nome_si_passa_tra_virgolette(catalogo: Catalogo) -> None:
    inspect_table(catalogo, 'Il "mio" nome')
    assert {params for _, params in catalogo.letture} == {('"Il ""mio"" nome"',)}


def test_colonne(catalogo: Catalogo) -> None:
    info = inspect_table(catalogo, "articoli")
    assert info.name == "articoli" and info.comment == "gli articoli"
    assert info.columns == [
        ColumnInfo("id", "bigint", nullable=False, auto_increment=True),
        # serial: il default nextval(...) è il contatore, non un default
        ColumnInfo("codice", "integer", nullable=False),
        ColumnInfo(
            "titolo",
            "character varying(120)",
            nullable=False,
            default="'bozza'::character varying",
            collation="C",
            comment="il titolo",
        ),
        ColumnInfo("nota", "text", nullable=True),
        ColumnInfo("doppio", "integer", nullable=False, generated=("codice * 2", True)),
        ColumnInfo("triplo", "integer", nullable=False, generated=("codice * 3", False)),
        ColumnInfo("team_id", "bigint", nullable=False),
    ]


def test_vincoli(catalogo: Catalogo) -> None:
    info = inspect_table(catalogo, "articoli")
    assert (info.primary, info.primary_name) == (["id"], "articoli_pkey")
    assert info.foreign_keys == [
        ForeignKeyInfo("articoli_team_id_foreign", ["team_id"], "teams", ["id"], on_delete="cascade"),
    ]
    assert info.checks == [CheckInfo("doppio_positivo", "doppio >= 0")]


def test_indici(catalogo: Catalogo) -> None:
    assert inspect_table(catalogo, "articoli").indexes == [
        IndexInfo("articoli_titolo_nota_unique", ["titolo", "nota"], unique=True),
        IndexInfo("articoli_nota_index", ["nota"], where="(nota IS NOT NULL)"),
        IndexInfo(
            "articoli_ricerca",
            [Expression("lower((titolo)::text)"), "team_id", Expression("(codice + 1)")],
            unique=True,
            algorithm="gin",
        ),
        # "Codice" tra virgolette non è la colonna codice: è un'espressione
        IndexInfo("articoli_codice_index", [Expression('"Codice"')], algorithm="hash"),
    ]


def test_l_auto_incremento_vale_solo_per_la_chiave_primaria_su_una_colonna() -> None:
    lettore = Catalogo(
        {
            "pg_attribute": [
                colonna("a", "integer", identity="a"),
                colonna("b", "bigint", default_sql="nextval('t_b_seq'::regclass)"),
                colonna("c", "integer", default_sql="nextval('t_c_seq'::regclass)"),
            ],
            "pg_constraint": [vincolo("t_chiave", "p", ["a", "b"])],
        }
    )
    info = inspect_table(lettore, "t")
    assert [(c.name, c.auto_increment, c.default) for c in info.columns] == [
        ("a", False, None),
        ("b", False, None),
        ("c", False, None),
    ]
    assert info.comment is None and info.indexes == [] and info.foreign_keys == []


def test_le_azioni_delle_chiavi_esterne() -> None:
    righe = [
        vincolo(f"k{n}", "f", ["x"], on_table="t", on_columns=["id"], on_delete=azione, on_update=azione)
        for n, azione in enumerate("arcnd")
    ]
    info = inspect_table(Catalogo({"pg_constraint": righe}), "t")
    assert [(k.on_delete, k.on_update) for k in info.foreign_keys] == [
        (None, None),
        ("restrict", "restrict"),
        ("cascade", "cascade"),
        ("set null", "set null"),
        ("set default", "set default"),
    ]


@pytest.mark.parametrize(
    ("definizione", "atteso"),
    [
        ("CHECK ((voti >= 0))", "voti >= 0"),
        ("CHECK ((voti >= 0)) NOT VALID", "voti >= 0"),
        ("check (((a > 0) AND (b > 0)))", "(a > 0) AND (b > 0)"),
        ("  CHECK ((stato = ')'))  ", "stato = ')'"),
        ("((a > 0))", "a > 0"),
        ("(a > 0) OR (b > 0)", "(a > 0) OR (b > 0)"),
    ],
)
def test_check_expression(definizione: str, atteso: str) -> None:
    assert check_expression(definizione) == atteso


@pytest.mark.parametrize(
    ("testo", "atteso"),
    [
        ("((a > 0))", "a > 0"),
        ("( (a) )", "a"),
        ("(a) + (b)", "(a) + (b)"),
        ("((a)", "((a)"),
        ("(a = '(')", "a = '('"),
        ("a", "a"),
        ("", ""),
    ],
)
def test_unwrap(testo: str, atteso: str) -> None:
    assert _unwrap(testo) == atteso


def test_closes_at_end() -> None:
    assert _closes_at_end("(a)")
    assert _closes_at_end("(f(a), ')')")
    assert not _closes_at_end("(a) (b)")
    assert not _closes_at_end("((a)")


@pytest.mark.parametrize(
    ("sql", "atteso"),
    [
        ("lower((titolo)::text)", "lower((titolo))"),
        ("'a'::character varying", "'a'"),
        ("(x)::character varying(80)", "(x)"),
        ("x::numeric(10, 2) + y::numeric(10,2)", "x + y"),
        ("(ARRAY['a'::text, 'b'::text])::text[]", "(ARRAY['a', 'b'])"),
        ("creato::timestamp(3) with time zone", "creato"),
        ("creato::timestamp without time zone", "creato"),
        ("ora::time with time zone", "ora"),
        ("peso::double precision", "peso"),
        ("bit::bit varying(4)", "bit"),
        ('x::"Mio Tipo"', "x"),
        ("'a::text' || b::text", "'a::text' || b"),
        ("'it''s::int'::text", "'it''s::int'"),
        ("a + b", "a + b"),
    ],
)
def test_without_casts(sql: str, atteso: str) -> None:
    assert without_casts(sql) == atteso


@pytest.mark.parametrize(
    ("sql_type", "auto", "atteso"),
    [
        ("bigint", True, ("big_increments", {})),
        ("integer", True, ("increments", {})),
        ("integer", False, ("integer", {})),
        ("bigint", False, ("big_integer", {})),
        ("smallint", False, ("small_integer", {})),
        ("boolean", False, ("boolean", {})),
        ("text", False, ("text", {})),
        ("character varying", False, ("text", {})),
        ("double precision", False, ("float", {})),
        ("real", False, ("float", {})),
        ("date", False, ("date", {})),
        ("json", False, ("json", {})),
        ("jsonb", False, ("json", {})),
        ("uuid", False, ("uuid", {})),
        ("bytea", False, ("binary", {})),
        ("inet", False, ("ip_address", {})),
        ("macaddr", False, ("mac_address", {})),
        ("character varying(80)", False, ("string", {"length": 80})),
        ("character(2)", False, ("char", {"length": 2})),
        ("numeric(10,2)", False, ("decimal", {"precision": 10, "scale": 2})),
        ("numeric", False, ("custom", {"sql_type": "numeric"})),
        ("timestamp without time zone", False, ("datetime", {"precision": None})),
        ("timestamp(3) without time zone", False, ("datetime", {"precision": 3})),
        ("timestamp with time zone", False, ("datetime_tz", {"precision": None})),
        ("timestamp(6) with time zone", False, ("datetime_tz", {"precision": 6})),
        ("time without time zone", False, ("time", {"precision": None})),
        ("time(2) without time zone", False, ("time", {"precision": 2})),
        ("time with time zone", False, ("custom", {"sql_type": "time with time zone"})),
        ("money", False, ("custom", {"sql_type": "money"})),
        ("integer[]", False, ("custom", {"sql_type": "integer[]"})),
    ],
)
def test_abstract_type(sql_type: str, auto: bool, atteso: tuple[str, dict[str, Any]]) -> None:
    assert abstract_type(ColumnInfo("c", sql_type, auto_increment=auto)) == atteso


def test_after_data_sql_riallinea_i_contatori(pg: FintoPostgres) -> None:
    dialetto = PostgresDialect(pg, pg)
    info = TableInfo(
        'gli "stati"',
        [
            ColumnInfo("id", "bigint", auto_increment=True),
            ColumnInfo("nome", "text"),
            ColumnInfo("l'altro", "integer", auto_increment=True),
        ],
    )
    assert dialetto.after_data_sql(info) == [
        'SELECT setval(pg_get_serial_sequence(\'"gli ""stati"""\', \'id\'), '
        'coalesce(max("id"), 0) + 1, false) FROM "gli ""stati"""',
        "SELECT setval(pg_get_serial_sequence('\"gli \"\"stati\"\"\"', 'l''altro'), "
        'coalesce(max("l\'altro"), 0) + 1, false) FROM "gli ""stati"""',
    ]
    assert dialetto.after_data_sql(TableInfo("t", [ColumnInfo("x", "text")])) == []


def test_il_dialetto_delega_alla_lettura_del_catalogo(catalogo: Catalogo) -> None:
    dialetto = PostgresDialect(catalogo, catalogo)
    info = dialetto.inspect("articoli")
    assert info == inspect_table(catalogo, "articoli")
    assert dialetto.abstract_type(info.column("titolo")) == ("string", {"length": 120})
    assert dialetto.portable_expression("lower((titolo)::text)") == "lower((titolo))"
    # solo id: codice ha un contatore, ma non è la chiave primaria
    assert dialetto.after_data_sql(info) == dialetto.sync_auto_increment_sql("articoli", "id")


def test_sync_auto_increment_esegue_setval(pg: FintoPostgres) -> None:
    Schema(pg, "postgresql").sync_auto_increment("articoli", "stati")
    Schema(pg, "postgres").sync_auto_increment("righe", column="numero")
    assert pg.sql == [
        "SELECT setval(pg_get_serial_sequence('\"articoli\"', 'id'), "
        'coalesce(max("id"), 0) + 1, false) FROM "articoli"',
        "SELECT setval(pg_get_serial_sequence('\"stati\"', 'id'), "
        'coalesce(max("id"), 0) + 1, false) FROM "stati"',
        "SELECT setval(pg_get_serial_sequence('\"righe\"', 'numero'), "
        'coalesce(max("numero"), 0) + 1, false) FROM "righe"',
    ]
