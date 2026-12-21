"""The :class:`DataExporter`: schema and data of the database in an SQL file, for a database of choice.

``remige db:export backup.sql`` writes the SQL for the database of the connection;
``--dialect postgresql`` (or ``sqlite``) writes it for another database. The schema goes through
the schema builder: every table is read (:meth:`Dialect.inspect`), rebuilt as a
:class:`Table` (:func:`reflect`) and written by the target dialect. The data becomes
``INSERT`` statements with the literals of that database.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from ....exceptions import DataTransferError, MigrationError
from ..connection import Connection
from ..schema import Schema
from ..schema.dialects import Dialect
from ..schema.inspection import TableInfo, dependency_order
from ..schema.reflect import read_tables, reflect
from ..schema.table import Table
from . import script
from .script import SqlRecorder

#: rows per ``INSERT``: statements not too long, but not one per row.
CHUNK = 100


class DataExporter:
    """Writes schema and data as SQL.

    Args:
        db: the connection to read from.
        scheme: the database of the connection (``sqlite``, ``postgresql``, ...).
        migrations_table: the migrations table: with data only it is skipped (the target
            database already has its own, written by ``remige migrate``).
    """

    def __init__(self, db: Connection, scheme: str, migrations_table: str = "migrations") -> None:
        self.db = db
        self.scheme = scheme
        self.migrations_table = migrations_table
        self.source = Schema(db, scheme).dialect

    def export(
        self,
        dialect: str | None = None,
        tables: Sequence[str] | None = None,
        schema: bool = True,
        data: bool = True,
    ) -> Iterator[str]:
        """The lines of the SQL file, one at a time (big tables too).

        Args:
            dialect: the database to write the SQL for (default: the one of the connection).
            tables: only these tables (default: all of them).
            schema: with ``False`` only the data (``--data-only``), to import into a database
                already created with ``remige migrate``.
            data: with ``False`` only the schema (``--schema-only``).
        """
        plan = self._plan(dialect, tables, schema, data)
        count = f"{len(plan.order)} {'table' if len(plan.order) == 1 else 'tables'}"
        yield from plan.opening(count)
        deferred: list[Table | None] = []
        if schema:
            for name in plan.order:
                lines, later = plan.create(name)
                deferred.append(later)
                yield from lines
        if data:
            for name in plan.order:
                yield from self._rows(plan.infos[name], plan.target)
        yield from plan.foreign_keys(deferred)
        yield from plan.closing()

    def export_files(
        self,
        dialect: str | None = None,
        tables: Sequence[str] | None = None,
        schema: bool = True,
        data: bool = True,
    ) -> Iterator[tuple[str, Iterator[str]]]:
        """One file per table (``--per-table``): ``(file name, lines)``, in the right order.

        The files are called ``001_teams.sql``, ``002_users.sql``, ...: the number is the order of the
        foreign keys (the referenced tables first), so run in name order they rebuild the
        database. Each one has the header and its own transaction, and can be run on its own.
        Where the foreign keys are added after the data (PostgreSQL), they come in a last
        file, ``<n>_foreign_keys.sql``. The arguments are those of :meth:`export`.
        """
        plan = self._plan(dialect, tables, schema, data)
        deferred: list[Table | None] = []
        for position, name in enumerate(plan.order, start=1):
            lines, later = plan.create(name) if schema else ([], None)
            deferred.append(later)
            yield f"{position:03d}_{_file_name(name)}.sql", self._table_file(plan, name, lines)
        keys = list(plan.foreign_keys(deferred))
        if keys:
            body = [*plan.opening("foreign keys"), *keys, *plan.closing()]
            yield f"{len(plan.order) + 1:03d}_foreign_keys.sql", iter(body)

    def _table_file(self, plan: _Plan, name: str, create: list[str]) -> Iterator[str]:
        yield from plan.opening(f"table {name}")
        yield from create
        if plan.data:
            yield from self._rows(plan.infos[name], plan.target)
        yield from plan.closing()

    def _plan(self, dialect: str | None, tables: Sequence[str] | None, schema: bool, data: bool) -> _Plan:
        target_scheme = dialect or self.scheme
        recorder = SqlRecorder()
        # the dialect's reads (e.g. whether the table exists) give empty results and stay out of the file
        target = Schema.dialect_class(target_scheme)(recorder, SqlRecorder())
        infos = self._inspect(tables, schema)
        return _Plan(
            source=self.source,
            source_scheme=self.scheme,
            target_scheme=target_scheme,
            target=target,
            recorder=recorder,
            infos=infos,
            order=dependency_order(infos),
            schema=schema,
            data=data,
        )

    def _inspect(self, tables: Sequence[str] | None, schema: bool) -> dict[str, TableInfo]:
        # data only: the migrations table is already in the target database
        return read_tables(self.source, tables, skip="" if schema else self.migrations_table)

    def _rows(self, info: TableInfo, target: Dialect) -> Iterator[str]:
        """The ``INSERT`` statements of the table, in blocks of :data:`CHUNK` rows."""
        columns = info.stored_columns  # the generated columns compute themselves again
        if not columns:
            return
        booleans = {
            position
            for position, name in enumerate(columns)
            if self.source.abstract_type(info.column(name))[0] == "boolean"
        }
        names = ", ".join(target.quote(name) for name in columns)
        order = f" ORDER BY {', '.join(target.quote(name) for name in info.primary)}" if info.primary else ""
        cursor = self.db.execute(f"SELECT {names} FROM {target.quote(info.name)}{order}")
        count = 0
        while rows := cursor.fetchmany(CHUNK):
            if not count:
                yield ""
                yield script.comment(info.name)
            values = ",\n    ".join(
                "("
                + ", ".join(
                    _literal(target, info, columns, i, value, i in booleans) for i, value in enumerate(row)
                )
                + ")"
                for row in rows
            )
            yield f"INSERT INTO {target.quote(info.name)} ({names}) VALUES\n    {values};"
            count += len(rows)
        if count:
            yield from (f"{statement};" for statement in target.after_data_sql(info))


@dataclass
class _Plan:
    """What to export and for which database: the parts shared by :meth:`DataExporter.export` and
    :meth:`DataExporter.export_files`."""

    source: Dialect
    source_scheme: str
    target_scheme: str
    target: Dialect
    recorder: SqlRecorder
    infos: dict[str, TableInfo]
    order: list[str]
    schema: bool
    data: bool

    @property
    def inline_foreign(self) -> bool:
        """SQLite: the foreign keys only fit in the ``CREATE TABLE``."""
        return self.target.add_includes_foreign

    def opening(self, what: str) -> Iterator[str]:
        yield script.header(Schema.database_name(self.target_scheme))
        parts = [part for part, wanted in (("schema", self.schema), ("data", self.data)) if wanted]
        source = Schema.database_name(self.source_scheme)
        yield script.comment(f"remige db:export from {source}: {' and '.join(parts)}, {what}.")
        yield ""
        if self.inline_foreign:
            yield "PRAGMA foreign_keys = OFF;"
        yield "BEGIN;"

    def closing(self) -> Iterator[str]:
        yield ""
        yield "COMMIT;"
        if self.inline_foreign:
            yield "PRAGMA foreign_keys = ON;"

    def create(self, name: str) -> tuple[list[str], Table | None]:
        """The ``CREATE TABLE`` of ``name`` and, where they are added later, its foreign keys."""
        same = Schema.same_database(self.target_scheme, self.source_scheme)
        table = reflect(self.infos[name], self.source, same_database=same)
        later = None if self.inline_foreign else _take_foreign_keys(table)
        return ["", *_render(self.recorder, self.target, self.target.create, table)], later

    def foreign_keys(self, deferred: Sequence[Table | None]) -> Iterator[str]:
        for table in deferred:
            if table is not None and table.operations:
                yield ""
                yield from _render(self.recorder, self.target, self.target.alter, table)


def _file_name(table: str) -> str:
    """The name of a table, usable in a file name."""
    return re.sub(r"[^\w.-]", "_", table)


def _literal(
    target: Dialect, info: TableInfo, columns: Sequence[str], position: int, value: Any, boolean: bool
) -> str:
    """The value as a literal of the target database; an error says which table and column."""
    try:
        return target.literal(_value(value, boolean))
    except MigrationError as exc:  # e.g. a NUL in a text for PostgreSQL, a NaN
        raise DataTransferError(f"Table {info.name}, column {columns[position]}: {exc}") from None


def _value(value: Any, boolean: bool) -> Any:
    """SQLite stores booleans as 0 and 1: for PostgreSQL they go back to ``True`` and ``False``."""
    if boolean and isinstance(value, int) and not isinstance(value, bool):
        return bool(value)
    return value


def _take_foreign_keys(table: Table) -> Table:
    """Takes the foreign keys out of ``table`` and returns them in a separate change.

    They are added after the data: the tables can refer to each other, and the rows
    go in without having to follow an order.
    """
    later = Table(table.name, creating=False)
    later.operations = [operation for operation in table.operations if operation.kind == "foreign"]
    table.operations = [operation for operation in table.operations if operation.kind != "foreign"]
    return later


def _render(
    recorder: SqlRecorder, target: Dialect, action: Callable[[Table], None], table: Table
) -> Iterator[str]:
    """The SQL the dialect writes for ``action(table)`` (create/alter), without running it."""
    recorder.statements.clear()
    action(table)
    for sql, params in recorder.statements:
        yield f"{script.inline(sql, params, target)};"
