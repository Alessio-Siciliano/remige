"""Il :class:`SQLiteDialect`: lo schema builder su SQLite (3.35 o successivo).

SQLite sa aggiungere, rinominare ed eliminare colonne, e creare ed eliminare indici: per
queste modifiche il dialetto scrive ``ALTER TABLE``/``CREATE INDEX``. Le altre le affida al
:class:`TableRebuilder` (``rebuild.py``), che ricostruisce la tabella.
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

#: le modifiche che richiedono di ricostruire la tabella.
_REBUILD = {"change", "primary", "drop_primary", "foreign", "drop_foreign", "check", "drop_check"}

#: la versione minima di SQLite: ``DROP COLUMN`` nativo e ``RETURNING`` arrivano con la 3.35.
MINIMUM_VERSION = (3, 35)


class SQLiteDialect(Dialect):
    """Lo schema builder su SQLite."""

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
                f"Lo schema builder vuole SQLite {'.'.join(map(str, MINIMUM_VERSION))} o successivo "
                f"(questo Python ha la {sqlite3.sqlite_version})."
            )
        super().__init__(db, reader)
        #: ``True`` mentre si lavora su una tabella ``STRICT``: i tipi diventano quelli ammessi lì.
        self.strict = False

    # -- lettura -------------------------------------------------------------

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

    # -- schema:dump: si legge da sqlite_master, senza programmi esterni -----

    def dump_schema(self, url: str) -> str:
        """Le ``CREATE`` di tabelle, indici, viste e trigger, nell'ordine in cui sono stati creati."""
        rows = self.db.fetch_all(
            "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' ORDER BY rowid"
        )
        return "".join(f"{row['sql']};\n\n" for row in rows)

    def load_schema(self, url: str, sql: str, file: str) -> None:
        raw: Any = self.db.raw
        try:
            raw.executescript(sql)  # con autocommit=False tutto resta nella transazione aperta
            self.db.commit()
        except Exception as exc:
            self.db.rollback()
            raise MigrationError(f"Impossibile caricare lo schema '{file}': {exc}") from exc

    # -- SQL -----------------------------------------------------------------

    def type_sql(self, column: Column) -> str:
        sql = super().type_sql(column)
        if not self.strict or column.type == "custom":
            return sql
        # le tabelle STRICT accettano solo INT, INTEGER, REAL, TEXT, BLOB e ANY: il tipo
        # equivalente secondo le regole di affinità di SQLite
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
        """Con ``starting_value(n)``: il contatore di ``AUTOINCREMENT`` riparte da ``n``."""
        if column.start is None:
            return
        self.execute("DELETE FROM sqlite_sequence WHERE name = ?", (table,))
        self.execute("INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)", (table, int(column.start) - 1))

    def inspect(self, table: str) -> TableInfo:
        return inspection.inspect_table(self.reader, table)

    def abstract_type(self, column: ColumnInfo) -> tuple[str, dict[str, Any]]:
        return inspection.abstract_type(column)

    def drop_all_tables(self) -> list[str]:
        """Elimina tutte le tabelle, prima le viste (che altrimenti resterebbero rotte)."""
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
            # SQLite non aggiunge vincoli di tabella, ma una colonna nuova può portare il suo REFERENCES
            key = column.foreign_key
            sql += f" CONSTRAINT {self.quote(self.foreign_name(key))} {self.references_sql(key)}"
        return sql

    def boolean(self, value: bool) -> str:
        return "1" if value else "0"

    def expression(self, sql: str) -> str:
        return f"({sql})"  # SQLite vuole le espressioni dei default tra parentesi

    # -- modifiche -----------------------------------------------------------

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
            # dopo una ricostruzione in attesa la tabella letta ora non è quella finale: si accoda
            if (batch and operation.kind == "drop_column") or self._needs_rebuild(table, operation):
                batch.append(operation)  # le ricostruzioni consecutive diventano una sola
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
        """``True`` se ``ALTER TABLE ... ADD COLUMN`` basta (altrimenti si ricostruisce la tabella)."""
        assert column is not None
        if column.auto_increment or (column.generated is not None and column.generated[1]):
            return False
        if isinstance(column.default_value, Expression):
            return False  # SQLite non accetta default calcolati in ADD COLUMN
        return column.is_nullable or (column.has_default and column.default_value is not None)

    def _can_drop(self, table: str, name: str) -> bool:
        """``True`` se ``ALTER TABLE ... DROP COLUMN`` basta: la colonna non ha chiavi né indici,
        e nessun vincolo, colonna calcolata o indice di altre colonne la usa."""
        found = self.table_sql(table)
        if found is None:
            return False  # la ricostruzione dà l'errore
        items = parse.parse_table(found[1]).items
        columns = [item for item in items if parse.is_column(item)]
        if len(columns) < 2 or not any(parse.same_name(item[0].identifier, name) for item in columns):
            return False  # SQLite non elimina l'ultima colonna; una colonna che non c'è: errore chiaro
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
            f"SQLite non ha indici full-text ('{operation.name}'): la ricerca testuale è una tabella "
            'virtuale FTS5, da creare con db.execute("CREATE VIRTUAL TABLE ... USING fts5(...)").'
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
        """SQLite non rinomina gli indici: si elimina e si ricrea con lo stesso SQL e il nome nuovo."""
        assert operation.name is not None and operation.to is not None
        row = self.reader.fetch_one(
            "SELECT sql FROM sqlite_master WHERE type = 'index' AND lower(name) = lower(?)", (operation.name,)
        )
        if row is None:
            raise MigrationError(f"L'indice '{operation.name}' non esiste.")
        if row["sql"] is None:
            raise MigrationError(
                f"L'indice '{operation.name}' nasce da un vincolo della tabella: non si può rinominare."
            )
        self.drop_index(operation.name)
        self.execute(parse.rename_index(row["sql"], operation.to))

    # -- ricostruzione -------------------------------------------------------

    # -- lettura del catalogo -------------------------------------------------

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


# -- le chiavi esterne durante una migrazione: sospese, poi controllate prima del commit --


@contextmanager
def foreign_keys_suspended(db: Connection) -> Iterator[Callable[[], None]]:
    """Su SQLite, sospende il controllo delle chiavi esterne durante una migrazione.

    Ricostruire una tabella significa eliminarla: con le chiavi esterne attive, SQLite
    applicherebbe gli ``ON DELETE CASCADE`` delle tabelle che la riferiscono, cancellandone
    le righe. Come chiede la documentazione di SQLite, il controllo si sospende prima della
    transazione e si ripristina dopo; la funzione restituita va chiamata prima del commit
    e fa fallire la migrazione se ha lasciato riferimenti rotti.

    Con le chiavi esterne disattivate sulla connessione (Remige le attiva) non cambia nulla.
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
    # il PRAGMA non ha effetto dentro una transazione: si esce un attimo dalla modalità
    # transazionale (con autocommit=False ce n'è sempre una aperta), senza modifiche in sospeso
    raw.autocommit = True
    raw.execute(f"PRAGMA foreign_keys = {'ON' if on else 'OFF'}")
    raw.autocommit = False


def _check_foreign_keys(db: Connection) -> None:
    broken = db.fetch_all("PRAGMA foreign_key_check")
    if broken:
        first = broken[0]
        count = "1 riferimento rotto" if len(broken) == 1 else f"{len(broken)} riferimenti rotti"
        raise MigrationError(
            f"{count} dopo le modifiche: es. la riga {first['rowid']} di "
            f"'{first['table']}' riferisce '{first['parent']}', che non ha la riga corrispondente."
        )
