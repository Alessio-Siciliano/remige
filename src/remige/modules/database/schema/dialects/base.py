"""Il :class:`Dialect`: la classe base dei dialetti, con la parte comune a tutti i database.

Traduce una :class:`Table` in SQL e lo esegue: i nomi tra virgolette, i valori di default, la
``CREATE TABLE``, l'ordine delle modifiche. Ogni database ha la sua sottoclasse
(:class:`PostgresDialect`, :class:`SQLiteDialect`) per quello che cambia: i tipi, la
definizione di una colonna, come si esegue ogni modifica.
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
    """L'SQL di un database per lo schema builder.

    Args:
        db: la connessione su cui eseguire le modifiche.
        reader: la connessione da cui leggere la struttura attuale (tabelle, colonne). È
            ``db`` stessa, tranne in ``--pretend``, dove le modifiche sono solo registrate.
    """

    #: il tipo SQL di ogni tipo astratto; ``{length}``, ``{precision}``, ``{scale}`` dai parametri.
    types: ClassVar[dict[str, str]] = {}
    #: con ``True`` una colonna aggiunta porta con sé la sua chiave esterna (SQLite).
    add_includes_foreign: ClassVar[bool] = False
    #: il nome del database nei file SQL (``-- remige: dialect=sqlite``, ``sqlite-schema.sql``).
    name: ClassVar[str] = ""

    def __init__(self, db: Connection, reader: Connection) -> None:
        self.db = db
        self.reader = reader

    # -- schema:dump ----------------------------------------------------------

    def dump_schema(self, url: str) -> str:
        """Le ``CREATE`` di tutto lo schema, per ``schema:dump`` (``url`` per i programmi esterni)."""
        raise MigrationError(f"schema:dump non è supportato per il database '{self.name}'.")

    def load_schema(self, url: str, sql: str, file: str) -> None:
        """Esegue il file dello schema in un'unica transazione (``migrate`` su un database vuoto)."""
        raise MigrationError(f"Il caricamento dello schema non è supportato per il database '{self.name}'.")

    def schema_table(self, table: str) -> str:
        """Il nome della tabella delle migrazioni negli ``INSERT`` del file dello schema."""
        return table

    # -- tabelle -------------------------------------------------------------

    def create(self, definition: Table) -> None:
        """``CREATE TABLE`` con colonne, chiave primaria e chiavi esterne; poi gli indici."""
        table = definition.name
        columns = definition.columns
        if not columns:
            raise MigrationError(f"create('{table}'): la tabella non ha colonne.")
        changed = [c.name for c in columns if c.is_change]
        if changed:
            raise MigrationError(
                f"create('{table}'): change() si usa solo in schema.table(...) (colonna '{changed[0]}')."
            )
        if "if_not_exists" in definition.options and self.has_table(table):
            return  # niente da fare, nemmeno indici e commenti: la tabella c'è già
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
        """Le parole tra ``CREATE`` e ``TABLE`` per le opzioni della tabella (es. ``TEMPORARY``)."""
        return ["TEMPORARY"] if "temporary" in options else []

    def table_suffix(self, options: set[str]) -> list[str]:
        """Le opzioni dopo la parentesi della ``CREATE TABLE`` (es. SQLite ``STRICT``)."""
        return []

    def created(self, definition: Table, table: str) -> None:
        """Dopo la ``CREATE TABLE``, prima degli indici: per i passi propri di un database."""

    def alter(self, definition: Table) -> None:
        """Le modifiche a una tabella esistente, nell'ordine in cui sono scritte.

        ``rename()`` e ``drop()`` della tabella chiudono le modifiche scritte prima; dopo
        ``rename()`` le altre valgono per il nuovo nome, dopo ``drop()`` non ce ne possono essere.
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
                raise MigrationError(
                    f"table('{definition.name}'): dopo drop() non si può modificare la tabella."
                )
            self.drop(table, if_exists=operation.name == "if_exists")
            return
        self.run_operations(table, pending)
        self.comments(definition, table)

    def drop(self, table: str, if_exists: bool = False) -> None:
        self.execute(f"DROP TABLE {'IF EXISTS ' if if_exists else ''}{self.quote(table)}")

    def rename(self, old: str, new: str) -> None:
        self.execute(f"ALTER TABLE {self.quote(old)} RENAME TO {self.quote(new)}")

    # -- lettura -------------------------------------------------------------

    def has_table(self, table: str) -> bool:
        raise NotImplementedError

    def columns(self, table: str) -> list[str]:
        """I nomi delle colonne della tabella, in ordine (vuota se la tabella non esiste)."""
        raise NotImplementedError

    def has_column(self, table: str, column: str) -> bool:
        return column.lower() in {name.lower() for name in self.columns(table)}

    def tables(self) -> list[str]:
        """I nomi delle tabelle del database (dello schema corrente), in ordine alfabetico."""
        raise NotImplementedError

    def inspect(self, table: str) -> TableInfo:
        """La struttura della tabella com'è nel database (per ``schema:import`` e ``db:export``)."""
        raise NotImplementedError

    def abstract_type(self, column: ColumnInfo) -> tuple[str, dict[str, Any]]:
        """Il tipo della :class:`Table` per una colonna letta dal database: ``("string", {"length": 80})``.

        Quello che non si riconosce diventa ``("custom", {"sql_type": ...})``.
        """
        return "custom", {"sql_type": column.sql_type}

    def portable_expression(self, sql: str) -> str:
        """Un'espressione letta da questo database (``CHECK``, colonne calcolate, indici), da
        scrivere per un altro: toglie quello che esiste solo qui. Di default è uguale."""
        return sql

    def after_data_sql(self, info: TableInfo) -> list[str]:
        """L'SQL da eseguire dopo aver inserito righe con il loro id: riallinea i contatori."""
        return [
            statement
            for column in info.columns
            if column.auto_increment
            for statement in self.sync_auto_increment_sql(info.name, column.name)
        ]

    def sync_auto_increment_sql(self, table: str, column: str) -> list[str]:
        """L'SQL che fa ripartire il contatore di ``column`` dopo il valore più alto.

        Di default nessuno: su SQLite il contatore guarda da solo il valore più alto.
        """
        return []

    def drop_all_tables(self) -> list[str]:
        """Elimina tutte le tabelle; restituisce i nomi di quelle eliminate."""
        tables = self.tables()
        for table in tables:
            self.drop(table, if_exists=True)
        return tables

    # -- modifiche: da sottoclassare -----------------------------------------

    def run_operations(self, table: str, operations: list[Operation]) -> None:
        """Esegue le modifiche, in ordine (``add``, ``change``, ``drop_column``, ...)."""
        raise NotImplementedError

    def column_sql(self, column: Column, creating: bool = False) -> str:
        """La definizione di una colonna, es. ``"email" VARCHAR(255) NOT NULL``."""
        raise NotImplementedError

    def comments(self, definition: Table, table: str) -> None:
        """I commenti su tabella e colonne, dove il database li supporta (``table``: il nome finale)."""

    # -- parti comuni --------------------------------------------------------

    def expand(self, operations: list[Operation]) -> Iterator[Operation]:
        """Trasforma le colonne in ``add``/``change``, seguite dagli indici e dalle chiavi che chiedono."""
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
        """Gli indici chiesti da ``unique()``/``index()`` su una colonna."""
        for flag, kind in ((column.unique_index, "unique"), (column.plain_index, "index")):
            if flag:
                yield Operation(kind, [column.name], flag if isinstance(flag, str) else None)

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        self.db.execute(sql, params)

    def quote(self, name: str) -> str:
        """Un nome tra virgolette doppie, valido in SQLite e PostgreSQL: ``"users"``."""
        return '"' + name.replace('"', '""') + '"'

    def quote_list(self, names: list[str]) -> str:
        return ", ".join(self.quote(name) for name in names)

    def type_sql(self, column: Column) -> str:
        """Il tipo SQL della colonna; ``{fsp}`` nei modelli è la precisione dei secondi, es. ``(3)``."""
        if column.type == "custom":
            return str(column.params["sql_type"])
        try:
            template = self.types[column.type]
        except KeyError:
            raise MigrationError(
                f"Tipo '{column.type}' non disponibile per {type(self).__name__} (colonna '{column.name}')."
            ) from None
        precision = column.params.get("precision")
        fsp = f"({precision})" if precision is not None else ""
        return template.format(**{**column.params, "fsp": fsp})

    def enum_check_name(self, column: Column) -> str:
        """Il nome del vincolo ``CHECK`` di una colonna ``enum``: ``<tabella>_<colonna>_check``."""
        return f"{column.table}_{column.name}_check"

    def enum_check_sql(self, column: Column) -> str:
        """`` CONSTRAINT ... CHECK ("c" IN (...))`` per una colonna ``enum``, altrimenti vuota."""
        if column.type != "enum":
            return ""
        values = ", ".join(self.literal(value) for value in column.params["values"])
        return (
            f" CONSTRAINT {self.quote(self.enum_check_name(column))} "
            f"CHECK ({self.quote(column.name)} IN ({values}))"
        )

    def check_sql(self, operation: Operation) -> str:
        """``CONSTRAINT nome CHECK (espressione)``, come vincolo di tabella."""
        assert operation.name is not None
        return f"CONSTRAINT {self.quote(operation.name)} CHECK ({operation.expression})"

    def primary_sql(self, table: str, columns: list[str], name: str | None) -> str:
        name = name or f"{table}_pkey"
        return f"CONSTRAINT {self.quote(name)} PRIMARY KEY ({self.quote_list(columns)})"

    def foreign_sql(self, key: ForeignKey) -> str:
        """``CONSTRAINT nome FOREIGN KEY (colonne) REFERENCES ...``, come vincolo di tabella."""
        return (
            f"CONSTRAINT {self.quote(self.foreign_name(key))} "
            f"FOREIGN KEY ({self.quote_list(key.columns)}) {self.references_sql(key)}"
        )

    def foreign_name(self, key: ForeignKey) -> str:
        return key.name or index_name(key.table, key.columns, "foreign")

    def references_sql(self, key: ForeignKey) -> str:
        """``REFERENCES tabella (colonne)`` con le azioni ``ON DELETE``/``ON UPDATE``."""
        if not key.on_table:
            raise MigrationError(
                f"La chiave esterna su {key.columns} di '{key.table}' non dice quale tabella riferisce: "
                "aggiungi .references('tabella')."
            )
        sql = f"REFERENCES {self.quote(key.on_table)} ({self.quote_list(key.on_columns)})"
        if key.delete_action:
            sql += f" ON DELETE {key.delete_action.upper()}"
        if key.update_action:
            sql += f" ON UPDATE {key.update_action.upper()}"
        return sql

    def create_index(self, table: str, operation: Operation, columns: str | None = None) -> None:
        """``CREATE [UNIQUE] INDEX``, con metodo (``USING``), espressioni e condizione (``WHERE``).

        ``columns``: l'SQL fra le parentesi, se non sono le colonne del comando (es. full-text).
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
        """Una colonna dell'indice tra virgolette, o un'espressione così com'è."""
        return column.sql if isinstance(column, Expression) else self.quote(column)

    def index_algorithm(self, algorithm: str) -> str:
        """Il metodo dell'indice (``USING ...``), se il database ne ha più di uno."""
        raise MigrationError(
            f"{type(self).__name__} non ha metodi per gli indici (algorithm='{algorithm}', "
            "spatial_index()): usa un indice normale."
        )

    def drop_index(self, name: str) -> None:
        self.execute(f"DROP INDEX {self.quote(name)}")

    def default_sql(self, column: Column) -> str:
        """`` DEFAULT ...`` della colonna, o una stringa vuota se non ha default."""
        if not column.has_default:
            return ""
        return f" DEFAULT {self.literal(column.default_value)}"

    def literal(self, value: Any) -> str:
        """Un valore Python come letterale SQL (stringhe tra apici, con gli apici raddoppiati).

        Lo usano i default delle colonne, ``db:export`` e i file di ``migrate --pretend --output``.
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
                raise MigrationError(f"Valore non valido in SQL: {value!r}.")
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
        raise MigrationError(f"Non so scrivere {value!r} in SQL: usa Expression(...).")

    def string(self, value: str) -> str:
        return "'" + value.replace("'", "''") + "'"

    def boolean(self, value: bool) -> str:
        return "TRUE" if value else "FALSE"

    def binary(self, value: bytes) -> str:
        return f"X'{value.hex()}'"

    def expression(self, sql: str) -> str:
        return sql
