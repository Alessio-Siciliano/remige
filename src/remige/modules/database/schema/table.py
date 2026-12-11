"""La :class:`Table`: la descrizione di una tabella, uguale per ogni database.

È quello che ricevi nel blocco ``with``::

    with self.schema.create("users") as table:     # table è una Table
        table.id()
        table.string("email").unique()

Ogni metodo aggiunge un':class:`Operation` alla lista ``table.operations``, nell'ordine in cui
lo scrivi: una colonna, un indice, una modifica. La :class:`Table` non contiene SQL e non tocca
il database: alla chiusura del blocco il dialetto del database (:mod:`.dialects`) la traduce
in SQL e la esegue.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from ....exceptions import MigrationError
from .column import Column, Expression, ForeignKey, as_list, positive


@dataclass
class Operation:
    """Una modifica alla tabella, nell'ordine in cui è scritta nel blocco."""

    kind: str
    #: le colonne; negli indici anche espressioni (``Expression("lower(email)")``).
    columns: list[Any] = field(default_factory=list)
    name: str | None = None
    column: Column | None = None
    foreign: ForeignKey | None = None
    to: str | None = None
    #: per gli indici: la condizione di un indice parziale (``WHERE``).
    where: str | None = None
    #: per gli indici: il metodo (PostgreSQL ``USING gin``, ``gist``, ``brin``, ``hash``).
    algorithm: str | None = None
    #: per i vincoli ``CHECK``: l'espressione; per ``fulltext``: la lingua.
    expression: str | None = None


class Table:
    """La definizione di una tabella, raccolta nel blocco ``with`` di ``schema.create``/``schema.table``.

    Ogni metodo dei tipi (``string``, ``integer``, ...) aggiunge una colonna e la restituisce,
    per impostarne le opzioni a catena; gli altri metodi aggiungono indici e modifiche.
    """

    def __init__(self, name: str, creating: bool) -> None:
        #: il nome della tabella.
        self.name = name
        self.creating = creating
        self.operations: list[Operation] = []
        self.table_comment: str | None = None
        #: opzioni della tabella (``temporary``, ``if_not_exists``, ``strict``, ...): vedi sotto.
        self.options: set[str] = set()

    @property
    def columns(self) -> list[Column]:
        """Le colonne aggiunte o modificate, in ordine."""
        return [c.column for c in self.operations if c.column is not None]

    # -- tipi di colonna -----------------------------------------------------

    def column(self, name: str, type: str, **params: Any) -> Column:
        """Una colonna di un tipo qualsiasi del dialetto (i metodi qui sotto la usano)."""
        definition = Column(self.name, name, type, **params)
        self.operations.append(Operation("column", column=definition))
        return definition

    def id(self, name: str = "id") -> Column:
        """Chiave primaria intera che si incrementa da sola (``BIGINT`` dove esiste)."""
        return self.big_increments(name)

    def increments(self, name: str) -> Column:
        """Chiave primaria ``INTEGER`` che si incrementa da sola."""
        column = self.column(name, "increments")
        column.auto_increment = True
        return column

    def big_increments(self, name: str) -> Column:
        """Chiave primaria ``BIGINT`` che si incrementa da sola."""
        column = self.column(name, "big_increments")
        column.auto_increment = True
        return column

    def integer(self, name: str) -> Column:
        return self.column(name, "integer")

    def big_integer(self, name: str) -> Column:
        return self.column(name, "big_integer")

    def small_integer(self, name: str) -> Column:
        return self.column(name, "small_integer")

    def foreign_id(self, name: str) -> Column:
        """Una colonna per una chiave esterna verso un ``id``: aggiungi ``.references("tabella")``."""
        return self.column(name, "big_integer")

    def boolean(self, name: str) -> Column:
        return self.column(name, "boolean")

    def string(self, name: str, length: int = 255) -> Column:
        """Testo di lunghezza massima ``length`` (``VARCHAR``)."""
        return self.column(name, "string", length=positive(length, "length"))

    def char(self, name: str, length: int = 255) -> Column:
        """Testo di lunghezza fissa ``length`` (``CHAR``)."""
        return self.column(name, "char", length=positive(length, "length"))

    def text(self, name: str) -> Column:
        """Testo di qualsiasi lunghezza."""
        return self.column(name, "text")

    def decimal(self, name: str, precision: int = 8, scale: int = 2) -> Column:
        """Numero decimale esatto: ``precision`` cifre in tutto, ``scale`` dopo la virgola."""
        if not 0 <= scale <= precision:
            raise MigrationError(f"decimal('{name}'): scale deve essere tra 0 e precision ({precision}).")
        return self.column(name, "decimal", precision=positive(precision, "precision"), scale=scale)

    def float(self, name: str) -> Column:
        """Numero in virgola mobile a doppia precisione."""
        return self.column(name, "float")

    def date(self, name: str) -> Column:
        return self.column(name, "date")

    def time(self, name: str, precision: int | None = None) -> Column:
        return self.column(name, "time", precision=_fraction(name, precision))

    def datetime(self, name: str, precision: int | None = None) -> Column:
        """Data e ora, senza fuso orario."""
        return self.column(name, "datetime", precision=_fraction(name, precision))

    def datetime_tz(self, name: str, precision: int | None = None) -> Column:
        """Data e ora con il fuso orario (PostgreSQL ``TIMESTAMPTZ``)."""
        return self.column(name, "datetime_tz", precision=_fraction(name, precision))

    def json(self, name: str) -> Column:
        """Un documento JSON (PostgreSQL ``JSONB``, SQLite ``TEXT``)."""
        return self.column(name, "json")

    def uuid(self, name: str) -> Column:
        """Un UUID (PostgreSQL ``UUID``, SQLite ``CHAR(36)``)."""
        return self.column(name, "uuid")

    def binary(self, name: str) -> Column:
        """Dati binari (PostgreSQL ``BYTEA``, SQLite ``BLOB``)."""
        return self.column(name, "binary")

    def tiny_integer(self, name: str) -> Column:
        """Intero piccolo (PostgreSQL ``SMALLINT``, che non ha un tipo più piccolo)."""
        return self.column(name, "tiny_integer")

    def medium_text(self, name: str) -> Column:
        return self.column(name, "medium_text")

    def long_text(self, name: str) -> Column:
        return self.column(name, "long_text")

    def enum(self, name: str, values: Sequence[str]) -> Column:
        """Uno tra i valori ammessi: ``table.enum("stato", ["bozza", "pubblicato"])``.

        Diventa una stringa con un vincolo ``CHECK`` (di nome ``<tabella>_<colonna>_check``).
        """
        if not values:
            raise MigrationError(f"enum('{name}'): serve almeno un valore.")
        return self.column(name, "enum", values=list(values))

    def ip_address(self, name: str) -> Column:
        """Un indirizzo IPv4 o IPv6 (PostgreSQL ``INET``)."""
        return self.column(name, "ip_address")

    def mac_address(self, name: str) -> Column:
        """Un indirizzo MAC (PostgreSQL ``MACADDR``)."""
        return self.column(name, "mac_address")

    def year(self, name: str) -> Column:
        return self.column(name, "year")

    def custom(self, name: str, sql_type: str) -> Column:
        """Una colonna di un tipo qualsiasi del database, scritto così com'è.

        Per i tipi che il builder non conosce: ``table.custom("ricerca", "TSVECTOR")``,
        ``table.custom("tag", "TEXT[]")``, ``table.custom("posizione", "GEOGRAPHY(POINT, 4326)")``.
        """
        return self.column(name, "custom", sql_type=sql_type)

    def soft_deletes(self, name: str = "deleted_at") -> Column:
        """La data di eliminazione "logica" (``nullable``): la riga resta, con la data."""
        return self.datetime(name).nullable()

    def timestamps(self) -> None:
        """Le colonne ``created_at`` e ``updated_at``, data e ora, ``nullable``."""
        self.datetime("created_at").nullable()
        self.datetime("updated_at").nullable()

    def timestamps_tz(self) -> None:
        """Come :meth:`timestamps`, con il fuso orario."""
        self.datetime_tz("created_at").nullable()
        self.datetime_tz("updated_at").nullable()

    # -- indici e chiavi -----------------------------------------------------

    def primary(self, columns: str | Sequence[str], name: str | None = None) -> None:
        """La chiave primaria, anche su più colonne: ``table.primary(["ordine_id", "riga"])``."""
        self.operations.append(Operation("primary", as_list(columns), name))

    def unique(
        self,
        columns: str | Expression | Sequence[str | Expression],
        name: str | None = None,
        where: str | None = None,
        algorithm: str | None = None,
    ) -> None:
        """Un indice ``UNIQUE``, anche su più colonne o espressioni, anche parziale (``where``)."""
        columns, name = self._index_parts(columns, name, "unique")
        self.operations.append(Operation("unique", columns, name, where=where, algorithm=algorithm))

    def index(
        self,
        columns: str | Expression | Sequence[str | Expression],
        name: str | None = None,
        where: str | None = None,
        algorithm: str | None = None,
    ) -> None:
        """Un indice su colonne o espressioni.

        Args:
            columns: ``"email"``, ``["a", "b"]``, o espressioni: ``Expression("lower(email)")``,
                ``Expression("creato DESC")``.
            name: il nome; obbligatorio con le espressioni.
            where: per un indice parziale, es. ``"deleted_at IS NULL"``.
            algorithm: il metodo dell'indice su PostgreSQL: ``"gin"``, ``"gist"``, ``"brin"``, ``"hash"``.
        """
        columns, name = self._index_parts(columns, name, "index")
        self.operations.append(Operation("index", columns, name, where=where, algorithm=algorithm))

    def fulltext(
        self, columns: str | Sequence[str], name: str | None = None, language: str = "simple"
    ) -> None:
        """Un indice di ricerca testuale (PostgreSQL: ``to_tsvector`` con indice GIN).

        SQLite non ha indici full-text: lì la ricerca testuale è una tabella virtuale FTS5,
        da creare con ``db.execute(...)``.
        """
        items, name = self._index_parts(columns, name, "fulltext")
        self.operations.append(Operation("fulltext", items, name, expression=language))

    def spatial_index(self, columns: str | Sequence[str], name: str | None = None) -> None:
        """Un indice spaziale (PostgreSQL ``USING gist``, per i tipi geometrici e PostGIS)."""
        items, name = self._index_parts(columns, name, "spatial")
        self.operations.append(Operation("index", items, name, algorithm="gist"))

    def check(self, expression: str, name: str | None = None) -> None:
        """Un vincolo ``CHECK`` sulla tabella: ``table.check("prezzo >= 0", "prezzo_positivo")``.

        Senza nome: ``<tabella>_check_<n>``, con ``n`` il numero del vincolo nel blocco.
        """
        count = sum(operation.kind == "check" for operation in self.operations) + 1
        self.operations.append(
            Operation("check", name=name or f"{self.name}_check_{count}", expression=expression)
        )

    def drop_check(self, name: str) -> None:
        """Elimina un vincolo ``CHECK`` per nome."""
        self.operations.append(Operation("drop_check", name=name))

    def _index_parts(
        self, columns: str | Expression | Sequence[str | Expression], name: str | None, suffix: str
    ) -> tuple[list[Any], str]:
        items: list[Any] = [columns] if isinstance(columns, str | Expression) else list(columns)
        if not items:
            raise MigrationError("Serve almeno una colonna.")
        if name is None:
            if any(isinstance(item, Expression) for item in items):
                raise MigrationError("Un indice su espressioni vuole un nome: index(..., name='...').")
            name = index_name(self.name, items, suffix)
        return items, name

    def foreign(self, columns: str | Sequence[str], name: str | None = None) -> ForeignKey:
        """Una chiave esterna: ``table.foreign("team_id").references("teams")``."""
        key = ForeignKey(self.name, as_list(columns), name)
        self.operations.append(Operation("foreign", key.columns, name, foreign=key))
        return key

    def comment(self, text: str) -> None:
        """Un commento sulla tabella (PostgreSQL; SQLite non ha commenti e lo ignora)."""
        self.table_comment = text

    # -- opzioni della tabella (schema.create) --------------------------------

    def temporary(self) -> None:
        """Una tabella temporanea: sparisce alla chiusura della connessione."""
        self._option("temporary")

    def if_not_exists(self) -> None:
        """Crea la tabella solo se non esiste già."""
        self._option("if_not_exists")

    def strict(self) -> None:
        """SQLite: tabella ``STRICT``, che rifiuta i valori del tipo sbagliato (altrove ignorato)."""
        self._option("strict")

    def without_rowid(self) -> None:
        """SQLite: tabella ``WITHOUT ROWID``, serve una chiave primaria (altrove ignorato)."""
        self._option("without_rowid")

    def unlogged(self) -> None:
        """PostgreSQL: tabella ``UNLOGGED``, più veloce ma persa in un crash (altrove ignorato)."""
        self._option("unlogged")

    def _option(self, option: str) -> None:
        if not self.creating:
            raise MigrationError(f"{option}() si usa in schema.create(...).")
        self.options.add(option)

    # -- modifiche (schema.table) -------------------------------------------

    def rename(self, new: str) -> None:
        """Rinomina la tabella. Le modifiche scritte dopo valgono per il nuovo nome."""
        self._table_operation(Operation("rename_table", to=new))

    def drop(self) -> None:
        """Elimina la tabella. Dev'essere l'ultima cosa nel blocco."""
        self._table_operation(Operation("drop_table"))

    def drop_if_exists(self) -> None:
        """Elimina la tabella, se esiste. Dev'essere l'ultima cosa nel blocco."""
        self._table_operation(Operation("drop_table", name="if_exists"))

    def _table_operation(self, operation: Operation) -> None:
        if self.creating:
            raise MigrationError(f"create('{self.name}'): rename() e drop() si usano in schema.table(...).")
        self.operations.append(operation)

    def drop_column(self, *names: str) -> None:
        """Elimina colonne, con gli indici e i vincoli che le usano."""
        if not names:
            raise MigrationError("drop_column() vuole almeno una colonna.")
        self.operations.append(Operation("drop_column", list(names)))

    def drop_timestamps(self) -> None:
        """Elimina ``created_at`` e ``updated_at``."""
        self.drop_column("created_at", "updated_at")

    def rename_column(self, old: str, new: str) -> None:
        self.operations.append(Operation("rename_column", [old], to=new))

    def drop_primary(self, name: str | None = None) -> None:
        """Elimina la chiave primaria (su PostgreSQL di nome ``<tabella>_pkey``, se non indicato)."""
        self.operations.append(Operation("drop_primary", name=name))

    def drop_unique(self, index: str | Sequence[str]) -> None:
        """Elimina un indice ``UNIQUE``: per nome, o per colonne se creato con il nome automatico."""
        self.operations.append(Operation("drop_index", name=self._index_name(index, "unique")))

    def drop_index(self, index: str | Sequence[str]) -> None:
        """Elimina un indice: per nome, o per colonne se creato con il nome automatico."""
        self.operations.append(Operation("drop_index", name=self._index_name(index, "index")))

    def drop_foreign(self, key: str | Sequence[str]) -> None:
        """Elimina una chiave esterna: per nome (stringa) o per colonne (lista)."""
        if isinstance(key, str):
            self.operations.append(Operation("drop_foreign", name=key))
        else:
            columns = list(key)
            self.operations.append(
                Operation("drop_foreign", columns, name=index_name(self.name, columns, "foreign"))
            )

    def rename_index(self, old: str, new: str) -> None:
        self.operations.append(Operation("rename_index", name=old, to=new))

    def _index_name(self, index: str | Sequence[str], suffix: str) -> str:
        return index if isinstance(index, str) else index_name(self.name, list(index), suffix)


def _fraction(name: str, precision: int | None) -> int | None:
    """La precisione dei secondi: da 0 (secondi interi) a 6 (microsecondi)."""
    if precision is not None and not 0 <= precision <= 6:
        raise MigrationError(f"'{name}': precision deve essere tra 0 e 6.")
    return precision


def index_name(table: str, columns: list[str], suffix: str) -> str:
    """Il nome automatico di indici e chiavi: ``<tabella>_<colonne>_<suffisso>``.

    PostgreSQL tronca i nomi oltre 63 caratteri: quelli più lunghi finiscono con un
    hash, così restano unici e uguali a ogni esecuzione.
    """
    name = f"{table}_{'_'.join(columns)}_{suffix}".lower().replace("-", "_").replace(".", "_")
    if len(name) <= 63:
        return name
    digest = hashlib.sha256(name.encode()).hexdigest()[:8]
    return f"{name[:54]}_{digest}"
