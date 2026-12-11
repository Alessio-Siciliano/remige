"""La :class:`TableInfo` e i suoi aiuti: l'ordine delle tabelle e i default come valori Python."""

from __future__ import annotations

from typing import Any

import pytest

from remige.modules.database.schema.inspection import (
    ColumnInfo,
    ForeignKeyInfo,
    TableInfo,
    dependency_order,
    plain_default,
)


def tabella(nome: str, *riferite: str) -> TableInfo:
    """Una tabella con una chiave esterna verso ognuna delle ``riferite``."""
    chiavi = [ForeignKeyInfo(None, [f"{altra}_id"], altra, ["id"]) for altra in riferite]
    return TableInfo(nome, [ColumnInfo("id", "INTEGER")], foreign_keys=chiavi)


def test_i_default_di_una_tabella_vuota() -> None:
    info = TableInfo("t")
    assert (info.columns, info.primary, info.indexes, info.foreign_keys, info.checks) == ([], [], [], [], [])
    assert info.primary_name is None and info.comment is None
    colonna = ColumnInfo("a", "TEXT")
    assert colonna.nullable and colonna.default is None and not colonna.auto_increment
    assert colonna.generated is None and colonna.collation is None and colonna.comment is None


def test_column_trova_la_colonna_per_nome() -> None:
    info = TableInfo("t", [ColumnInfo("a", "TEXT"), ColumnInfo("b", "INTEGER")])
    assert info.column("b").sql_type == "INTEGER"
    with pytest.raises(StopIteration):
        info.column("c")


def test_stored_columns_esclude_le_colonne_calcolate() -> None:
    info = TableInfo(
        "t",
        [
            ColumnInfo("a", "INTEGER"),
            ColumnInfo("doppio", "INTEGER", generated=("a * 2", True)),
            ColumnInfo("b", "TEXT"),
        ],
    )
    assert info.stored_columns == ["a", "b"]


def test_references_non_conta_la_tabella_stessa() -> None:
    info = tabella("dipendenti", "reparti", "dipendenti", "reparti")
    assert info.references == {"reparti"}


def test_dependency_order_mette_prima_le_tabelle_riferite() -> None:
    tabelle = {
        "commenti": tabella("commenti", "articoli", "utenti"),
        "articoli": tabella("articoli", "utenti"),
        "utenti": tabella("utenti"),
        "tag": tabella("tag"),
    }
    assert dependency_order(tabelle) == ["tag", "utenti", "articoli", "commenti"]


def test_dependency_order_ignora_le_tabelle_fuori_elenco_e_i_riferimenti_a_se() -> None:
    tabelle = {"b": tabella("b", "esterna", "b"), "a": tabella("a", "b")}
    assert dependency_order(tabelle) == ["b", "a"]


def test_dependency_order_spezza_un_ciclo_dalla_prima_tabella_in_ordine_alfabetico() -> None:
    tabelle = {"users": tabella("users", "teams"), "teams": tabella("teams", "users")}
    assert dependency_order(tabelle) == ["teams", "users"]


def test_dependency_order_spezza_il_ciclo_da_una_tabella_che_ne_fa_parte() -> None:
    # "a" riferisce il ciclo b <-> c ma non ne fa parte: il ciclo si spezza da "b"
    tabelle = {"a": tabella("a", "b"), "b": tabella("b", "c"), "c": tabella("c", "b")}
    assert dependency_order(tabelle) == ["b", "a", "c"]


def test_dependency_order_con_un_ciclo_lungo() -> None:
    tabelle = {"x": tabella("x", "y"), "y": tabella("y", "z"), "z": tabella("z", "x")}
    ordine = dependency_order(tabelle)
    assert ordine[0] == "x" and sorted(ordine) == ["x", "y", "z"]


@pytest.mark.parametrize(
    ("sql", "atteso"),
    [
        (None, (False, None)),
        ("NULL", (True, None)),
        ("null", (True, None)),
        ("true", (True, True)),
        ("FALSE", (True, False)),
        ("'bozza'", (True, "bozza")),
        ("'l''altro'", (True, "l'altro")),
        ("''", (True, "")),
        ("'bozza'::character varying", (True, "bozza")),
        ("  'bozza' ", (True, "bozza")),
        ("(12)", (True, 12)),
        ("((-3))", (True, -3)),
        ("12", (True, 12)),
        ("1.5", (True, 1.5)),
        ("(NULL)", (True, None)),
        ("CURRENT_TIMESTAMP", (False, "CURRENT_TIMESTAMP")),
        ("(CURRENT_TIMESTAMP)", (False, "CURRENT_TIMESTAMP")),
        ("now()", (False, "now()")),
        ("'a' || 'b'", (False, "'a' || 'b'")),
        ("'senza fine", (False, "'senza fine")),
        ("(a) + (b)", (False, "(a) + (b)")),
        ("((1)", (False, "((1)")),
    ],
)
def test_plain_default(sql: str | None, atteso: tuple[bool, Any]) -> None:
    risultato = plain_default(sql)
    assert risultato == atteso
    assert type(risultato[1]) is type(atteso[1])
