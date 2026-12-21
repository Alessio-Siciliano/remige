"""The :class:`Dialect`: the base class of the dialects, with the part shared by every database.

It translates a :class:`Table` into SQL and runs it: quoted names, default values, the
``CREATE TABLE``, the order of the changes. Each database has its own subclass
(:class:`PostgresDialect`, :class:`SQLiteDialect`) for what differs: the types, the
definition of a column, how each change runs.
"""

from __future__ import annotations

import enum
import ipaddress
import json
import math
import uuid
from collections.abc import Iterator
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any, ClassVar

from .....exceptions import MigrationError
from ...connection import Connection
from ..column import Column, Expression, ForeignKey
from ..inspection import ColumnInfo, TableInfo
from ..table import Operation, Table, index_name


class Dialect:
    """The SQL of a database for the schema builder.

    Args:
        db: the connection the changes run on.
        reader: the connection to read the current structure from (tables, columns). It's
            ``db`` itself, except in ``--pretend``, where the changes are only recorded.
    """

    #: the SQL type of each abstract type; ``{length}``, ``{precision}``, ``{scale}`` from the parameters.
    types: ClassVar[dict[str, str]] = {}
    #: with ``True`` an added column brings its foreign key along (SQLite).
    add_includes_foreign: ClassVar[bool] = False
    #: the database name in SQL files (``-- remige: dialect=sqlite``, ``sqlite-schema.sql``).
    name: ClassVar[str] = ""

    def __init__(self, db: Connection, reader: Connection) -> None:
        self.db = db
        self.reader = reader

    # -- schema:dump ----------------------------------------------------------

    def dump_schema(self, url: str) -> str:
        """The ``CREATE`` statements of the whole schema, for ``schema:dump`` (``url`` for external tools)."""
        raise MigrationError(f"schema:dump is not supported for the database '{self.name}'.")

    def load_schema(self, url: str, sql: str, file: str) -> None:
        """Run the schema file in a single transaction (``migrate`` on an empty database)."""
        raise MigrationError(f"Loading the schema is not supported for the database '{self.name}'.")

    def schema_table(self, table: str) -> str:
        """The name of the migrations table in the ``INSERT`` statements of the schema file."""
        return table

    # -- tables --------------------------------------------------------------

    def create(self, definition: Table) -> None:
        """``CREATE TABLE`` with columns, primary key and foreign keys; then the indexes."""
        table = definition.name
        columns = definition.columns
        if not columns:
            raise MigrationError(f"create('{table}'): the table has no columns.")
        changed = [c.name for c in columns if c.is_change]
        if changed:
            raise MigrationError(
                f"create('{table}'): change() only works in schema.table(...) (column '{changed[0]}')."
            )
        if "if_not_exists" in definition.options and self.has_table(table):
            return  # nothing to do, not even indexes and comments: the table is already there
        items = [self.column_sql(column, creating=True) for column in columns]
        later: list[Operation] = []
        for column in columns:
            if column.is_primary and not column.auto_increment:
                items.append(self.primary_sql(table, [column.name], None))
            if column.foreign_key is not None:
                items.append(self.foreign_sql(column.foreign_key))
            later.extend(self.index_operations(column))
        for operation in definition.operations:
            if operation.kind == "primary":
                items.append(self.primary_sql(table, operation.columns, operation.name))
            elif operation.kind == "foreign":
                assert operation.foreign is not None
                items.append(self.foreign_sql(operation.foreign))
            elif operation.kind == "check":
                items.append(self.check_sql(operation))
            elif operation.kind != "column":
                later.append(operation)
        body = ",\n    ".join(items)
        options = definition.options
        prefix = "".join(f"{word} " for word in self.table_prefix(options))
        exists = "IF NOT EXISTS " if "if_not_exists" in options else ""
        suffix = "".join(f" {word}" for word in [", ".join(self.table_suffix(options))] if word)
        self.execute(f"CREATE {prefix}TABLE {exists}{self.quote(table)} (\n    {body}\n){suffix}")
        self.created(definition, table)
        self.run_operations(table, later)
        self.comments(definition, table)

    def table_prefix(self, options: set[str]) -> list[str]:
        """The words between ``CREATE`` and ``TABLE`` for the table options (e.g. ``TEMPORARY``)."""
        return ["TEMPORARY"] if "temporary" in options else []

    def table_suffix(self, options: set[str]) -> list[str]:
        """The options after the closing parenthesis of ``CREATE TABLE`` (e.g. SQLite ``STRICT``)."""
        return []

    def created(self, definition: Table, table: str) -> None:
        """After the ``CREATE TABLE``, before the indexes: for the steps specific to a database."""

    def alter(self, definition: Table) -> None:
        """The changes to an existing table, in the order they're written.

        The table's ``rename()`` and ``drop()`` close the changes written before them; after
        ``rename()`` the others apply to the new name, after ``drop()`` there can be none.
        """
        table = definition.name
        pending: list[Operation] = []
        operations = list(self.expand(definition.operations))
        for position, operation in enumerate(operations):
            if operation.kind not in ("rename_table", "drop_table"):
                pending.append(operation)
                continue
            self.run_operations(table, pending)
            pending = []
            if operation.kind == "rename_table":
                assert operation.to is not None
                self.rename(table, operation.to)
                table = operation.to
                continue
            if position != len(operations) - 1:
                raise MigrationError(f"table('{definition.name}'): the table can't be changed after drop().")
            self.drop(table, if_exists=operation.name == "if_exists")
            return
        self.run_operations(table, pending)
        self.comments(definition, table)

    def drop(self, table: str, if_exists: bool = False) -> None:
        self.execute(f"DROP TABLE {'IF EXISTS ' if if_exists else ''}{self.quote(table)}")

    def rename(self, old: str, new: str) -> None:
        self.execute(f"ALTER TABLE {self.quote(old)} RENAME TO {self.quote(new)}")

    # -- reading -------------------------------------------------------------

    def has_table(self, table: str) -> bool:
        raise NotImplementedError

    def columns(self, table: str) -> list[str]:
        """The column names of the table, in order (empty if the table doesn't exist)."""
        raise NotImplementedError

    def has_column(self, table: str, column: str) -> bool:
        return column.lower() in {name.lower() for name in self.columns(table)}

    def tables(self) -> list[str]:
        """The table names of the database (of the current schema), in alphabetical order."""
        raise NotImplementedError

    def inspect(self, table: str) -> TableInfo:
        """The table structure as it is in the database (for ``schema:import`` and ``db:export``)."""
        raise NotImplementedError

    def abstract_type(self, column: ColumnInfo) -> tuple[str, dict[str, Any]]:
        """The :class:`Table` type for a column read from the database: ``("string", {"length": 80})``.

        What isn't recognized becomes ``("custom", {"sql_type": ...})``.
        """
        return "custom", {"sql_type": column.sql_type}

    def portable_expression(self, sql: str) -> str:
        """An expression read from this database (``CHECK``, generated columns, indexes), to
        write for another one: it removes what exists only here. By default it's unchanged."""
        return sql

    def after_data_sql(self, info: TableInfo) -> list[str]:
        """The SQL to run after inserting rows with their own id: it realigns the counters."""
        return [
            statement
            for column in info.columns
            if column.auto_increment
            for statement in self.sync_auto_increment_sql(info.name, column.name)
        ]

    def sync_auto_increment_sql(self, table: str, column: str) -> list[str]:
        """The SQL that restarts the counter of ``column`` after the highest value.

        None by default: on SQLite the counter looks at the highest value by itself.
        """
        return []

    def drop_all_tables(self) -> list[str]:
        """Drop every table; return the names of the dropped ones."""
        tables = self.tables()
        for table in tables:
            self.drop(table, if_exists=True)
        return tables

    # -- changes: for subclasses ----------------------------------------------

    def run_operations(self, table: str, operations: list[Operation]) -> None:
        """Run the changes, in order (``add``, ``change``, ``drop_column``, ...)."""
        raise NotImplementedError

    def column_sql(self, column: Column, creating: bool = False) -> str:
        """The definition of a column, e.g. ``"email" VARCHAR(255) NOT NULL``."""
        raise NotImplementedError

    def comments(self, definition: Table, table: str) -> None:
        """Table and column comments, where the database supports them (``table``: the final name)."""

    # -- shared parts --------------------------------------------------------

    def expand(self, operations: list[Operation]) -> Iterator[Operation]:
        """Turn the columns into ``add``/``change``, followed by the indexes and keys they ask for."""
        for operation in operations:
            column = operation.column
            if column is None:
                yield operation
                continue
            kind = "change" if column.is_change else "add"
            yield Operation(kind, [column.name], column=column)
            if column.is_primary and not column.auto_increment:
                yield Operation("primary", [column.name])
            if column.foreign_key is not None and (column.is_change or not self.add_includes_foreign):
                yield Operation("foreign", list(column.foreign_key.columns), foreign=column.foreign_key)
            yield from self.index_operations(column)

    def index_operations(self, column: Column) -> Iterator[Operation]:
        """The indexes asked for by ``unique()``/``index()`` on a column."""
        for flag, kind in ((column.unique_index, "unique"), (column.plain_index, "index")):
            if flag:
                yield Operation(kind, [column.name], flag if isinstance(flag, str) else None)

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        self.db.execute(sql, params)

    def quote(self, name: str) -> str:
        """A name in double quotes, valid in SQLite and PostgreSQL: ``"users"``."""
        if "\x00" in name:
            raise ValueError(f"The name {name!r} holds the NUL character: no database accepts it.")
        return '"' + name.replace('"', '""') + '"'

    def quote_list(self, names: list[str]) -> str:
        return ", ".join(self.quote(name) for name in names)

    def type_sql(self, column: Column) -> str:
        """The SQL type of the column; ``{fsp}`` in the templates is the seconds precision, e.g. ``(3)``."""
        if column.type == "custom":
            return str(column.params["sql_type"])
        try:
            template = self.types[column.type]
        except KeyError:
            raise MigrationError(
                f"Type '{column.type}' is not available for {type(self).__name__} (column '{column.name}')."
            ) from None
        precision = column.params.get("precision")
        fsp = f"({precision})" if precision is not None else ""
        return template.format(**{**column.params, "fsp": fsp})

    def enum_check_name(self, column: Column) -> str:
        """The name of the ``CHECK`` constraint of an ``enum`` column: ``<table>_<column>_check``."""
        return f"{column.table}_{column.name}_check"

    def enum_check_sql(self, column: Column) -> str:
        """`` CONSTRAINT ... CHECK ("c" IN (...))`` for an ``enum`` column, otherwise empty."""
        if column.type != "enum":
            return ""
        values = ", ".join(self.literal(value) for value in column.params["values"])
        return (
            f" CONSTRAINT {self.quote(self.enum_check_name(column))} "
            f"CHECK ({self.quote(column.name)} IN ({values}))"
        )

    def check_sql(self, operation: Operation) -> str:
        """``CONSTRAINT name CHECK (expression)``, as a table constraint."""
        assert operation.name is not None
        return f"CONSTRAINT {self.quote(operation.name)} CHECK ({operation.expression})"

    def primary_sql(self, table: str, columns: list[str], name: str | None) -> str:
        name = name or f"{table}_pkey"
        return f"CONSTRAINT {self.quote(name)} PRIMARY KEY ({self.quote_list(columns)})"

    def foreign_sql(self, key: ForeignKey) -> str:
        """``CONSTRAINT name FOREIGN KEY (columns) REFERENCES ...``, as a table constraint."""
        return (
            f"CONSTRAINT {self.quote(self.foreign_name(key))} "
            f"FOREIGN KEY ({self.quote_list(key.columns)}) {self.references_sql(key)}"
        )

    def foreign_name(self, key: ForeignKey) -> str:
        return key.name or index_name(key.table, key.columns, "foreign")

    def references_sql(self, key: ForeignKey) -> str:
        """``REFERENCES table (columns)`` with the actions ``ON DELETE``/``ON UPDATE``."""
        if not key.on_table:
            raise MigrationError(
                f"The foreign key on {key.columns} of '{key.table}' doesn't say which table it references: "
                "add .references('table')."
            )
        sql = f"REFERENCES {self.quote(key.on_table)} ({self.quote_list(key.on_columns)})"
        if key.delete_action:
            sql += f" ON DELETE {key.delete_action.upper()}"
        if key.update_action:
            sql += f" ON UPDATE {key.update_action.upper()}"
        return sql

    def create_index(self, table: str, operation: Operation, columns: str | None = None) -> None:
        """``CREATE [UNIQUE] INDEX``, with method (``USING``), expressions and condition (``WHERE``).

        ``columns``: the SQL between the parentheses, if it isn't the operation's columns (e.g. full-text).
        """
        unique = operation.kind == "unique"
        name = operation.name or index_name(table, operation.columns, operation.kind)
        if columns is None:
            columns = ", ".join(self.index_column(column) for column in operation.columns)
        using = f" USING {self.index_algorithm(operation.algorithm)}" if operation.algorithm else ""
        where = f" WHERE {operation.where}" if operation.where else ""
        self.execute(
            f"CREATE {'UNIQUE ' if unique else ''}INDEX {self.quote(name)} "
            f"ON {self.quote(table)}{using} ({columns}){where}"
        )

    def index_column(self, column: Any) -> str:
        """An index column in quotes, or an expression as it is."""
        return column.sql if isinstance(column, Expression) else self.quote(column)

    def index_algorithm(self, algorithm: str) -> str:
        """The index method (``USING ...``), if the database has more than one."""
        raise MigrationError(
            f"{type(self).__name__} has no index methods (algorithm='{algorithm}', "
            "spatial_index()): use a plain index."
        )

    def drop_index(self, name: str) -> None:
        self.execute(f"DROP INDEX {self.quote(name)}")

    def default_sql(self, column: Column) -> str:
        """The column's `` DEFAULT ...``, or an empty string if it has no default."""
        if not column.has_default:
            return ""
        return f" DEFAULT {self.literal(column.default_value)}"

    def literal(self, value: Any) -> str:
        """A Python value as an SQL literal (strings in single quotes, with the quotes doubled).

        Used by column defaults, ``db:export`` and the ``migrate --pretend --output`` files.
        """
        if isinstance(value, Expression):
            return self.expression(value.sql)
        if isinstance(value, enum.Enum):
            return self.literal(value.value)
        if value is None:
            return "NULL"
        if isinstance(value, bool):
            return self.boolean(value)
        if isinstance(value, int):
            return str(value)
        if isinstance(value, float | Decimal):
            if not math.isfinite(value):
                raise MigrationError(f"Invalid value in SQL: {value!r}.")
            return str(value)
        if isinstance(value, str):
            return self.string(value)
        if isinstance(value, datetime):
            return self.string(value.isoformat(sep=" "))
        if isinstance(value, date | time):
            return self.string(value.isoformat())
        if isinstance(value, dict | list):
            return self.string(json.dumps(value))
        if isinstance(value, bytes | bytearray | memoryview):
            return self.binary(bytes(value))
        if isinstance(value, uuid.UUID | ipaddress.IPv4Address | ipaddress.IPv6Address):
            return self.string(str(value))
        if isinstance(value, ipaddress.IPv4Network | ipaddress.IPv6Network):
            return self.string(str(value))
        raise MigrationError(f"Don't know how to write {value!r} in SQL: use Expression(...).")

    def string(self, value: str) -> str:
        if "\0" in value:
            # a NUL in the middle of a literal would cut it (and the file) short: the UTF-8
            # bytes, read back as text, give the same value
            return f"CAST(X'{value.encode('utf-8', 'surrogatepass').hex()}' AS TEXT)"
        return "'" + value.replace("'", "''") + "'"

    def boolean(self, value: bool) -> str:
        return "TRUE" if value else "FALSE"

    def binary(self, value: bytes) -> str:
        return f"X'{value.hex()}'"

    def expression(self, sql: str) -> str:
        return sql
