"""Lo :class:`Schema`: i dialetti registrati e il blocco ``with`` per ogni modifica."""

from __future__ import annotations

from pathlib import Path

import pytest

from remige import Application, Config, DatabaseProvider, MigrationError
from remige.modules.database import Connection, Dialect, Schema, SQLiteDialect

from .conftest import Registro


def test_registrare_un_dialetto(monkeypatch: pytest.MonkeyPatch, schema: Schema) -> None:
    monkeypatch.setattr(Schema, "dialects", dict(Schema.dialects))
    Schema.register_dialect("mio", SQLiteDialect)
    mio = Schema(schema.db, "mio")
    with mio.create("t") as table:
        table.integer("x")
    assert mio.has_table("t")


def test_il_dialetto_base_va_completato(schema: Schema) -> None:
    base = Dialect(schema.db, schema.db)
    for chiamata in (
        lambda: base.has_table("t"),
        lambda: base.columns("t"),
        lambda: base.tables(),
        lambda: base.run_operations("t", []),
        lambda: base.column_sql(None),  # type: ignore[arg-type]
    ):
        with pytest.raises(NotImplementedError):
            chiamata()


def test_rename_e_drop_stanno_nel_with(schema: Schema, db: Registro) -> None:
    with (
        pytest.raises(MigrationError, match="rename\\(\\) e drop\\(\\) si usano in schema.table"),
        schema.create("t") as table,
    ):
        table.integer("x")
        table.drop()
    with schema.create("t") as table:
        table.integer("x")
    with pytest.raises(MigrationError, match="dopo drop\\(\\)"), schema.table("t") as table:
        table.drop()
        table.integer("y")
    assert schema.has_table("t")  # niente è stato eseguito
    with schema.table("t") as table:
        table.integer("y").nullable()
        table.rename("nuova")
        table.integer("z").nullable()
    assert schema.columns("nuova") == ["x", "y", "z"]
    with schema.table("nuova") as table:
        table.drop()
    assert not schema.has_table("nuova")
    with schema.table("nuova") as table:
        table.drop_if_exists()


def test_lo_schema_si_chiede_al_container(tmp_path: Path) -> None:
    config = Config({"DATABASE_URL": f"sqlite:///{tmp_path / 'app.db'}"})
    app = Application(providers=[DatabaseProvider], config=config)
    with app.scope():
        schema = app.resolve(Schema)
        assert schema.db is app.resolve(Connection)
        with schema.create("demo") as table:
            table.id()
        assert schema.tables() == ["demo"]


def test_dialect_class() -> None:
    assert Schema.dialect_class("sqlite") is SQLiteDialect
    assert Schema.dialect_class("postgres") is Schema.dialect_class("postgresql")
    with pytest.raises(MigrationError, match=r"'oracle' \(disponibili: postgres, postgresql, sqlite\)"):
        Schema.dialect_class("oracle")


def test_same_database() -> None:
    assert Schema.same_database("sqlite", "sqlite")
    assert Schema.same_database("postgres", "postgresql")
    assert not Schema.same_database("sqlite", "postgresql")
    assert Schema.same_database("oracle", "oracle")  # lo stesso nome: non serve un dialetto
    # un database senza dialetto è diverso da tutti gli altri, senza errori
    assert not Schema.same_database("oracle", "sqlite")
    assert not Schema.same_database("sqlite", "oracle")


def test_inspect_legge_la_tabella(schema: Schema) -> None:
    with schema.create("utenti") as table:
        table.id()
        table.string("email", 80).unique()
    info = schema.inspect("utenti")
    assert [(c.name, c.sql_type) for c in info.columns] == [("id", "INTEGER"), ("email", "VARCHAR(80)")]
    assert info.primary == ["id"] and info.column("id").auto_increment


def test_sync_auto_increment_su_sqlite_non_fa_nulla(schema: Schema, db: Registro) -> None:
    with schema.create("stati") as table:
        table.id()
        table.string("nome")
    db.insert("stati", [{"id": 5, "nome": "bozza"}])
    db.sql.clear()
    schema.sync_auto_increment("stati")
    assert db.sql == []
    db.insert("stati", [{"nome": "pubblicato"}])  # SQLite riparte già dall'id più alto
    assert db.fetch_value("SELECT id FROM stati WHERE nome = 'pubblicato'") == 6
    db.sql.clear()
    schema.sync_auto_increment("nessuna", column="numero")  # non legge il database
    assert db.sql == []
