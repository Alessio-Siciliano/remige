"""The :class:`TableRebuilder`: the changes SQLite can't make with ``ALTER TABLE``.

To change a column, drop one with indexes or constraints, add or remove primary keys,
foreign keys and ``CHECK`` constraints, SQLite has no statement: the table is
rebuilt, as SQLite's documentation describes.

1. save the table's indexes and triggers, and the ``AUTOINCREMENT`` counter;
2. create the new table with a temporary name, starting from the original text of the
   ``CREATE TABLE`` (so ``CHECK`` constraints, collations and generated columns stay);
3. copy the data, drop the old table and rename the new one;
4. create the indexes and triggers again, and put the counter back.

Everything happens in the migration's transaction: if a step fails, nothing is left
half done. Foreign keys are suspended during the migration (see
:func:`.dialect.foreign_keys_suspended`).

:class:`TableText` is the text of the original ``CREATE TABLE``, split into columns and constraints
by the :mod:`.parser`: each change edits only the piece it concerns.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING, Any

from ......exceptions import MigrationError
from ....errors import IntegrityError
from ...table import Operation
from . import parser as parse

if TYPE_CHECKING:
    from .dialect import SQLiteDialect


class TableRebuilder:
    """Rebuilds tables on behalf of the :class:`SQLiteDialect`."""

    def __init__(self, dialect: SQLiteDialect) -> None:
        self.dialect = dialect
        self.reader = dialect.reader
        self.execute = dialect.execute
        self.quote = dialect.quote

    def rebuild(self, table: str, operations: list[Operation]) -> None:
        """Create the table again with the changes, keeping data, indexes, triggers and constraints."""
        found = self.dialect.table_sql(table)
        if found is None:
            raise MigrationError(f"The table '{table}' doesn't exist.")
        name, sql = found
        text = TableText(self.dialect, name, parse.parse_table(sql))
        for operation in operations:
            getattr(text, operation.kind)(operation)

        indexes = self.dialect.objects("index", name)
        triggers = self.dialect.objects("trigger", name)
        sequence = self._sequence(name)
        old_columns = self._stored_columns(name)

        temporary = f"__remige_tmp_{name}"
        self.execute(text.create_sql(temporary))
        copy = [
            (column, text.using.get(column.lower(), self.quote(old_columns[column.lower()])))
            for column in self._stored_columns(temporary).values()
            if column.lower() in old_columns
        ]
        if copy:
            targets = ", ".join(self.quote(target) for target, _ in copy)
            sources = ", ".join(source for _, source in copy)
            into, source = self.quote(temporary), self.quote(name)
            insert = f"INSERT INTO {into} ({targets}) SELECT {sources} FROM {source}"
            try:
                self.execute(insert)
            except IntegrityError as exc:
                raise _on_table(exc, name) from None  # the values stay out (see errors.py)
        self.execute(f"DROP TABLE {self.quote(name)}")
        # with legacy_alter_table the rename doesn't check the views and triggers that use the table:
        # right now the table "doesn't exist", and the check would fail
        legacy = self.reader.fetch_value("PRAGMA legacy_alter_table")
        self.execute("PRAGMA legacy_alter_table = ON")
        self.execute(f"ALTER TABLE {self.quote(temporary)} RENAME TO {self.quote(name)}")
        if not legacy:
            self.execute("PRAGMA legacy_alter_table = OFF")
        for index_sql in indexes:
            if not any(parse.mentions(parse.index_columns(index_sql), c) for c in text.dropped):
                self.execute(index_sql)
        for trigger_sql in triggers:
            self.execute(trigger_sql)
        if sequence is not None and text.autoincrement:
            self.execute("DELETE FROM sqlite_sequence WHERE name = ?", (name,))
            self.execute("INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)", (name, sequence))
        for operation in operations:
            if operation.column is not None and operation.column.auto_increment:
                self.dialect.set_start(name, operation.column)

    def _sequence(self, table: str) -> Any:
        """The table's ``AUTOINCREMENT`` counter, or ``None``."""
        if not self.reader.fetch_value("SELECT count(*) FROM sqlite_master WHERE name = 'sqlite_sequence'"):
            return None
        return self.reader.fetch_value("SELECT seq FROM sqlite_sequence WHERE name = ?", (table,))

    def _stored_columns(self, table: str) -> dict[str, str]:
        """The columns that hold data (not generated): ``{lowercase name: name}``."""
        rows = self.reader.fetch_all("SELECT name, hidden FROM pragma_table_xinfo(?)", (table,))
        return {row["name"].lower(): row["name"] for row in rows if row["hidden"] not in (2, 3)}


class TableText:
    """The ``CREATE TABLE`` being rebuilt: columns and constraints as text, changed one at a time."""

    def __init__(self, dialect: SQLiteDialect, table: str, parsed: parse.TableSql) -> None:
        self.dialect = dialect
        self.table = table
        self.items = [parse.span(parsed.sql, item) for item in parsed.items]
        self.options = parse.span(parsed.sql, parsed.options) if parsed.options else ""
        #: the dropped columns: the indexes that use them aren't created again.
        self.dropped: list[str] = []
        #: with ``change().using(...)``, the expression that copies the values: ``{column: sql}``.
        self.using: dict[str, str] = {}

    def create_sql(self, name: str) -> str:
        body = ",\n    ".join(self.items)
        options = f" {self.options}" if self.options else ""
        return f"CREATE TABLE {self.dialect.quote(name)} (\n    {body}\n){options}"

    @property
    def autoincrement(self) -> bool:
        return any(token.upper == "AUTOINCREMENT" for item in self.items for token in parse.tokenize(item))

    # -- columns and constraints -----------------------------------------------

    def _tokens(self, index: int) -> list[parse.Token]:
        return parse.tokenize(self.items[index])

    def _columns(self) -> Iterator[tuple[int, list[parse.Token]]]:
        for index in range(len(self.items)):
            tokens = self._tokens(index)
            if parse.is_column(tokens):
                yield index, tokens

    def _constraints(self) -> Iterator[tuple[int, list[parse.Token]]]:
        for index in range(len(self.items)):
            tokens = self._tokens(index)
            if not parse.is_column(tokens):
                yield index, tokens

    def _column(self, name: str) -> tuple[int, list[parse.Token]]:
        for index, tokens in self._columns():
            if parse.same_name(tokens[0].identifier, name):
                return index, tokens
        raise MigrationError(f"The column '{name}' doesn't exist in the table '{self.table}'.")

    def _remove_clause(self, index: int, keep: Callable[[parse.Clause], bool]) -> bool:
        """Drop from column ``index`` the clauses where ``keep`` is false; ``True`` if any were dropped."""
        text = self.items[index]
        _, kind, clauses = parse.split_column(parse.tokenize(text))
        kept = [clause for clause in clauses if keep(clause)]
        if len(kept) == len(clauses):
            return False
        head = parse.tokenize(text)[0]
        pieces = [head.text, *([parse.span(text, kind)] if kind else [])]
        pieces += [parse.span(text, clause.tokens) for clause in kept]
        self.items[index] = " ".join(pieces)
        return True

    # -- the changes ----------------------------------------------------------

    def add(self, operation: Operation) -> None:
        column = operation.column
        assert column is not None
        last = max((index for index, _ in self._columns()), default=-1)
        self.items.insert(last + 1, self.dialect.column_sql(column, foreign=False))
        if column.foreign_key is not None:
            self.items.append(self.dialect.foreign_sql(column.foreign_key))

    def change(self, operation: Operation) -> None:
        column = operation.column
        assert column is not None
        index, tokens = self._column(column.name)
        text = self.items[index]
        _, _, clauses = parse.split_column(tokens)
        kept = ["PRIMARY", "UNIQUE", "CHECK", "REFERENCES"]
        if column.auto_increment:
            kept.remove("PRIMARY")  # the new definition already has its primary key
        enum_check = self.dialect.enum_check_name(column)
        preserved = [
            parse.span(text, clause.tokens)
            for clause in clauses
            if clause.keyword in kept and not parse.same_name(clause.name, enum_check)
        ]
        if not column.auto_increment:
            # as on PostgreSQL: the column stays the primary key, but no longer auto-increments
            preserved = [re.sub(r"\s+AUTOINCREMENT\b", "", piece, flags=re.IGNORECASE) for piece in preserved]
        self.items[index] = " ".join([self.dialect.column_sql(column, foreign=False), *preserved])
        if column.using_expression is not None:
            self.using[column.name.lower()] = column.using_expression
        if column.auto_increment:  # a table primary key on this column is now a duplicate
            for position, constraint in self._constraints():
                if parse.table_constraint(constraint) == "PRIMARY" and parse.primary_columns(constraint) == [
                    column.name.lower()
                ]:
                    del self.items[position]
                    break

    def drop_column(self, operation: Operation) -> None:
        for name in operation.columns:
            index, _ = self._column(name)
            del self.items[index]
            self.items = [
                item
                for item in self.items
                if parse.is_column(tokens := parse.tokenize(item))
                or not parse.mentions(tokens[2:] if tokens[0].upper == "CONSTRAINT" else tokens, name)
            ]
            for position, _ in list(self._columns()):  # also the CHECKs of other columns that use it
                self._remove_clause(position, _check_without(name))
            self.dropped.append(name)

    def check(self, operation: Operation) -> None:
        self.items.append(self.dialect.check_sql(operation))

    def drop_check(self, operation: Operation) -> None:
        name = operation.name or ""
        for index, tokens in self._constraints():
            named = parse.same_name(parse.constraint_name(tokens), name)
            if named and parse.table_constraint(tokens) == "CHECK":
                del self.items[index]
                return
        for index, _ in self._columns():
            if self._remove_clause(
                index, lambda clause: not (clause.keyword == "CHECK" and parse.same_name(clause.name, name))
            ):
                return
        raise MigrationError(f"The CHECK constraint '{name}' doesn't exist in the table '{self.table}'.")

    def primary(self, operation: Operation) -> None:
        self.items.append(self.dialect.primary_sql(self.table, operation.columns, operation.name))

    def drop_primary(self, operation: Operation) -> None:
        for index, tokens in self._constraints():
            if parse.table_constraint(tokens) == "PRIMARY":
                del self.items[index]
                return
        for index, _ in self._columns():
            if self._remove_clause(index, lambda clause: clause.keyword != "PRIMARY"):
                return
        raise MigrationError(f"The table '{self.table}' has no primary key.")

    def foreign(self, operation: Operation) -> None:
        assert operation.foreign is not None
        self.items.append(self.dialect.foreign_sql(operation.foreign))

    def drop_foreign(self, operation: Operation) -> None:
        name, columns = operation.name, [c.lower() for c in operation.columns]
        for index, tokens in self._constraints():
            if parse.table_constraint(tokens) != "FOREIGN":
                continue
            by_columns = columns and parse.foreign_columns(tokens) == columns
            if by_columns or parse.same_name(parse.constraint_name(tokens), name or ""):
                del self.items[index]
                return
        for index, tokens in self._columns():
            on_column = columns == [str(tokens[0].identifier).lower()]

            def keep(clause: parse.Clause, on_column: bool = on_column) -> bool:
                if clause.keyword != "REFERENCES":
                    return True
                return not (on_column or parse.same_name(clause.name, name or ""))

            if self._remove_clause(index, keep):
                return
        raise MigrationError(f"The foreign key '{name}' doesn't exist in the table '{self.table}'.")


def _on_table(exc: IntegrityError, table: str) -> IntegrityError:
    """The error of the copy, on the real table instead of the temporary one.

    Whoever writes the migration has never seen ``__remige_tmp_<table>``; for a ``CHECK``
    SQLite doesn't even say the table. The copy writes only into the table being rebuilt
    (foreign keys are checked at the end), so it's that one: the same error as
    PostgreSQL, which changes the table without copying it.
    """
    return type(exc)(table, exc.columns, exc.constraint)


def _check_without(column: str) -> Callable[[parse.Clause], bool]:
    """For ``TableText._remove_clause``: keep the constraints, except the ``CHECK`` ones on ``column``."""
    return lambda clause: clause.keyword != "CHECK" or not parse.mentions(clause.tokens, column)
