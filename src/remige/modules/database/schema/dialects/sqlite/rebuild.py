"""Il :class:`TableRebuilder`: le modifiche che SQLite non sa fare con ``ALTER TABLE``.

Per cambiare una colonna, eliminarne una con indici o vincoli, aggiungere o togliere chiavi
primarie, chiavi esterne e vincoli ``CHECK``, SQLite non ha un comando: la tabella si
ricostruisce, come indica la documentazione di SQLite.

1. si salvano gli indici e i trigger della tabella, e il contatore di ``AUTOINCREMENT``;
2. si crea la tabella nuova con un nome provvisorio, partendo dal testo originale della
   ``CREATE TABLE`` (così vincoli ``CHECK``, collation e colonne calcolate restano);
3. si copiano i dati, si elimina la vecchia e si rinomina la nuova;
4. si ricreano indici e trigger, e si rimette il contatore.

Tutto avviene nella transazione della migrazione: se un passo fallisce, non resta nulla
a metà. Le chiavi esterne sono sospese durante la migrazione (vedi :mod:`.foreign_keys`).

:class:`TableText` è il testo della ``CREATE TABLE`` originale, diviso in colonne e vincoli
dal :mod:`.parser`: ogni modifica cambia solo il pezzo che la riguarda.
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
    """Ricostruisce le tabelle per conto della :class:`SQLiteDialect`."""

    def __init__(self, dialect: SQLiteDialect) -> None:
        self.dialect = dialect
        self.reader = dialect.reader
        self.execute = dialect.execute
        self.quote = dialect.quote

    def rebuild(self, table: str, operations: list[Operation]) -> None:
        """Ricrea la tabella con le modifiche, conservando dati, indici, trigger e vincoli."""
        found = self.dialect.table_sql(table)
        if found is None:
            raise MigrationError(f"La tabella '{table}' non esiste.")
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
                raise _on_table(exc, name) from exc.__cause__
        self.execute(f"DROP TABLE {self.quote(name)}")
        # con legacy_alter_table la rinomina non controlla viste e trigger che usano la tabella:
        # in questo momento la tabella "non esiste", e lo controllo fallirebbe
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
        """Il contatore di ``AUTOINCREMENT`` della tabella, o ``None``."""
        if not self.reader.fetch_value("SELECT count(*) FROM sqlite_master WHERE name = 'sqlite_sequence'"):
            return None
        return self.reader.fetch_value("SELECT seq FROM sqlite_sequence WHERE name = ?", (table,))

    def _stored_columns(self, table: str) -> dict[str, str]:
        """Le colonne con i dati (non calcolate): ``{nome minuscolo: nome}``."""
        rows = self.reader.fetch_all("SELECT name, hidden FROM pragma_table_xinfo(?)", (table,))
        return {row["name"].lower(): row["name"] for row in rows if row["hidden"] not in (2, 3)}


class TableText:
    """La ``CREATE TABLE`` in ricostruzione: colonne e vincoli come testo, modificati uno alla volta."""

    def __init__(self, dialect: SQLiteDialect, table: str, parsed: parse.TableSql) -> None:
        self.dialect = dialect
        self.table = table
        self.items = [parse.span(parsed.sql, item) for item in parsed.items]
        self.options = parse.span(parsed.sql, parsed.options) if parsed.options else ""
        #: colonne eliminate: gli indici che le usano non si ricreano.
        self.dropped: list[str] = []
        #: con ``change().using(...)``, l'espressione che copia i valori: ``{colonna: sql}``.
        self.using: dict[str, str] = {}

    def create_sql(self, name: str) -> str:
        body = ",\n    ".join(self.items)
        options = f" {self.options}" if self.options else ""
        return f"CREATE TABLE {self.dialect.quote(name)} (\n    {body}\n){options}"

    @property
    def autoincrement(self) -> bool:
        return any(token.upper == "AUTOINCREMENT" for item in self.items for token in parse.tokenize(item))

    # -- per colonne e vincoli ------------------------------------------------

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
        raise MigrationError(f"La colonna '{name}' non esiste nella tabella '{self.table}'.")

    def _remove_clause(self, index: int, keep: Callable[[parse.Clause], bool]) -> bool:
        """Toglie dalla colonna ``index`` i vincoli per cui ``keep`` è falso; ``True`` se ne ha tolti."""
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

    # -- le modifiche ---------------------------------------------------------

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
            kept.remove("PRIMARY")  # la nuova definizione ha già la sua chiave primaria
        enum_check = self.dialect.enum_check_name(column)
        preserved = [
            parse.span(text, clause.tokens)
            for clause in clauses
            if clause.keyword in kept and not parse.same_name(clause.name, enum_check)
        ]
        if not column.auto_increment:
            # come su PostgreSQL: la colonna resta chiave primaria, ma non si incrementa più da sola
            preserved = [re.sub(r"\s+AUTOINCREMENT\b", "", piece, flags=re.IGNORECASE) for piece in preserved]
        self.items[index] = " ".join([self.dialect.column_sql(column, foreign=False), *preserved])
        if column.using_expression is not None:
            self.using[column.name.lower()] = column.using_expression
        if column.auto_increment:  # una chiave primaria di tabella su questa colonna ora è doppia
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
            for position, _ in list(self._columns()):  # anche i CHECK di altre colonne che la usano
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
        raise MigrationError(f"Il vincolo CHECK '{name}' non esiste nella tabella '{self.table}'.")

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
        raise MigrationError(f"La tabella '{self.table}' non ha una chiave primaria.")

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
        raise MigrationError(f"La chiave esterna '{name}' non esiste nella tabella '{self.table}'.")


def _on_table(exc: IntegrityError, table: str) -> IntegrityError:
    """L'errore della copia, sulla tabella vera invece di quella provvisoria.

    Chi scrive la migrazione non ha mai visto ``__remige_tmp_<tabella>``; per un ``CHECK``
    SQLite non dice nemmeno la tabella. La copia scrive solo nella tabella in ricostruzione
    (le chiavi esterne si controllano alla fine), quindi è lei: lo stesso errore di
    PostgreSQL, che modifica la tabella senza copiarla.
    """
    return type(exc)(table, exc.columns, exc.constraint)


def _check_without(column: str) -> Callable[[parse.Clause], bool]:
    """Per ``TableText._remove_clause``: tiene i vincoli, tranne i ``CHECK`` su ``column``."""
    return lambda clause: clause.keyword != "CHECK" or not parse.mentions(clause.tokens, column)
