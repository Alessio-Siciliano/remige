"""Il :class:`Table`: colonne, opzioni e modifiche raccolte senza toccare il database."""

from __future__ import annotations

import pytest

from remige import MigrationError
from remige.modules.database import Expression, Table
from remige.modules.database.schema.table import index_name


def test_le_colonne_hanno_tipo_parametri_e_opzioni() -> None:
    table = Table("users", creating=True)
    email = table.string("email", 100).unique().nullable().comment("contatto").collation("NOCASE")
    assert (email.type, email.params, email.unique_index, email.is_nullable) == (
        "string",
        {"length": 100},
        True,
        True,
    )
    assert (email.comment_text, email.collation_name) == ("contatto", "NOCASE")
    assert table.decimal("prezzo", 10, 3).params == {"precision": 10, "scale": 3}
    assert table.id().auto_increment and table.increments("n").auto_increment
    assert table.integer("x").index("ix").plain_index == "ix"
    assert not table.integer("y").has_default
    assert table.integer("z").default(None).has_default


def test_le_scorciatoie() -> None:
    table = Table("t", creating=True)
    table.timestamps()
    table.timestamps_tz()
    assert [(c.name, c.type, c.is_nullable) for c in table.columns] == [
        ("created_at", "datetime", True),
        ("updated_at", "datetime", True),
        ("created_at", "datetime_tz", True),
        ("updated_at", "datetime_tz", True),
    ]
    adesso = table.datetime("visto").use_current()
    assert adesso.default_value == Expression("CURRENT_TIMESTAMP")
    assert table.integer("doppio").stored_as("x * 2").generated == ("x * 2", True)
    assert table.integer("triplo").virtual_as("x * 3").generated == ("x * 3", False)
    cambiata = table.integer("prezzo").change().using("trim(prezzo)")
    assert cambiata.is_change and cambiata.using_expression == "trim(prezzo)"


def test_le_chiavi_esterne() -> None:
    table = Table("users", creating=False)
    key = table.foreign_id("team_id").references("teams").null_on_delete()
    assert (key.columns, key.on_table, key.on_columns, key.delete_action) == (
        ["team_id"],
        "teams",
        ["id"],
        "set null",
    )
    key = table.foreign(["a", "b"], "fk").references("altra", ["x", "y"]).on_update("NO_ACTION")
    assert (key.name, key.on_columns, key.update_action) == ("fk", ["x", "y"], "no action")
    assert key.cascade_on_delete().delete_action == "cascade"
    assert key.restrict_on_delete().delete_action == "restrict"
    with pytest.raises(MigrationError, match="non valida"):
        key.on_delete("drop table users")  # finisce nell'SQL: solo le azioni ammesse


def test_i_nomi_automatici_di_indici_e_chiavi() -> None:
    table = Table("users", creating=False)
    table.drop_unique(["email"])
    table.drop_index(["a", "b"])
    table.drop_index("mio_indice")
    table.drop_foreign(["team_id"])
    table.drop_foreign("mia_chiave")
    assert [(c.kind, c.name, c.columns) for c in table.operations] == [
        ("drop_index", "users_email_unique", []),
        ("drop_index", "users_a_b_index", []),
        ("drop_index", "mio_indice", []),
        ("drop_foreign", "users_team_id_foreign", ["team_id"]),
        ("drop_foreign", "mia_chiave", []),
    ]
    lungo = index_name("una_tabella_dal_nome_davvero_molto_lungo", ["colonna_altrettanto_lunga"], "unique")
    assert len(lungo) == 63 and lungo == index_name(
        "una_tabella_dal_nome_davvero_molto_lungo", ["colonna_altrettanto_lunga"], "unique"
    )
    assert index_name("Schema.Tab-1", ["A"], "index") == "schema_tab_1_a_index"


def test_le_modifiche_in_ordine() -> None:
    table = Table("users", creating=False)
    table.drop_timestamps()
    table.rename_column("a", "b")
    table.drop_primary()
    table.rename_index("x", "y")
    table.primary(["a", "b"], "pk")
    table.unique("email")
    table.index(["a"])
    table.comment("utenti")
    assert [c.kind for c in table.operations] == [
        "drop_column",
        "rename_column",
        "drop_primary",
        "rename_index",
        "primary",
        "unique",
        "index",
    ]
    assert table.operations[0].columns == ["created_at", "updated_at"]
    assert table.table_comment == "utenti"


@pytest.mark.parametrize(
    ("azione", "messaggio"),
    [
        (lambda t: t.string("x", 0), "length"),
        (lambda t: t.char("x", -1), "length"),
        (lambda t: t.decimal("x", 0, 0), "precision"),
        (lambda t: t.decimal("x", 4, 5), "scale"),
        (lambda t: t.decimal("x", 4, -1), "scale"),
        (lambda t: t.drop_column(), "almeno una colonna"),
        (lambda t: t.unique([]), "almeno una colonna"),
        (lambda t: t.primary([]), "almeno una colonna"),
        (lambda t: t.datetime("x", 7), "tra 0 e 6"),
        (lambda t: t.time("x", -1), "tra 0 e 6"),
        (lambda t: t.enum("x", []), "almeno un valore"),
        (lambda t: t.index(Expression("lower(a)")), "vuole un nome"),
        (lambda t: t.integer("x").starting_value(10), "chiavi che si incrementano"),
        (lambda t: t.drop(), "si usano in schema.table"),
    ],
)
def test_le_definizioni_sbagliate_si_fermano_subito(azione: object, messaggio: str) -> None:
    with pytest.raises(MigrationError, match=messaggio):
        azione(Table("t", creating=True))  # type: ignore[operator]


def test_expression() -> None:
    assert Expression("now()") == Expression("now()")
    assert Expression("now()") != "now()"
    assert len({Expression("a"), Expression("a")}) == 1
    assert repr(Expression("now()")) == "Expression('now()')"


def test_le_opzioni_di_tabella_valgono_solo_in_create() -> None:
    with pytest.raises(MigrationError, match=r"strict\(\) si usa in schema.create"):
        Table("t", creating=False).strict()
    table = Table("t", creating=True)
    table.temporary()
    table.if_not_exists()
    assert table.options == {"temporary", "if_not_exists"}


def test_check_e_indici_avanzati() -> None:
    table = Table("t", creating=False)
    table.check("a > 0")
    table.check("b > 0", "b_positivo")
    table.check("c > 0")
    table.drop_check("b_positivo")
    table.unique("email", where="deleted_at IS NULL")
    table.fulltext(["titolo", "testo"], language="italian")
    table.spatial_index("posizione")
    assert [(c.kind, c.name, c.expression) for c in table.operations[:4]] == [
        ("check", "t_check_1", "a > 0"),
        ("check", "b_positivo", "b > 0"),
        ("check", "t_check_3", "c > 0"),
        ("drop_check", "b_positivo", None),
    ]
    unico, testo, spaziale = table.operations[4:]
    assert (unico.name, unico.where) == ("t_email_unique", "deleted_at IS NULL")
    assert (testo.kind, testo.name, testo.expression) == ("fulltext", "t_titolo_testo_fulltext", "italian")
    assert (spaziale.kind, spaziale.name, spaziale.algorithm) == ("index", "t_posizione_spatial", "gist")
