"""The :class:`Schema`: the registered dialects and the ``with`` block for each change."""

from __future__ import annotations

from pathlib import Path

import pytest

from remige import Application, Config, DatabaseProvider, MigrationError
from remige.modules.database import Connection, Dialect, Schema, SQLiteDialect

from .conftest import Recorder


def test_register_a_dialect(monkeypatch: pytest.MonkeyPatch, schema: Schema) -> None:
    monkeypatch.setattr(Schema, "dialects", dict(Schema.dialects))
    Schema.register_dialect("mine", SQLiteDialect)
    mine = Schema(schema.db, "mine")
    with mine.create("t") as table:
        table.integer("x")
    assert mine.has_table("t")


def test_the_base_dialect_must_be_completed(schema: Schema) -> None:
    base = Dialect(schema.db, schema.db)
    for call in (
        lambda: base.has_table("t"),
        lambda: base.columns("t"),
        lambda: base.tables(),
        lambda: base.run_operations("t", []),
        lambda: base.column_sql(None),  # type: ignore[arg-type]
    ):
        with pytest.raises(NotImplementedError):
            call()


def test_rename_and_drop_belong_in_the_with(schema: Schema, db: Recorder) -> None:
    with (
        pytest.raises(MigrationError, match="rename\\(\\) and drop\\(\\) only work in schema.table"),
        schema.create("t") as table,
    ):
        table.integer("x")
        table.drop()
    with schema.create("t") as table:
        table.integer("x")
    with pytest.raises(MigrationError, match="after drop\\(\\)"), schema.table("t") as table:
        table.drop()
        table.integer("y")
    assert schema.has_table("t")  # nothing was run
    with schema.table("t") as table:
        table.integer("y").nullable()
        table.rename("renamed")
        table.integer("z").nullable()
    assert schema.columns("renamed") == ["x", "y", "z"]
    with schema.table("renamed") as table:
        table.drop()
    assert not schema.has_table("renamed")
    with schema.table("renamed") as table:
        table.drop_if_exists()


def test_the_schema_comes_from_the_container(tmp_path: Path) -> None:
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
    with pytest.raises(MigrationError, match=r"'oracle' \(available: postgres, postgresql, sqlite\)"):
        Schema.dialect_class("oracle")


def test_same_database() -> None:
    assert Schema.same_database("sqlite", "sqlite")
    assert Schema.same_database("postgres", "postgresql")
    assert not Schema.same_database("sqlite", "postgresql")
    assert Schema.same_database("oracle", "oracle")  # the same name: no dialect needed
    # a database without a dialect differs from all the others, without errors
    assert not Schema.same_database("oracle", "sqlite")
    assert not Schema.same_database("sqlite", "oracle")


def test_inspect_reads_the_table(schema: Schema) -> None:
    with schema.create("users") as table:
        table.id()
        table.string("email", 80).unique()
    info = schema.inspect("users")
    assert [(c.name, c.sql_type) for c in info.columns] == [("id", "INTEGER"), ("email", "VARCHAR(80)")]
    assert info.primary == ["id"] and info.column("id").auto_increment


def test_sync_auto_increment_on_sqlite_does_nothing(schema: Schema, db: Recorder) -> None:
    with schema.create("statuses") as table:
        table.id()
        table.string("name")
    db.insert("statuses", [{"id": 5, "name": "draft"}])
    db.sql.clear()
    schema.sync_auto_increment("statuses")
    assert db.sql == []
    db.insert("statuses", [{"name": "published"}])  # SQLite already restarts from the highest id
    assert db.fetch_value("SELECT id FROM statuses WHERE name = 'published'") == 6
    db.sql.clear()
    schema.sync_auto_increment("missing", column="number")  # it doesn't read the database
    assert db.sql == []
