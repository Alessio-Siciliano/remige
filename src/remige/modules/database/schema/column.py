"""Le colonne e le loro parti: :class:`Column`, :class:`ForeignKey` ed :class:`Expression`.

``table.string("email").nullable().unique()`` crea una :class:`Column` (dentro il
:class:`Table`) e ne imposta le opzioni; ``table.foreign("team_id").references("teams")``
una :class:`ForeignKey`; ``Expression("CURRENT_TIMESTAMP")`` è un pezzo di SQL scritto così
com'è (default, indici). Qui ci sono anche i controlli sui valori che finiscono nell'SQL.
Non contiene SQL: lo scrive il dialetto.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from ....exceptions import MigrationError

#: azioni ammesse per ``ON DELETE`` / ``ON UPDATE``: finiscono nell'SQL, quindi solo queste.
FOREIGN_KEY_ACTIONS = ("cascade", "set null", "set default", "restrict", "no action")


def as_list(columns: str | Sequence[str]) -> list[str]:
    result = [columns] if isinstance(columns, str) else list(columns)
    if not result:
        raise MigrationError("Serve almeno una colonna.")
    return result


def foreign_key_action(action: str) -> str:
    normalized = " ".join(action.lower().replace("_", " ").split())
    if normalized not in FOREIGN_KEY_ACTIONS:
        raise MigrationError(f"Azione '{action}' non valida: usa una tra {', '.join(FOREIGN_KEY_ACTIONS)}.")
    return normalized


def positive(value: int, label: str) -> int:
    if value < 1:
        raise MigrationError(f"{label} deve essere almeno 1.")
    return value


class Expression:
    """Un'espressione SQL scritta così com'è, es. ``Expression("CURRENT_TIMESTAMP")``.

    Si usa come valore di :meth:`Column.default` quando il default non è un
    valore fisso ma un'espressione del database. Il testo **non** viene controllato:
    non costruirlo mai con dati che arrivano dagli utenti.
    """

    def __init__(self, sql: str) -> None:
        self.sql = sql

    def __repr__(self) -> str:
        return f"Expression({self.sql!r})"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Expression) and other.sql == self.sql

    def __hash__(self) -> int:
        return hash(self.sql)


class ForeignKey:
    """Una chiave esterna: ``table.foreign("team_id").references("teams").on_delete("cascade")``."""

    def __init__(self, table: str, columns: list[str], name: str | None = None) -> None:
        self.table = table
        self.columns = columns
        self.name = name
        self.on_table = ""
        self.on_columns: list[str] = []
        self.delete_action: str | None = None
        self.update_action: str | None = None

    def references(self, table: str, columns: str | Sequence[str] = "id") -> ForeignKey:
        """La tabella e le colonne riferite (di default ``id``)."""
        self.on_table = table
        self.on_columns = as_list(columns)
        return self

    def on_delete(self, action: str) -> ForeignKey:
        """Cosa succede alle righe quando si elimina quella riferita: ``"cascade"``, ``"set null"``, ...)"""
        self.delete_action = foreign_key_action(action)
        return self

    def on_update(self, action: str) -> ForeignKey:
        """Cosa succede alle righe quando cambia la chiave riferita."""
        self.update_action = foreign_key_action(action)
        return self

    def cascade_on_delete(self) -> ForeignKey:
        return self.on_delete("cascade")

    def null_on_delete(self) -> ForeignKey:
        return self.on_delete("set null")

    def restrict_on_delete(self) -> ForeignKey:
        return self.on_delete("restrict")


#: "nessun default": diverso da ``None``, che è un default valido (``DEFAULT NULL``).
_MISSING: Any = object()


class Column:
    """Una colonna: tipo e opzioni, impostate a catena (``table.string("email").unique()``).

    Le colonne sono ``NOT NULL`` se non si chiama :meth:`nullable`.
    """

    def __init__(self, table: str, name: str, type: str, **params: Any) -> None:
        self.table = table
        self.name = name
        #: il tipo astratto (``string``, ``integer``, ...): il dialetto lo traduce.
        self.type = type
        #: parametri del tipo, es. ``length`` per ``string`` o ``precision``/``scale`` per ``decimal``.
        self.params = params
        self.is_nullable = False
        self.default_value: Any = _MISSING
        self.collation_name: str | None = None
        self.comment_text: str | None = None
        #: ``(espressione, stored)`` per le colonne calcolate.
        self.generated: tuple[str, bool] | None = None
        self.auto_increment = False
        self.is_primary = False
        #: ``False``, ``True`` (nome automatico) o il nome dell'indice.
        self.unique_index: bool | str = False
        self.plain_index: bool | str = False
        self.foreign_key: ForeignKey | None = None
        self.is_change = False
        #: con :meth:`change`, l'espressione che converte i valori esistenti.
        self.using_expression: str | None = None
        #: per le chiavi che si incrementano: il primo valore.
        self.start: int | None = None

    @property
    def has_default(self) -> bool:
        return self.default_value is not _MISSING

    # -- opzioni -------------------------------------------------------------

    def nullable(self, value: bool = True) -> Column:
        """La colonna accetta ``NULL`` (di default no)."""
        self.is_nullable = value
        return self

    def default(self, value: Any) -> Column:
        """Il valore di default: un valore Python (``0``, ``"bozza"``, ``True``, ``None``, ...)
        o un'espressione del database con :class:`Expression`."""
        self.default_value = value
        return self

    def use_current(self) -> Column:
        """Default all'istante corrente (``CURRENT_TIMESTAMP``), per date e orari."""
        return self.default(Expression("CURRENT_TIMESTAMP"))

    def unique(self, name: str | None = None) -> Column:
        """Un indice ``UNIQUE`` sulla colonna (nome automatico: ``<tabella>_<colonna>_unique``)."""
        self.unique_index = name or True
        return self

    def index(self, name: str | None = None) -> Column:
        """Un indice sulla colonna (nome automatico: ``<tabella>_<colonna>_index``)."""
        self.plain_index = name or True
        return self

    def primary(self) -> Column:
        """La colonna è la chiave primaria. Per una chiave su più colonne: ``table.primary([...])``."""
        self.is_primary = True
        return self

    def comment(self, text: str) -> Column:
        """Un commento sulla colonna (PostgreSQL; SQLite non ha commenti e lo ignora)."""
        self.comment_text = text
        return self

    def collation(self, name: str) -> Column:
        """La collation della colonna, es. ``"NOCASE"`` su SQLite o ``"C"`` su PostgreSQL."""
        self.collation_name = name
        return self

    def stored_as(self, expression: str) -> Column:
        """Colonna calcolata e salvata su disco, es. ``stored_as("prezzo * quantita")``."""
        self.generated = (expression, True)
        return self

    def virtual_as(self, expression: str) -> Column:
        """Colonna calcolata a ogni lettura (SQLite; PostgreSQL dalla versione 18)."""
        self.generated = (expression, False)
        return self

    def starting_value(self, value: int) -> Column:
        """Per ``id()``/``increments()``: il primo valore del contatore (di default 1)."""
        if not self.auto_increment:
            raise MigrationError(
                f"starting_value() vale solo per le chiavi che si incrementano ('{self.name}')."
            )
        self.start = value
        return self

    def change(self) -> Column:
        """Modifica una colonna che esiste già, invece di aggiungerla (solo in ``schema.table``).

        La nuova definizione **sostituisce** la vecchia: tipo, ``NULL``, default, collation e
        commento sono quelli scritti qui. Se la colonna era ``nullable`` e deve restarlo,
        va ripetuto. Indici, chiave primaria e chiavi esterne della colonna restano.
        """
        self.is_change = True
        return self

    def using(self, expression: str) -> Column:
        """Con :meth:`change`: come convertire i valori esistenti, es. ``using("trim(prezzo)")``.

        Di default i valori sono convertiti al nuovo tipo dal database.
        """
        self.using_expression = expression
        return self

    def references(self, table: str, column: str = "id", name: str | None = None) -> ForeignKey:
        """Chiave esterna verso ``table.column``; restituisce la chiave per ``on_delete``/``on_update``.

        Va scritta **per ultima**: ``table.foreign_id("team_id").nullable().references("teams")``.
        """
        self.foreign_key = ForeignKey(self.table, [self.name], name).references(table, column)
        return self.foreign_key
