"""Il :class:`DataExporter`: schema e dati del database in un file SQL, per un database a scelta.

``remige db:export backup.sql`` scrive l'SQL per il database della connessione;
``--dialect postgresql`` (o ``sqlite``) lo scrive per un altro database. Lo schema passa per
lo schema builder: ogni tabella è letta (:meth:`Dialect.inspect`), ricostruita come
:class:`Table` (:func:`reflect`) e scritta dal dialetto di destinazione. I dati diventano
``INSERT`` con i letterali di quel database.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from ..connection import Connection
from ..schema import Schema
from ..schema.dialects import Dialect
from ..schema.inspection import TableInfo, dependency_order
from ..schema.reflect import read_tables, reflect
from ..schema.table import Table
from . import script
from .script import SqlRecorder

#: righe per ``INSERT``: istruzioni non troppo lunghe, ma non una per riga.
CHUNK = 100


class DataExporter:
    """Scrive schema e dati in SQL.

    Args:
        db: la connessione da cui leggere.
        scheme: il database della connessione (``sqlite``, ``postgresql``, ...).
        migrations_table: la tabella delle migrazioni: con ``data_only`` si salta (il database
            di destinazione ha già la sua, scritta da ``remige migrate``).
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
        """Le righe del file SQL, una alla volta (anche per tabelle grandi).

        Args:
            dialect: il database per cui scrivere l'SQL (default: quello della connessione).
            tables: solo queste tabelle (default: tutte).
            schema: con ``False`` solo i dati (``--data-only``), da importare in un database
                già creato con ``remige migrate``.
            data: con ``False`` solo lo schema (``--schema-only``).
        """
        plan = self._plan(dialect, tables, schema, data)
        count = f"{len(plan.order)} {'tabella' if len(plan.order) == 1 else 'tabelle'}"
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
        """Un file per tabella (``--per-table``): ``(nome del file, righe)``, nell'ordine giusto.

        I file si chiamano ``001_teams.sql``, ``002_users.sql``, ...: il numero è l'ordine delle
        chiavi esterne (prima le tabelle riferite), quindi eseguiti in ordine di nome ricreano
        il database. Ognuno ha l'intestazione e la sua transazione, e si può eseguire da solo.
        Dove le chiavi esterne si aggiungono dopo i dati (PostgreSQL), arrivano in un ultimo
        file, ``<n>_foreign_keys.sql``. Gli argomenti sono quelli di :meth:`export`.
        """
        plan = self._plan(dialect, tables, schema, data)
        deferred: list[Table | None] = []
        for position, name in enumerate(plan.order, start=1):
            lines, later = plan.create(name) if schema else ([], None)
            deferred.append(later)
            yield f"{position:03d}_{_file_name(name)}.sql", self._table_file(plan, name, lines)
        keys = list(plan.foreign_keys(deferred))
        if keys:
            body = [*plan.opening("chiavi esterne"), *keys, *plan.closing()]
            yield f"{len(plan.order) + 1:03d}_foreign_keys.sql", iter(body)

    def _table_file(self, plan: _Plan, name: str, create: list[str]) -> Iterator[str]:
        yield from plan.opening(f"tabella {name}")
        yield from create
        if plan.data:
            yield from self._rows(plan.infos[name], plan.target)
        yield from plan.closing()

    def _plan(self, dialect: str | None, tables: Sequence[str] | None, schema: bool, data: bool) -> _Plan:
        target_scheme = dialect or self.scheme
        recorder = SqlRecorder()
        # le letture del dialetto (es. se la tabella esiste) danno risultati vuoti e non finiscono nel file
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
        # solo i dati: la tabella delle migrazioni c'è già nel database di destinazione
        return read_tables(self.source, tables, skip="" if schema else self.migrations_table)

    def _rows(self, info: TableInfo, target: Dialect) -> Iterator[str]:
        """Gli ``INSERT`` della tabella, a blocchi di :data:`CHUNK` righe."""
        columns = info.stored_columns  # le colonne calcolate si ricalcolano da sole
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
                yield f"-- {info.name}"
            values = ",\n    ".join(
                "("
                + ", ".join(target.literal(_value(value, i in booleans)) for i, value in enumerate(row))
                + ")"
                for row in rows
            )
            yield f"INSERT INTO {target.quote(info.name)} ({names}) VALUES\n    {values};"
            count += len(rows)
        if count:
            yield from (f"{statement};" for statement in target.after_data_sql(info))


@dataclass
class _Plan:
    """Cosa esportare e per quale database: i pezzi comuni a :meth:`DataExporter.export` e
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
        """SQLite: le chiavi esterne stanno solo nella ``CREATE TABLE``."""
        return self.target.add_includes_foreign

    def opening(self, what: str) -> Iterator[str]:
        yield script.header(Schema.database_name(self.target_scheme))
        parts = [part for part, wanted in (("schema", self.schema), ("dati", self.data)) if wanted]
        source = Schema.database_name(self.source_scheme)
        yield f"-- remige db:export da {source}: {' e '.join(parts)}, {what}."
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
        """La ``CREATE TABLE`` di ``name`` e, dove si aggiungono dopo, le sue chiavi esterne."""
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
    """Il nome di una tabella usabile in un nome di file."""
    return re.sub(r"[^\w.-]", "_", table)


def _value(value: Any, boolean: bool) -> Any:
    """SQLite salva i booleani come 0 e 1: per PostgreSQL tornano ``True`` e ``False``."""
    if boolean and isinstance(value, int) and not isinstance(value, bool):
        return bool(value)
    return value


def _take_foreign_keys(table: Table) -> Table:
    """Toglie le chiavi esterne da ``table`` e le restituisce in una modifica a parte.

    Si aggiungono dopo i dati: le tabelle si possono riferire a vicenda, e le righe
    entrano senza dover rispettare un ordine.
    """
    later = Table(table.name, creating=False)
    later.operations = [operation for operation in table.operations if operation.kind == "foreign"]
    table.operations = [operation for operation in table.operations if operation.kind != "foreign"]
    return later


def _render(
    recorder: SqlRecorder, target: Dialect, action: Callable[[Table], None], table: Table
) -> Iterator[str]:
    """L'SQL che il dialetto scrive per ``action(table)`` (create/alter), senza eseguirlo."""
    recorder.statements.clear()
    action(table)
    for sql, params in recorder.statements:
        yield f"{script.inline(sql, params, target)};"
