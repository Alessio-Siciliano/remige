"""The :class:`SQLiteDialect`: the schema builder on SQLite (3.35 or later).

SQLite can add, rename and drop columns, and create and drop indexes: for
these changes the dialect writes ``ALTER TABLE``/``CREATE INDEX``. It hands the others to the
:class:`TableRebuilder` (``rebuild.py``), which rebuilds the table.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any, ClassVar

from ......exceptions import MigrationError
from ....connection import Connection
from ...column import Column, Expression
from ...inspection import ColumnInfo, TableInfo
from ...table import Operation, Table
from ..base import Dialect
from . import inspection
from . import parser as parse
from .rebuild import TableRebuilder

#: the changes that require rebuilding the table.
_REBUILD = {"change", "primary", "drop_primary", "foreign", "drop_foreign", "check", "drop_check"}

#: the minimum SQLite version: native ``DROP COLUMN`` and ``RETURNING`` arrived in 3.35.
MINIMUM_VERSION = (3, 35)


class SQLiteDialect(Dialect):
    """The schema builder on SQLite."""

    add_includes_foreign = True
    name = "sqlite"
    types: ClassVar[dict[str, str]] = {
        "increments": "INTEGER",
        "big_increments": "INTEGER",
        "integer": "INTEGER",
        "big_integer": "BIGINT",
        "small_integer": "SMALLINT",
        "tiny_integer": "TINYINT",
        "boolean": "BOOLEAN",
        "string": "VARCHAR({length})",
        "char": "CHAR({length})",
        "text": "TEXT",
        "medium_text": "TEXT",
        "long_text": "TEXT",
        "enum": "VARCHAR(255)",
        "decimal": "NUMERIC({precision}, {scale})",
        "float": "REAL",
        "date": "DATE",
        "time": "TIME",
        "datetime": "DATETIME",
        "datetime_tz": "DATETIME",
        "year": "INTEGER",
        "json": "TEXT",
        "uuid": "CHAR(36)",
        "binary": "BLOB",
        "ip_address": "VARCHAR(45)",
        "mac_address": "VARCHAR(17)",
    }

    def __init__(self, db: Connection, reader: Connection) -> None:
        if sqlite3.sqlite_version_info < MINIMUM_VERSION:
            raise MigrationError(
                f"The schema builder needs SQLite {'.'.join(map(str, MINIMUM_VERSION))} or later "
                f"(this Python has {sqlite3.sqlite_version})."
            )
        super().__init__(db, reader)
        #: ``True`` while working on a ``STRICT`` table: the types become the ones allowed there.
        self.strict = False

    # -- reading -------------------------------------------------------------

    def has_table(self, table: str) -> bool:
        return self.table_sql(table) is not None

    def columns(self, table: str) -> list[str]:
        rows = self.reader.fetch_all("SELECT name FROM pragma_table_xinfo(?)", (table,))
        return [row["name"] for row in rows]

    def tables(self) -> list[str]:
        rows = self.reader.fetch_all(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
        return [row["name"] for row in rows]

    # -- schema:dump: read from sqlite_master, without external programs ----

    def dump_schema(self, url: str) -> str:
        """The ``CREATE`` statements of tables, indexes, views and triggers, in creation order."""
        rows = self.db.fetch_all(
            "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' ORDER BY rowid"
        )
        return "".join(f"{row['sql']};\n\n" for row in rows)

    def load_schema(self, url: str, sql: str, file: str) -> None:
        raw: Any = self.db.raw
        try:
            raw.executescript(sql)  # with autocommit=False everything stays in the open transaction
            self.db.commit()
        except Exception as exc:
            self.db.rollback()
            raise MigrationError(f"Could not load the schema '{file}': {exc}") from exc

    # -- SQL -----------------------------------------------------------------

    def type_sql(self, column: Column) -> str:
        sql = super().type_sql(column)
        if not self.strict or column.type == "custom":
            return sql
        # STRICT tables only accept INT, INTEGER, REAL, TEXT, BLOB and ANY: the equivalent
        # type according to SQLite's affinity rules
        upper = sql.upper()
        if "INT" in upper or column.type == "boolean":
            return "INTEGER"
        if any(word in upper for word in ("CHAR", "CLOB", "TEXT")):
            return "TEXT"
        if "BLOB" in upper:
            return "BLOB"
        if any(word in upper for word in ("REAL", "FLOA", "DOUB")):
            return "REAL"
        return "ANY"

    def table_suffix(self, options: set[str]) -> list[str]:
        words = (("strict", "STRICT"), ("without_rowid", "WITHOUT ROWID"))
        return [word for option, word in words if option in options]

    def create(self, definition: Table) -> None:
        self.strict = "strict" in definition.options
        try:
            super().create(definition)
        finally:
            self.strict = False

    def created(self, definition: Table, table: str) -> None:
        for column in definition.columns:
            self.set_start(table, column)

    def set_start(self, table: str, column: Column) -> None:
        """With ``starting_value(n)``: the ``AUTOINCREMENT`` counter restarts from ``n``."""
        if column.start is None:
            return
        self.execute("DELETE FROM sqlite_sequence WHERE name = ?", (table,))
        self.execute("INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)", (table, int(column.start) - 1))

    def inspect(self, table: str) -> TableInfo:
        return inspection.inspect_table(self.reader, table)

    def abstract_type(self, column: ColumnInfo) -> tuple[str, dict[str, Any]]:
        return inspection.abstract_type(column)

    def drop_all_tables(self) -> list[str]:
        """Drop every table, views first (otherwise they would be left broken)."""
        for row in self.reader.fetch_all("SELECT name FROM sqlite_master WHERE type = 'view' ORDER BY name"):
            self.execute(f"DROP VIEW IF EXISTS {self.quote(row['name'])}")
        return super().drop_all_tables()

    def column_sql(self, column: Column, creating: bool = False, foreign: bool = True) -> str:
        sql = f"{self.quote(column.name)} {self.type_sql(column)}"
        if column.auto_increment:
            return sql + " PRIMARY KEY AUTOINCREMENT"
        if not column.is_nullable:
            sql += " NOT NULL"
        sql += self.default_sql(column)
        if column.collation_name:
            sql += f" COLLATE {self.quote(column.collation_name)}"
        if column.generated is not None:
            expression, stored = column.generated
            sql += f" GENERATED ALWAYS AS ({expression}) {'STORED' if stored else 'VIRTUAL'}"
        sql += self.enum_check_sql(column)
        if foreign and not creating and column.foreign_key is not None:
            # SQLite doesn't add table constraints, but a new column can bring its own REFERENCES
            key = column.foreign_key
            sql += f" CONSTRAINT {self.quote(self.foreign_name(key))} {self.references_sql(key)}"
        return sql

    def boolean(self, value: bool) -> str:
        return "1" if value else "0"

    def expression(self, sql: str) -> str:
        return f"({sql})"  # SQLite wants default expressions in parentheses

    # -- changes ------------------------------------------------------------

    def run_operations(self, table: str, operations: list[Operation]) -> None:
        if not operations:
            return
        found = self.table_sql(table)
        self.strict = found is not None and "STRICT" in {t.upper for t in parse.parse_table(found[1]).options}
        try:
            self._run_operations(table, operations)
        finally:
            self.strict = False

    def _run_operations(self, table: str, operations: list[Operation]) -> None:
        batch: list[Operation] = []
        for operation in operations:
            # after a pending rebuild the table read now isn't the final one: queue it
            if (batch and operation.kind == "drop_column") or self._needs_rebuild(table, operation):
                batch.append(operation)  # consecutive rebuilds become a single one
                continue
            if batch:
                TableRebuilder(self).rebuild(table, batch)
                batch = []
            getattr(self, f"_{operation.kind}")(table, operation)
        if batch:
            TableRebuilder(self).rebuild(table, batch)

    def _needs_rebuild(self, table: str, operation: Operation) -> bool:
        if operation.kind == "add":
            return not self._can_add(operation.column)
        if operation.kind == "drop_column":
            return not all(self._can_drop(table, name) for name in operation.columns)
        return operation.kind in _REBUILD

    def _can_add(self, column: Column | None) -> bool:
        """``True`` if ``ALTER TABLE ... ADD COLUMN`` is enough (otherwise the table is rebuilt)."""
        assert column is not None
        if column.auto_increment or (column.generated is not None and column.generated[1]):
            return False
        if isinstance(column.default_value, Expression):
            return False  # SQLite doesn't accept computed defaults in ADD COLUMN
        return column.is_nullable or (column.has_default and column.default_value is not None)

    def _can_drop(self, table: str, name: str) -> bool:
        """``True`` if ``ALTER TABLE ... DROP COLUMN`` is enough: the column has no keys or indexes,
        and no constraint, generated column or index of other columns uses it."""
        found = self.table_sql(table)
        if found is None:
            return False  # the rebuild gives the error
        items = parse.parse_table(found[1]).items
        columns = [item for item in items if parse.is_column(item)]
        if len(columns) < 2 or not any(parse.same_name(item[0].identifier, name) for item in columns):
            return False  # SQLite won't drop the last column; a missing column: a clear error
        for item in items:
            if not parse.is_column(item):
                if parse.mentions(item[2:] if item[0].upper == "CONSTRAINT" else item, name):
                    return False
            elif parse.same_name(item[0].identifier, name):
                _, _, clauses = parse.split_column(item)
                if any(c.keyword in ("PRIMARY", "UNIQUE", "REFERENCES") for c in clauses):
                    return False
            elif parse.mentions(item[1:], name):
                return False
        return not any(
            parse.mentions(parse.index_columns(sql), name) for sql in self.objects("index", found[0])
        )

    def _add(self, table: str, operation: Operation) -> None:
        assert operation.column is not None
        self.execute(f"ALTER TABLE {self.quote(table)} ADD COLUMN {self.column_sql(operation.column)}")

    def _drop_column(self, table: str, operation: Operation) -> None:
        for name in operation.columns:
            self.execute(f"ALTER TABLE {self.quote(table)} DROP COLUMN {self.quote(name)}")

    def _fulltext(self, table: str, operation: Operation) -> None:
        raise MigrationError(
            f"SQLite has no full-text indexes ('{operation.name}'): full-text search is an FTS5 virtual "
            'table, to create with db.execute("CREATE VIRTUAL TABLE ... USING fts5(...)").'
        )

    def _rename_column(self, table: str, operation: Operation) -> None:
        assert operation.to is not None
        old, new = self.quote(operation.columns[0]), self.quote(operation.to)
        self.execute(f"ALTER TABLE {self.quote(table)} RENAME COLUMN {old} TO {new}")

    def _unique(self, table: str, operation: Operation) -> None:
        self.create_index(table, operation)

    _index = _unique

    def _drop_index(self, table: str, operation: Operation) -> None:
        assert operation.name is not None
        self.drop_index(operation.name)

    def _rename_index(self, table: str, operation: Operation) -> None:
        """SQLite doesn't rename indexes: drop it and create it again with the same SQL and the new name."""
        assert operation.name is not None and operation.to is not None
        row = self.reader.fetch_one(
            "SELECT sql FROM sqlite_master WHERE type = 'index' AND lower(name) = lower(?)", (operation.name,)
        )
        if row is None:
            raise MigrationError(f"The index '{operation.name}' doesn't exist.")
        if row["sql"] is None:
            raise MigrationError(
                f"The index '{operation.name}' comes from a table constraint: it can't be renamed."
            )
        self.drop_index(operation.name)
        self.execute(parse.rename_index(row["sql"], operation.to))

    # -- rebuild ------------------------------------------------------------

    # -- reading the catalog -------------------------------------------------

    def table_sql(self, table: str) -> tuple[str, str] | None:
        row = self.reader.fetch_one(
            "SELECT name, sql FROM sqlite_master WHERE type = 'table' AND lower(name) = lower(?)", (table,)
        )
        return None if row is None else (row["name"], row["sql"])

    def objects(self, kind: str, table: str) -> list[str]:
        rows = self.reader.fetch_all(
            "SELECT sql FROM sqlite_master "
            "WHERE type = ? AND tbl_name = ? AND sql IS NOT NULL ORDER BY rowid",
            (kind, table),
        )
        return [row["sql"] for row in rows]


# -- foreign keys during a migration: suspended, then checked before the commit --


@contextmanager
def foreign_keys_suspended(db: Connection) -> Iterator[Callable[[], None]]:
    """On SQLite, suspend the foreign key check during a migration.

    Rebuilding a table means dropping it: with foreign keys on, SQLite would apply the
    ``ON DELETE CASCADE`` of the tables that reference it, deleting their rows.
    As SQLite's documentation asks, the check is suspended before the transaction and
    restored after; call the returned function before the commit: it makes the migration
    fail if it left broken references.

    With foreign keys off on the connection (Remige turns them on) nothing changes.
    """
    raw: Any = db.raw
    if not db.fetch_value("PRAGMA foreign_keys"):
        yield lambda: None
        return
    _set_foreign_keys(raw, on=False)
    try:
        yield lambda: _check_foreign_keys(db)
    finally:
        _set_foreign_keys(raw, on=True)


def _set_foreign_keys(raw: Any, on: bool) -> None:
    # the PRAGMA has no effect inside a transaction: leave transactional mode for a moment
    # (with autocommit=False there's always one open), with no pending changes
    raw.autocommit = True
    raw.execute(f"PRAGMA foreign_keys = {'ON' if on else 'OFF'}")
    raw.autocommit = False


def _check_foreign_keys(db: Connection) -> None:
    broken = db.fetch_all("PRAGMA foreign_key_check")
    if broken:
        first = broken[0]
        count = "1 broken reference" if len(broken) == 1 else f"{len(broken)} broken references"
        raise MigrationError(
            f"{count} after the changes: e.g. row {first['rowid']} of "
            f"'{first['table']}' references '{first['parent']}', which has no matching row."
        )
