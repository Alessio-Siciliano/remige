"""Columns and their parts: :class:`Column`, :class:`ForeignKey` and :class:`Expression`.

``table.string("email").nullable().unique()`` creates a :class:`Column` (inside the
:class:`Table`) and sets its options; ``table.foreign("team_id").references("teams")``
creates a :class:`ForeignKey`; ``Expression("CURRENT_TIMESTAMP")`` is a piece of SQL written
as it is (defaults, indexes). The checks on the values that end up in the SQL live here too.
No SQL here: the dialect writes it.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from ....exceptions import MigrationError

#: the actions allowed for ``ON DELETE`` / ``ON UPDATE``: they end up in the SQL, so only these.
FOREIGN_KEY_ACTIONS = ("cascade", "set null", "set default", "restrict", "no action")


def as_list(columns: str | Sequence[str]) -> list[str]:
    result = [columns] if isinstance(columns, str) else list(columns)
    if not result:
        raise MigrationError("At least one column is required.")
    return result


def foreign_key_action(action: str) -> str:
    normalized = " ".join(action.lower().replace("_", " ").split())
    if normalized not in FOREIGN_KEY_ACTIONS:
        raise MigrationError(f"Invalid action '{action}': use one of {', '.join(FOREIGN_KEY_ACTIONS)}.")
    return normalized


def positive(value: int, label: str) -> int:
    if value < 1:
        raise MigrationError(f"{label} must be at least 1.")
    return value


class Expression:
    """An SQL expression written as it is, e.g. ``Expression("CURRENT_TIMESTAMP")``.

    Use it as the value of :meth:`Column.default` when the default is not a fixed
    value but a database expression. The text is **not** checked:
    never build it from data that comes from users.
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
    """A foreign key: ``table.foreign("team_id").references("teams").on_delete("cascade")``."""

    def __init__(self, table: str, columns: list[str], name: str | None = None) -> None:
        self.table = table
        self.columns = columns
        self.name = name
        self.on_table = ""
        self.on_columns: list[str] = []
        self.delete_action: str | None = None
        self.update_action: str | None = None

    def references(self, table: str, columns: str | Sequence[str] = "id") -> ForeignKey:
        """The referenced table and columns (``id`` by default)."""
        self.on_table = table
        self.on_columns = as_list(columns)
        return self

    def on_delete(self, action: str) -> ForeignKey:
        """What happens to the rows when the referenced row is deleted: ``"cascade"``, ``"set null"``, ..."""
        self.delete_action = foreign_key_action(action)
        return self

    def on_update(self, action: str) -> ForeignKey:
        """What happens to the rows when the referenced key changes."""
        self.update_action = foreign_key_action(action)
        return self

    def cascade_on_delete(self) -> ForeignKey:
        return self.on_delete("cascade")

    def null_on_delete(self) -> ForeignKey:
        return self.on_delete("set null")

    def restrict_on_delete(self) -> ForeignKey:
        return self.on_delete("restrict")


#: "no default": not the same as ``None``, which is a valid default (``DEFAULT NULL``).
_MISSING: Any = object()


class Column:
    """A column: type and options, set by chaining (``table.string("email").unique()``).

    Columns are ``NOT NULL`` unless you call :meth:`nullable`.
    """

    def __init__(self, table: str, name: str, type: str, **params: Any) -> None:
        self.table = table
        self.name = name
        #: the abstract type (``string``, ``integer``, ...): the dialect translates it.
        self.type = type
        #: the type parameters, e.g. ``length`` for ``string`` or ``precision``/``scale`` for ``decimal``.
        self.params = params
        self.is_nullable = False
        self.default_value: Any = _MISSING
        self.collation_name: str | None = None
        self.comment_text: str | None = None
        #: ``(expression, stored)`` for generated columns.
        self.generated: tuple[str, bool] | None = None
        self.auto_increment = False
        self.is_primary = False
        #: ``False``, ``True`` (automatic name) or the index name.
        self.unique_index: bool | str = False
        self.plain_index: bool | str = False
        self.foreign_key: ForeignKey | None = None
        self.is_change = False
        #: with :meth:`change`, the expression that converts the existing values.
        self.using_expression: str | None = None
        #: for auto-incrementing keys: the first value.
        self.start: int | None = None

    @property
    def has_default(self) -> bool:
        return self.default_value is not _MISSING

    # -- options --------------------------------------------------------------

    def nullable(self, value: bool = True) -> Column:
        """The column accepts ``NULL`` (it doesn't by default)."""
        self.is_nullable = value
        return self

    def default(self, value: Any) -> Column:
        """The default value: a Python value (``0``, ``"draft"``, ``True``, ``None``, ...)
        or a database expression with :class:`Expression`."""
        self.default_value = value
        return self

    def use_current(self) -> Column:
        """Default to the current time (``CURRENT_TIMESTAMP``), for dates and times."""
        return self.default(Expression("CURRENT_TIMESTAMP"))

    def unique(self, name: str | None = None) -> Column:
        """A ``UNIQUE`` index on the column (automatic name: ``<table>_<column>_unique``)."""
        self.unique_index = name or True
        return self

    def index(self, name: str | None = None) -> Column:
        """An index on the column (automatic name: ``<table>_<column>_index``)."""
        self.plain_index = name or True
        return self

    def primary(self) -> Column:
        """The column is the primary key. For a key on several columns: ``table.primary([...])``."""
        self.is_primary = True
        return self

    def comment(self, text: str) -> Column:
        """A comment on the column (PostgreSQL; SQLite has no comments and ignores it)."""
        self.comment_text = text
        return self

    def collation(self, name: str) -> Column:
        """The column collation, e.g. ``"NOCASE"`` on SQLite or ``"C"`` on PostgreSQL."""
        self.collation_name = name
        return self

    def stored_as(self, expression: str) -> Column:
        """A generated column saved on disk, e.g. ``stored_as("price * quantity")``."""
        self.generated = (expression, True)
        return self

    def virtual_as(self, expression: str) -> Column:
        """A generated column computed on every read (SQLite; PostgreSQL from version 18)."""
        self.generated = (expression, False)
        return self

    def starting_value(self, value: int) -> Column:
        """For ``id()``/``increments()``: the first value of the counter (1 by default)."""
        if not self.auto_increment:
            raise MigrationError(f"starting_value() only works on auto-incrementing keys ('{self.name}').")
        self.start = value
        return self

    def change(self) -> Column:
        """Change a column that already exists, instead of adding it (only in ``schema.table``).

        The new definition **replaces** the old one: type, ``NULL``, default, collation and
        comment are the ones written here. If the column was ``nullable`` and must stay so,
        say it again. The column's indexes, primary key and foreign keys stay.
        """
        self.is_change = True
        return self

    def using(self, expression: str) -> Column:
        """With :meth:`change`: how to convert the existing values, e.g. ``using("trim(price)")``.

        By default the database converts the values to the new type.
        """
        self.using_expression = expression
        return self

    def references(self, table: str, column: str = "id", name: str | None = None) -> ForeignKey:
        """A foreign key to ``table.column``; returns the key for ``on_delete``/``on_update``.

        Write it **last**: ``table.foreign_id("team_id").nullable().references("teams")``.
        """
        self.foreign_key = ForeignKey(self.table, [self.name], name).references(table, column)
        return self.foreign_key
