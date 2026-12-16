"""The :class:`Table`: the description of a table, the same for every database.

It's what you get in the ``with`` block::

    with self.schema.create("users") as table:     # table is a Table
        table.id()
        table.string("email").unique()

Each method adds an :class:`Operation` to the ``table.operations`` list, in the order you
write it: a column, an index, a change. The :class:`Table` holds no SQL and doesn't touch
the database: when the block closes, the database dialect (:mod:`.dialects`) translates it
into SQL and runs it.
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
    """A change to the table, in the order it's written in the block."""

    kind: str
    #: the columns; in indexes also expressions (``Expression("lower(email)")``).
    columns: list[Any] = field(default_factory=list)
    name: str | None = None
    column: Column | None = None
    foreign: ForeignKey | None = None
    to: str | None = None
    #: for indexes: the condition of a partial index (``WHERE``).
    where: str | None = None
    #: for indexes: the method (PostgreSQL ``USING gin``, ``gist``, ``brin``, ``hash``).
    algorithm: str | None = None
    #: for ``CHECK`` constraints: the expression; for ``fulltext``: the language.
    expression: str | None = None


class Table:
    """The definition of a table, collected in the ``with`` block of ``schema.create``/``schema.table``.

    Each type method (``string``, ``integer``, ...) adds a column and returns it, so you can
    chain its options; the other methods add indexes and changes.
    """

    def __init__(self, name: str, creating: bool) -> None:
        #: the table name.
        self.name = name
        self.creating = creating
        self.operations: list[Operation] = []
        self.table_comment: str | None = None
        #: the table options (``temporary``, ``if_not_exists``, ``strict``, ...): see below.
        self.options: set[str] = set()

    @property
    def columns(self) -> list[Column]:
        """The added or changed columns, in order."""
        return [c.column for c in self.operations if c.column is not None]

    # -- column types --------------------------------------------------------

    def column(self, name: str, type: str, **params: Any) -> Column:
        """A column of any type of the dialect (the methods below use it)."""
        definition = Column(self.name, name, type, **params)
        self.operations.append(Operation("column", column=definition))
        return definition

    def id(self, name: str = "id") -> Column:
        """An auto-incrementing integer primary key (``BIGINT`` where it exists)."""
        return self.big_increments(name)

    def increments(self, name: str) -> Column:
        """An auto-incrementing ``INTEGER`` primary key."""
        column = self.column(name, "increments")
        column.auto_increment = True
        return column

    def big_increments(self, name: str) -> Column:
        """An auto-incrementing ``BIGINT`` primary key."""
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
        """A column for a foreign key to an ``id``: add ``.references("table")``."""
        return self.column(name, "big_integer")

    def boolean(self, name: str) -> Column:
        return self.column(name, "boolean")

    def string(self, name: str, length: int = 255) -> Column:
        """Text of at most ``length`` characters (``VARCHAR``)."""
        return self.column(name, "string", length=positive(length, "length"))

    def char(self, name: str, length: int = 255) -> Column:
        """Text of exactly ``length`` characters (``CHAR``)."""
        return self.column(name, "char", length=positive(length, "length"))

    def text(self, name: str) -> Column:
        """Text of any length."""
        return self.column(name, "text")

    def decimal(self, name: str, precision: int = 8, scale: int = 2) -> Column:
        """An exact decimal number: ``precision`` digits in all, ``scale`` after the decimal point."""
        if not 0 <= scale <= precision:
            raise MigrationError(f"decimal('{name}'): scale must be between 0 and precision ({precision}).")
        return self.column(name, "decimal", precision=positive(precision, "precision"), scale=scale)

    def float(self, name: str) -> Column:
        """A double-precision floating-point number."""
        return self.column(name, "float")

    def date(self, name: str) -> Column:
        return self.column(name, "date")

    def time(self, name: str, precision: int | None = None) -> Column:
        return self.column(name, "time", precision=_fraction(name, precision))

    def datetime(self, name: str, precision: int | None = None) -> Column:
        """Date and time, without time zone."""
        return self.column(name, "datetime", precision=_fraction(name, precision))

    def datetime_tz(self, name: str, precision: int | None = None) -> Column:
        """Date and time with time zone (PostgreSQL ``TIMESTAMPTZ``)."""
        return self.column(name, "datetime_tz", precision=_fraction(name, precision))

    def json(self, name: str) -> Column:
        """A JSON document (PostgreSQL ``JSONB``, SQLite ``TEXT``)."""
        return self.column(name, "json")

    def uuid(self, name: str) -> Column:
        """A UUID (PostgreSQL ``UUID``, SQLite ``CHAR(36)``)."""
        return self.column(name, "uuid")

    def binary(self, name: str) -> Column:
        """Binary data (PostgreSQL ``BYTEA``, SQLite ``BLOB``)."""
        return self.column(name, "binary")

    def tiny_integer(self, name: str) -> Column:
        """A small integer (PostgreSQL ``SMALLINT``, which has no smaller type)."""
        return self.column(name, "tiny_integer")

    def medium_text(self, name: str) -> Column:
        return self.column(name, "medium_text")

    def long_text(self, name: str) -> Column:
        return self.column(name, "long_text")

    def enum(self, name: str, values: Sequence[str]) -> Column:
        """One of the allowed values: ``table.enum("status", ["draft", "published"])``.

        It becomes a string with a ``CHECK`` constraint (named ``<table>_<column>_check``).
        """
        if not values:
            raise MigrationError(f"enum('{name}'): at least one value is required.")
        return self.column(name, "enum", values=list(values))

    def ip_address(self, name: str) -> Column:
        """An IPv4 or IPv6 address (PostgreSQL ``INET``)."""
        return self.column(name, "ip_address")

    def mac_address(self, name: str) -> Column:
        """A MAC address (PostgreSQL ``MACADDR``)."""
        return self.column(name, "mac_address")

    def year(self, name: str) -> Column:
        return self.column(name, "year")

    def custom(self, name: str, sql_type: str) -> Column:
        """A column of any database type, written as it is.

        For the types the builder doesn't know: ``table.custom("search", "TSVECTOR")``,
        ``table.custom("tags", "TEXT[]")``, ``table.custom("location", "GEOGRAPHY(POINT, 4326)")``.
        """
        return self.column(name, "custom", sql_type=sql_type)

    def soft_deletes(self, name: str = "deleted_at") -> Column:
        """The "soft" deletion date (``nullable``): the row stays, with the date."""
        return self.datetime(name).nullable()

    def timestamps(self) -> None:
        """The ``created_at`` and ``updated_at`` columns, date and time, ``nullable``."""
        self.datetime("created_at").nullable()
        self.datetime("updated_at").nullable()

    def timestamps_tz(self) -> None:
        """Like :meth:`timestamps`, with time zone."""
        self.datetime_tz("created_at").nullable()
        self.datetime_tz("updated_at").nullable()

    # -- indexes and keys ----------------------------------------------------

    def primary(self, columns: str | Sequence[str], name: str | None = None) -> None:
        """The primary key, also on several columns: ``table.primary(["order_id", "line"])``."""
        self.operations.append(Operation("primary", as_list(columns), name))

    def unique(
        self,
        columns: str | Expression | Sequence[str | Expression],
        name: str | None = None,
        where: str | None = None,
        algorithm: str | None = None,
    ) -> None:
        """A ``UNIQUE`` index, also on several columns or expressions, also partial (``where``)."""
        columns, name = self._index_parts(columns, name, "unique")
        self.operations.append(Operation("unique", columns, name, where=where, algorithm=algorithm))

    def index(
        self,
        columns: str | Expression | Sequence[str | Expression],
        name: str | None = None,
        where: str | None = None,
        algorithm: str | None = None,
    ) -> None:
        """An index on columns or expressions.

        Args:
            columns: ``"email"``, ``["a", "b"]``, or expressions: ``Expression("lower(email)")``,
                ``Expression("created_at DESC")``.
            name: the name; required with expressions.
            where: for a partial index, e.g. ``"deleted_at IS NULL"``.
            algorithm: the index method on PostgreSQL: ``"gin"``, ``"gist"``, ``"brin"``, ``"hash"``.
        """
        columns, name = self._index_parts(columns, name, "index")
        self.operations.append(Operation("index", columns, name, where=where, algorithm=algorithm))

    def fulltext(
        self, columns: str | Sequence[str], name: str | None = None, language: str = "simple"
    ) -> None:
        """A full-text search index (PostgreSQL: ``to_tsvector`` with a GIN index).

        SQLite has no full-text indexes: there full-text search is an FTS5 virtual table,
        to create with ``db.execute(...)``.
        """
        items, name = self._index_parts(columns, name, "fulltext")
        self.operations.append(Operation("fulltext", items, name, expression=language))

    def spatial_index(self, columns: str | Sequence[str], name: str | None = None) -> None:
        """A spatial index (PostgreSQL ``USING gist``, for geometric and PostGIS types)."""
        items, name = self._index_parts(columns, name, "spatial")
        self.operations.append(Operation("index", items, name, algorithm="gist"))

    def check(self, expression: str, name: str | None = None) -> None:
        """A ``CHECK`` constraint on the table: ``table.check("price >= 0", "price_positive")``.

        Without a name: ``<table>_check_<n>``, where ``n`` is the number of the constraint in the block.
        """
        count = sum(operation.kind == "check" for operation in self.operations) + 1
        self.operations.append(
            Operation("check", name=name or f"{self.name}_check_{count}", expression=expression)
        )

    def drop_check(self, name: str) -> None:
        """Drop a ``CHECK`` constraint by name."""
        self.operations.append(Operation("drop_check", name=name))

    def _index_parts(
        self, columns: str | Expression | Sequence[str | Expression], name: str | None, suffix: str
    ) -> tuple[list[Any], str]:
        items: list[Any] = [columns] if isinstance(columns, str | Expression) else list(columns)
        if not items:
            raise MigrationError("At least one column is required.")
        if name is None:
            if any(isinstance(item, Expression) for item in items):
                raise MigrationError("An index on expressions needs a name: index(..., name='...').")
            name = index_name(self.name, items, suffix)
        return items, name

    def foreign(self, columns: str | Sequence[str], name: str | None = None) -> ForeignKey:
        """A foreign key: ``table.foreign("team_id").references("teams")``."""
        key = ForeignKey(self.name, as_list(columns), name)
        self.operations.append(Operation("foreign", key.columns, name, foreign=key))
        return key

    def comment(self, text: str) -> None:
        """A comment on the table (PostgreSQL; SQLite has no comments and ignores it)."""
        self.table_comment = text

    # -- table options (schema.create) ---------------------------------------

    def temporary(self) -> None:
        """A temporary table: it goes away when the connection closes."""
        self._option("temporary")

    def if_not_exists(self) -> None:
        """Create the table only if it doesn't exist yet."""
        self._option("if_not_exists")

    def strict(self) -> None:
        """SQLite: a ``STRICT`` table, which rejects values of the wrong type (ignored elsewhere)."""
        self._option("strict")

    def without_rowid(self) -> None:
        """SQLite: a ``WITHOUT ROWID`` table, it needs a primary key (ignored elsewhere)."""
        self._option("without_rowid")

    def unlogged(self) -> None:
        """PostgreSQL: an ``UNLOGGED`` table, faster but lost in a crash (ignored elsewhere)."""
        self._option("unlogged")

    def _option(self, option: str) -> None:
        if not self.creating:
            raise MigrationError(f"{option}() only works in schema.create(...).")
        self.options.add(option)

    # -- changes (schema.table) ----------------------------------------------

    def rename(self, new: str) -> None:
        """Rename the table. The changes written after it apply to the new name."""
        self._table_operation(Operation("rename_table", to=new))

    def drop(self) -> None:
        """Drop the table. It must be the last thing in the block."""
        self._table_operation(Operation("drop_table"))

    def drop_if_exists(self) -> None:
        """Drop the table, if it exists. It must be the last thing in the block."""
        self._table_operation(Operation("drop_table", name="if_exists"))

    def _table_operation(self, operation: Operation) -> None:
        if self.creating:
            raise MigrationError(
                f"create('{self.name}'): rename() and drop() only work in schema.table(...)."
            )
        self.operations.append(operation)

    def drop_column(self, *names: str) -> None:
        """Drop columns, with the indexes and constraints that use them."""
        if not names:
            raise MigrationError("drop_column() needs at least one column.")
        self.operations.append(Operation("drop_column", list(names)))

    def drop_timestamps(self) -> None:
        """Drop ``created_at`` and ``updated_at``."""
        self.drop_column("created_at", "updated_at")

    def rename_column(self, old: str, new: str) -> None:
        self.operations.append(Operation("rename_column", [old], to=new))

    def drop_primary(self, name: str | None = None) -> None:
        """Drop the primary key (on PostgreSQL named ``<table>_pkey``, if not given)."""
        self.operations.append(Operation("drop_primary", name=name))

    def drop_unique(self, index: str | Sequence[str]) -> None:
        """Drop a ``UNIQUE`` index: by name, or by columns if created with the automatic name."""
        self.operations.append(Operation("drop_index", name=self._index_name(index, "unique")))

    def drop_index(self, index: str | Sequence[str]) -> None:
        """Drop an index: by name, or by columns if created with the automatic name."""
        self.operations.append(Operation("drop_index", name=self._index_name(index, "index")))

    def drop_foreign(self, key: str | Sequence[str]) -> None:
        """Drop a foreign key: by name (string) or by columns (list)."""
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
    """The precision of the seconds: from 0 (whole seconds) to 6 (microseconds)."""
    if precision is not None and not 0 <= precision <= 6:
        raise MigrationError(f"'{name}': precision must be between 0 and 6.")
    return precision


def index_name(table: str, columns: list[str], suffix: str) -> str:
    """The automatic name of indexes and keys: ``<table>_<columns>_<suffix>``.

    PostgreSQL truncates names longer than 63 characters: longer ones end with a
    hash, so they stay unique and the same on every run.
    """
    name = f"{table}_{'_'.join(columns)}_{suffix}".lower().replace("-", "_").replace(".", "_")
    if len(name) <= 63:
        return name
    digest = hashlib.sha256(name.encode()).hexdigest()[:8]
    return f"{name[:54]}_{digest}"
