"""La struttura di una tabella esistente, letta dal database: :class:`TableInfo`.

Ogni dialetto la legge dal suo catalogo (:meth:`Dialect.inspect`). La usano
``remige schema:import``, che scrive una migrazione da un database esistente, e
``remige db:export``, che deve sapere in che ordine esportare le tabelle e quali colonne
sono calcolate.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ColumnInfo:
    """Una colonna com'è nel database."""

    name: str
    #: il tipo SQL com'è scritto nel catalogo, es. ``VARCHAR(255)`` o ``character varying(255)``.
    sql_type: str
    nullable: bool = True
    #: il default come SQL (``'bozza'``, ``0``, ``CURRENT_TIMESTAMP``), o ``None``.
    default: str | None = None
    auto_increment: bool = False
    #: per le colonne calcolate: ``(espressione, stored)``.
    generated: tuple[str, bool] | None = None
    collation: str | None = None
    comment: str | None = None


@dataclass
class IndexInfo:
    """Un indice: colonne (nomi, o :class:`Expression` per le espressioni), ``WHERE``, metodo.

    ``name`` è vuoto per gli indici che il database crea da solo per un vincolo ``UNIQUE``.
    """

    name: str
    columns: list[Any]
    unique: bool = False
    where: str | None = None
    #: il metodo dell'indice (``gin``, ``gist``, ...), se non è quello di default.
    algorithm: str | None = None


@dataclass
class ForeignKeyInfo:
    name: str | None
    columns: list[str]
    on_table: str
    on_columns: list[str]
    on_delete: str | None = None
    on_update: str | None = None


@dataclass
class CheckInfo:
    name: str | None
    expression: str


@dataclass
class TableInfo:
    """Una tabella: colonne, chiave primaria, indici, chiavi esterne, vincoli ``CHECK``."""

    name: str
    columns: list[ColumnInfo] = field(default_factory=list)
    primary: list[str] = field(default_factory=list)
    primary_name: str | None = None
    indexes: list[IndexInfo] = field(default_factory=list)
    foreign_keys: list[ForeignKeyInfo] = field(default_factory=list)
    checks: list[CheckInfo] = field(default_factory=list)
    comment: str | None = None

    def column(self, name: str) -> ColumnInfo:
        return next(column for column in self.columns if column.name == name)

    @property
    def stored_columns(self) -> list[str]:
        """Le colonne in cui si può scrivere (non calcolate)."""
        return [column.name for column in self.columns if column.generated is None]

    @property
    def references(self) -> set[str]:
        """Le altre tabelle che questa riferisce con le chiavi esterne."""
        return {key.on_table for key in self.foreign_keys if key.on_table != self.name}


def dependency_order(tables: dict[str, TableInfo]) -> list[str]:
    """I nomi delle tabelle in un ordine in cui ognuna viene dopo quelle che riferisce.

    Con riferimenti circolari (``teams`` → ``users`` → ``teams``) il ciclo si spezza dalla
    prima delle sue tabelle in ordine alfabetico: le sue chiavi verso le altre del ciclo
    vanno aggiunte dopo.
    """
    ordered: list[str] = []
    remaining = dict(sorted(tables.items()))
    while remaining:
        ready = [name for name, info in remaining.items() if not (info.references & remaining.keys())]
        if not ready:
            ready = [next(name for name in remaining if _in_cycle(name, remaining))]
        for name in ready:
            ordered.append(name)
            del remaining[name]
    return ordered


def _in_cycle(start: str, tables: dict[str, TableInfo]) -> bool:
    """``True`` se, seguendo i riferimenti, da ``start`` si torna a ``start``."""
    seen: set[str] = set()
    pending = [start]
    while pending:
        for name in tables[pending.pop()].references & tables.keys():
            if name == start:
                return True
            if name not in seen:
                seen.add(name)
                pending.append(name)
    return False


def plain_default(sql: str | None) -> tuple[bool, Any]:
    """Un default SQL come valore Python, se è un letterale semplice: ``(True, valore)``.

    ``'bozza'`` → ``"bozza"``, ``12`` → ``12``, ``1.5`` → ``1.5``, ``true`` → ``True``, ``NULL``
    → ``None``. Le espressioni (``CURRENT_TIMESTAMP``, ``now()``, ...) danno ``(False, sql)``.
    """
    if sql is None:
        return False, None
    text = sql.strip()
    while text.startswith("(") and text.endswith(")") and _balanced(text[1:-1]):
        text = text[1:-1].strip()
    if text.upper() == "NULL":
        return True, None
    if text.lower() in ("true", "false"):
        return True, text.lower() == "true"
    if text.startswith("'"):
        end = _string_end(text)
        rest = text[end:].strip()
        if end and (not rest or rest.startswith("::")):  # PostgreSQL: 'bozza'::character varying
            return True, text[1 : end - 1].replace("''", "'")
    for kind in (int, float):
        try:
            return True, kind(text)
        except ValueError:
            pass
    return False, text


def _string_end(text: str) -> int:
    """La posizione dopo l'apice che chiude la stringa iniziale, o 0."""
    position = 1
    while position < len(text):
        if text[position] == "'":
            if position + 1 < len(text) and text[position + 1] == "'":
                position += 2
                continue
            return position + 1
        position += 1
    return 0


def _balanced(text: str) -> bool:
    depth = 0
    for char in text:
        depth += {"(": 1, ")": -1}.get(char, 0)
        if depth < 0:
            return False
    return depth == 0
