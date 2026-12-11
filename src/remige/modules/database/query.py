"""Il query builder: query SQL scritte in Python, con i valori sempre passati come parametri.

Si parte dalla connessione, sincrona o asincrona::

    users = db.table("users").where("active", True).order_by("name").get()
    users = await db.table("users").where("active", True).order_by("name").get()

I nomi di tabelle e colonne finiscono tra virgolette doppie, i valori diventano parametri
con il segnaposto del driver: niente SQL costruito a mano con i dati degli utenti. Le parti
scritte a mano (:class:`Expression`, :meth:`Conditions.where_raw`, :meth:`select_raw`) usano
sempre ``?`` come segnaposto, su ogni database.

Le righe arrivano come dizionari; con :meth:`Query.into` diventano oggetti della classe che
vuoi (dataclass, modelli Pydantic, ...)::

    users = db.table("users").into(User).where("active", True).get()   # list[User]
"""

from __future__ import annotations

import copy
import math
import re
from collections.abc import AsyncIterator, Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Self, cast

from .connection import quote
from .schema.column import Expression

if TYPE_CHECKING:
    from .connection import AsyncConnection, Connection

#: una riga del risultato: ``{colonna: valore}``.
Row = dict[str, Any]
#: un nome di colonna (``"name"``, ``"users.name"``, ``"count(*) as n"``) o un'espressione SQL.
ColumnRef = str | Expression

#: gli operatori ammessi da :meth:`Conditions.where` e :meth:`Query.having`.
OPERATORS = frozenset({"=", "!=", "<>", "<", "<=", ">", ">=", "like", "not like", "ilike", "not ilike"})

# il segnaposto interno: diventa quello del driver (``?`` o ``%s``) solo quando la query è pronta
_MARK = "\x00"
# distingue "argomento non passato" da None, che in where() vale IS NULL
_UNSET: Any = object()

_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*(\.[A-Za-z_][A-Za-z0-9_$]*)*(\.\*)?")
_ALIAS = re.compile(r"(?P<ref>.+?)\s+as\s+(?P<alias>[A-Za-z_][A-Za-z0-9_]*)", re.IGNORECASE)
_AGGREGATE = re.compile(
    r"(?P<fn>count|sum|avg|min|max)\(\s*(?P<distinct>distinct\s+)?(?P<arg>[^()\s]+)\s*\)", re.IGNORECASE
)


# -- nomi, parti scritte a mano e segnaposto ----------------------------------------------


def column_sql(ref: ColumnRef) -> str:
    """Il nome di una colonna in SQL: ``users.name`` diventa ``"users"."name"``.

    Accetta anche ``*``, ``users.*``, un alias (``"name as author"``) e le funzioni di
    aggregazione su una colonna (``"count(*)"``, ``"sum(total)"``, ``"count(distinct user_id)"``).
    Tutto il resto va scritto con :class:`Expression`.

    Raises:
        ValueError: se non è un nome valido: un nome mai scritto così com'è nell'SQL.
    """
    if isinstance(ref, Expression):
        return ref.sql
    text = ref.strip()
    alias = _ALIAS.fullmatch(text)
    if alias:
        return f"{column_sql(alias['ref'])} AS {quote(alias['alias'])}"
    if text == "*":
        return "*"
    aggregate = _AGGREGATE.fullmatch(text)
    if aggregate:
        arg = aggregate["arg"]
        inner = "*" if arg == "*" else _identifier(arg, ref)
        distinct = "DISTINCT " if aggregate["distinct"] else ""
        return f"{aggregate['fn'].lower()}({distinct}{inner})"
    return _identifier(text, ref)


def table_sql(ref: str) -> str:
    """Il nome di una tabella in SQL, anche con lo schema (``public.users``) o un alias (``users as u``)."""
    text = ref.strip()
    alias = _ALIAS.fullmatch(text)
    if alias:
        return f"{table_sql(alias['ref'])} AS {quote(alias['alias'])}"
    if "*" in text:
        raise ValueError(f"'{ref}' non è un nome di tabella valido.")
    return _identifier(text, ref)


def _identifier(name: str, original: str) -> str:
    if not _IDENTIFIER.fullmatch(name):
        raise ValueError(
            f"'{original}' non è un nome di colonna o tabella valido: per un'espressione SQL "
            "usa Expression(...) o i metodi *_raw."
        )
    return ".".join(part if part == "*" else quote(part) for part in name.split("."))


def raw_sql(sql: str, params: Sequence[Any]) -> tuple[str, list[Any]]:
    """Una parte di SQL scritta a mano: i ``?`` fuori dagli apici diventano segnaposto.

    Raises:
        ValueError: se il numero di ``?`` non è quello dei parametri.
    """
    if isinstance(params, str | bytes):
        raise TypeError("i parametri vanno in una lista o una tupla, es. where_raw('...', [valore]).")
    out: list[str] = []
    marks = 0
    quoting: str | None = None
    for char in sql:
        if quoting is not None:
            if char == quoting:
                quoting = None
        elif char in "'\"":
            quoting = char
        elif char == "?":
            out.append(_MARK)
            marks += 1
            continue
        out.append(char)
    values = list(params)
    if marks != len(values):
        raise ValueError(f"{sql!r}: {marks} segnaposto '?' ma {len(values)} parametri.")
    return "".join(out), values


def finish(sql: str, params: list[Any], placeholder: str) -> str:
    """La query pronta per il driver: i segnaposto interni diventano quelli del driver.

    Con i segnaposto ``%s`` (psycopg) un ``%`` scritto nella query va raddoppiato, ma solo
    se ci sono parametri: senza, il driver non cerca segnaposto e lo lascia com'è.
    """
    if params and "%" in placeholder:
        sql = sql.replace("%", "%%")
    return sql.replace(_MARK, placeholder)


def _operator(operator: Any) -> str:
    op = str(operator).strip().lower()
    if op not in OPERATORS:
        ammessi = ", ".join(sorted(OPERATORS))
        raise ValueError(f"Operatore {operator!r} non ammesso. Ammessi: {ammessi}.")
    return op.upper()


def _value_sql(value: Any) -> tuple[str, list[Any]]:
    if isinstance(value, Expression):
        return value.sql, []
    return _MARK, [value]


def _values(values: Iterable[Any], method: str) -> list[Any]:
    if isinstance(values, str | bytes | dict):
        raise TypeError(f"{method}(): i valori vanno in una lista, es. {method}('id', [1, 2, 3]).")
    return list(values)


def _count(value: int, label: str, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{label} deve essere un intero, almeno {minimum}: ricevuto {value!r}.")
    return value


# -- le condizioni (WHERE), anche tra parentesi ---------------------------------------------


class Conditions:
    """Le condizioni di una query: i metodi ``where*``.

    Una funzione al posto della colonna raccoglie delle condizioni tra parentesi::

        # WHERE "active" = ? AND ("role" = ? OR "verified" = ?)
        q.where("active", True).where(lambda w: w.where("role", "admin").or_where("verified", True))
    """

    def __init__(self) -> None:
        self._wheres: list[tuple[str, str, list[Any]]] = []

    def where(
        self,
        column: ColumnRef | Callable[[Conditions], object],
        operator: Any = _UNSET,
        value: Any = _UNSET,
    ) -> Self:
        """``where("country", "IT")``, ``where("age", ">=", 18)``, ``where(lambda w: ...)``.

        ``None`` vale ``IS NULL`` (con ``!=``: ``IS NOT NULL``); un :class:`Expression` va
        nell'SQL così com'è.
        """
        return self._where("AND", column, operator, value)

    def or_where(
        self,
        column: ColumnRef | Callable[[Conditions], object],
        operator: Any = _UNSET,
        value: Any = _UNSET,
    ) -> Self:
        """Come :meth:`where`, unita alla condizione precedente con ``OR``."""
        return self._where("OR", column, operator, value)

    def where_in(self, column: ColumnRef, values: Iterable[Any]) -> Self:
        """``column IN (...)``. Una lista vuota non trova niente (``0 = 1``)."""
        return self._in("AND", column, _values(values, "where_in"), negate=False)

    def or_where_in(self, column: ColumnRef, values: Iterable[Any]) -> Self:
        return self._in("OR", column, _values(values, "or_where_in"), negate=False)

    def where_not_in(self, column: ColumnRef, values: Iterable[Any]) -> Self:
        """``column NOT IN (...)``. Una lista vuota non esclude niente."""
        return self._in("AND", column, _values(values, "where_not_in"), negate=True)

    def where_null(self, column: ColumnRef) -> Self:
        return self._add("AND", f"{column_sql(column)} IS NULL", [])

    def or_where_null(self, column: ColumnRef) -> Self:
        return self._add("OR", f"{column_sql(column)} IS NULL", [])

    def where_not_null(self, column: ColumnRef) -> Self:
        return self._add("AND", f"{column_sql(column)} IS NOT NULL", [])

    def or_where_not_null(self, column: ColumnRef) -> Self:
        return self._add("OR", f"{column_sql(column)} IS NOT NULL", [])

    def where_between(self, column: ColumnRef, low: Any, high: Any) -> Self:
        """``column BETWEEN low AND high``, estremi compresi."""
        return self._add("AND", f"{column_sql(column)} BETWEEN {_MARK} AND {_MARK}", [low, high])

    def where_not_between(self, column: ColumnRef, low: Any, high: Any) -> Self:
        return self._add("AND", f"{column_sql(column)} NOT BETWEEN {_MARK} AND {_MARK}", [low, high])

    def where_column(self, first: ColumnRef, operator: str, second: ColumnRef | None = None) -> Self:
        """Confronta due colonne: ``where_column("updated_at", ">", "created_at")``."""
        return self._add("AND", self._compare_columns(first, operator, second), [])

    def or_where_column(self, first: ColumnRef, operator: str, second: ColumnRef | None = None) -> Self:
        return self._add("OR", self._compare_columns(first, operator, second), [])

    def where_raw(self, sql: str, params: Sequence[Any] = ()) -> Self:
        """Una condizione scritta a mano, con ``?`` come segnaposto: ``where_raw("lower(email) = ?", [e])``.

        Il testo va nell'SQL così com'è: non costruirlo mai con dati che arrivano dagli utenti.
        """
        text, values = raw_sql(sql, params)
        return self._add("AND", f"({text})", values)

    def or_where_raw(self, sql: str, params: Sequence[Any] = ()) -> Self:
        text, values = raw_sql(sql, params)
        return self._add("OR", f"({text})", values)

    # -- interni -------------------------------------------------------------------------

    def _where(self, boolean: str, column: Any, operator: Any, value: Any) -> Self:
        if callable(column):
            group = Conditions()
            column(group)
            if group._wheres:
                sql, params = group._compile_wheres()
                self._add(boolean, f"({sql})", params)
            return self
        if value is _UNSET:
            if operator is _UNSET:
                raise TypeError(
                    "where() vuole un valore: where('colonna', valore) o where('colonna', '>=', valore)."
                )
            operator, value = "=", operator
        op = _operator(operator)
        target = column_sql(column)
        if value is None:
            if op == "=":
                return self._add(boolean, f"{target} IS NULL", [])
            if op in ("!=", "<>"):
                return self._add(boolean, f"{target} IS NOT NULL", [])
            raise ValueError(
                f"Il confronto {operator!r} con None non ha senso: usa where_null o where_not_null."
            )
        sql, params = _value_sql(value)
        return self._add(boolean, f"{target} {op} {sql}", params)

    def _in(self, boolean: str, column: ColumnRef, values: list[Any], negate: bool) -> Self:
        if not values:
            return self._add(boolean, "1 = 1" if negate else "0 = 1", [])
        marks = ", ".join(_MARK for _ in values)
        keyword = "NOT IN" if negate else "IN"
        return self._add(boolean, f"{column_sql(column)} {keyword} ({marks})", values)

    @staticmethod
    def _compare_columns(first: ColumnRef, operator: str, second: ColumnRef | None) -> str:
        if second is None:
            operator, second = "=", operator
        return f"{column_sql(first)} {_operator(operator)} {column_sql(second)}"

    def _add(self, boolean: str, sql: str, params: list[Any]) -> Self:
        self._wheres.append((boolean, sql, params))
        return self

    def _compile_wheres(self) -> tuple[str, list[Any]]:
        parts: list[str] = []
        params: list[Any] = []
        for index, (boolean, sql, values) in enumerate(self._wheres):
            parts.append(sql if index == 0 else f"{boolean} {sql}")
            params.extend(values)
        return " ".join(parts), params


# -- la pagina di risultati -----------------------------------------------------------------


@dataclass(frozen=True)
class Page[T]:
    """Una pagina di risultati, da :meth:`Query.paginate`.

    ``to_dict()`` la prepara per una risposta JSON (FastAPI, Starlette, ...).
    """

    items: list[T]
    total: int
    page: int
    per_page: int

    @property
    def pages(self) -> int:
        """Quante pagine in tutto: almeno una, anche senza risultati."""
        return max(1, math.ceil(self.total / self.per_page))

    @property
    def has_next(self) -> bool:
        return self.page < self.pages

    @property
    def has_previous(self) -> bool:
        return self.page > 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "items": self.items,
            "page": self.page,
            "per_page": self.per_page,
            "total": self.total,
            "pages": self.pages,
        }


# -- la query: costruzione e SQL ----------------------------------------------------------


class BaseQuery[T](Conditions):
    """Quello che hanno in comune :class:`Query` e :class:`AsyncQuery`: costruire l'SQL.

    I metodi modificano la query e la restituiscono, per scriverli in fila; :meth:`clone`
    ne fa una copia indipendente.
    """

    def __init__(self, table: str, placeholder: str, factory: Callable[[Row], T] | None = None) -> None:
        super().__init__()
        self._table = table_sql(table)
        self._placeholder = placeholder
        self._factory = factory
        self._columns: list[tuple[str, list[Any]]] = []
        self._distinct = False
        self._joins: list[str] = []
        self._groups: list[str] = []
        self._havings: list[tuple[str, list[Any]]] = []
        self._orders: list[str] = []
        self._limit: int | None = None
        self._offset: int | None = None

    # -- costruire ----------------------------------------------------------------------

    def select(self, *columns: ColumnRef) -> Self:
        """Le colonne da leggere (al posto di ``*``): ``select("id", "name as author")``."""
        self._columns = [(column_sql(column), []) for column in columns]
        return self

    def add_select(self, *columns: ColumnRef) -> Self:
        """Aggiunge colonne a quelle di :meth:`select`."""
        self._columns.extend((column_sql(column), []) for column in columns)
        return self

    def select_raw(self, sql: str, params: Sequence[Any] = ()) -> Self:
        """Una colonna scritta a mano, con ``?`` come segnaposto.

        ::

            select_raw("price * ? as gross", [1.22])
        """
        self._columns.append(raw_sql(sql, params))
        return self

    def distinct(self) -> Self:
        self._distinct = True
        return self

    def join(self, table: str, first: ColumnRef, operator: str, second: ColumnRef | None = None) -> Self:
        """``INNER JOIN``: ``join("users", "users.id", "orders.user_id")`` (``=`` sottinteso)."""
        return self._join("INNER JOIN", table, first, operator, second)

    def left_join(self, table: str, first: ColumnRef, operator: str, second: ColumnRef | None = None) -> Self:
        """``LEFT JOIN``: come :meth:`join`, ma tiene anche le righe senza corrispondenza."""
        return self._join("LEFT JOIN", table, first, operator, second)

    def group_by(self, *columns: ColumnRef) -> Self:
        self._groups.extend(column_sql(column) for column in columns)
        return self

    def having(self, column: ColumnRef, operator: Any, value: Any = _UNSET) -> Self:
        """Una condizione sui gruppi: ``having("count(*)", ">", 5)``."""
        if value is _UNSET:
            operator, value = "=", operator
        sql, params = _value_sql(value)
        self._havings.append((f"{column_sql(column)} {_operator(operator)} {sql}", params))
        return self

    def having_raw(self, sql: str, params: Sequence[Any] = ()) -> Self:
        text, values = raw_sql(sql, params)
        self._havings.append((f"({text})", values))
        return self

    def order_by(self, column: ColumnRef, direction: str = "asc") -> Self:
        """Ordina per una colonna: ``order_by("name")``, ``order_by("created_at", "desc")``."""
        way = direction.strip().lower()
        if way not in ("asc", "desc"):
            raise ValueError(f"Direzione {direction!r} non valida: 'asc' o 'desc'.")
        self._orders.append(f"{column_sql(column)} {way.upper()}")
        return self

    def latest(self, column: ColumnRef = "created_at") -> Self:
        """Dal più recente: ``order_by(column, "desc")``."""
        return self.order_by(column, "desc")

    def oldest(self, column: ColumnRef = "created_at") -> Self:
        """Dal più vecchio: ``order_by(column, "asc")``."""
        return self.order_by(column, "asc")

    def limit(self, count: int) -> Self:
        self._limit = _count(count, "limit", 0)
        return self

    def offset(self, count: int) -> Self:
        """Salta le prime ``count`` righe. Va con :meth:`limit`."""
        self._offset = _count(count, "offset", 0)
        return self

    def clone(self) -> Self:
        """Una copia indipendente: le modifiche alla copia non toccano l'originale."""
        twin = copy.copy(self)
        for name in ("_wheres", "_columns", "_joins", "_groups", "_havings", "_orders"):
            setattr(twin, name, list(getattr(self, name)))
        return twin

    def to_sql(self) -> tuple[str, list[Any]]:
        """L'SQL della ``SELECT`` e i suoi parametri, senza eseguirla. Per i test e il debug."""
        sql, params = self._select()
        return finish(sql, params, self._placeholder), params

    # -- l'SQL ----------------------------------------------------------------------------

    def _join(self, kind: str, table: str, first: ColumnRef, operator: str, second: ColumnRef | None) -> Self:
        condition = self._compare_columns(first, operator, second)
        self._joins.append(f"{kind} {table_sql(table)} ON {condition}")
        return self

    def _select(self, *, ordered: bool = True) -> tuple[str, list[Any]]:
        columns = ", ".join(sql for sql, _ in self._columns) or "*"
        params = [value for _, values in self._columns for value in values]
        distinct = "DISTINCT " if self._distinct else ""
        sql = f"SELECT {distinct}{columns} FROM {self._table}"
        sql += self._body(params)
        if self._groups:
            sql += " GROUP BY " + ", ".join(self._groups)
        if self._havings:
            sql += " HAVING " + " AND ".join(text for text, _ in self._havings)
            params.extend(value for _, values in self._havings for value in values)
        if ordered:
            if self._orders:
                sql += " ORDER BY " + ", ".join(self._orders)
            if self._limit is not None:
                sql += f" LIMIT {self._limit}"
            if self._offset is not None:
                if self._limit is None:
                    raise ValueError("offset() vuole anche limit(): es. .limit(20).offset(40).")
                sql += f" OFFSET {self._offset}"
        return sql, params

    def _body(self, params: list[Any]) -> str:
        """Join e ``WHERE``: aggiunge i parametri delle condizioni a ``params``."""
        sql = "".join(f" {join}" for join in self._joins)
        if self._wheres:
            condition, values = self._compile_wheres()
            sql += f" WHERE {condition}"
            params.extend(values)
        return sql

    def _aggregate_sql(self, function: str, column: ColumnRef) -> tuple[str, list[Any]]:
        expression = f"{function}({column_sql(column)})"
        if self._groups or self._distinct:
            # si conta (o somma) sul risultato raggruppato: la query diventa una sottoquery
            inner, params = self._select(ordered=False)
            outer = "count(*)" if function == "count" else expression
            sql = f"SELECT {outer} FROM ({inner}) AS {quote('aggregate')}"
        else:
            params = []
            sql = f"SELECT {expression} FROM {self._table}" + self._body(params)
        return finish(sql, params, self._placeholder), params

    def _first_sql(self) -> tuple[str, list[Any]]:
        return self.clone().limit(1).to_sql()

    def _value_query(self, column: ColumnRef) -> Self:
        query = self.clone()
        query._columns = [(column_sql(column), [])]
        return query

    def _exists_sql(self) -> tuple[str, list[Any]]:
        query = self.clone()
        query._columns = [("1", [])]
        query._orders = []
        query._offset = None
        return query.limit(1).to_sql()

    def _page_sql(self, page: int, per_page: int) -> tuple[str, list[Any]]:
        _count(page, "page", 1)
        _count(per_page, "per_page", 1)
        query = self.clone()
        query._limit, query._offset = per_page, (page - 1) * per_page
        return query.to_sql()

    def _chunk_sql(self, size: int, index: int) -> tuple[str, list[Any]]:
        if not self._orders:
            raise ValueError(
                "chunk() vuole un order_by(...): senza un ordine stabile i blocchi possono "
                "saltare o ripetere righe."
            )
        query = self.clone()
        query._limit, query._offset = size, index * size
        return query.to_sql()

    def _insert_sql(self, rows: Row | Sequence[Row]) -> tuple[str, list[Any], int]:
        batch = [rows] if isinstance(rows, dict) else list(rows)
        if not batch:
            return "", [], 0
        columns = list(batch[0])
        if not columns:
            raise ValueError(f"insert in {self._table}: una riga senza colonne.")
        params: list[Any] = []
        groups: list[str] = []
        for row in batch:
            if list(row) != columns:
                raise ValueError(
                    f"insert in {self._table}: tutte le righe devono avere le stesse colonne, "
                    f"nello stesso ordine ({', '.join(columns)})."
                )
            marks: list[str] = []
            for value in row.values():
                sql, values = _value_sql(value)
                marks.append(sql)
                params.extend(values)
            groups.append(f"({', '.join(marks)})")
        names = ", ".join(quote(column) for column in columns)
        sql = f"INSERT INTO {self._table} ({names}) VALUES {', '.join(groups)}"
        return sql, params, len(batch)

    def _finish_insert(self, rows: Row | Sequence[Row]) -> tuple[str, list[Any], int]:
        sql, params, count = self._insert_sql(rows)
        return finish(sql, params, self._placeholder), params, count

    def _insert_get_id_sql(self, row: Row, key: str) -> tuple[str, list[Any]]:
        if not isinstance(row, dict):
            raise TypeError("insert_get_id() inserisce una riga sola: un dizionario {colonna: valore}.")
        sql, params, _ = self._insert_sql(row)
        sql += f" RETURNING {quote(key)}"
        return finish(sql, params, self._placeholder), params

    def _update_sql(self, values: dict[str, Any]) -> tuple[str, list[Any]]:
        if not values:
            raise ValueError(f"update di {self._table}: nessuna colonna da aggiornare.")
        params: list[Any] = []
        assignments: list[str] = []
        for column, value in values.items():
            sql, extra = _value_sql(value)
            assignments.append(f"{quote(column)} = {sql}")
            params.extend(extra)
        sql = f"UPDATE {self._table} SET {', '.join(assignments)}" + self._guarded_where("update", params)
        return finish(sql, params, self._placeholder), params

    def _increment_sql(
        self, column: str, amount: float, extra: dict[str, Any] | None
    ) -> tuple[str, list[Any]]:
        if isinstance(amount, bool) or not isinstance(amount, int | float):
            raise TypeError(f"increment/decrement: la quantità deve essere un numero, ricevuto {amount!r}.")
        target = quote(column)
        assignments = [f"{target} = {target} + {_MARK}"]
        params: list[Any] = [amount]
        for name, value in (extra or {}).items():
            sql, more = _value_sql(value)
            assignments.append(f"{quote(name)} = {sql}")
            params.extend(more)
        sql = f"UPDATE {self._table} SET {', '.join(assignments)}" + self._guarded_where("increment", params)
        return finish(sql, params, self._placeholder), params

    def _delete_sql(self) -> tuple[str, list[Any]]:
        params: list[Any] = []
        sql = f"DELETE FROM {self._table}" + self._guarded_where("delete", params)
        return finish(sql, params, self._placeholder), params

    def _truncate_sql(self) -> str:
        if self._wheres:
            raise ValueError("truncate() svuota tutta la tabella: per alcune righe usa where(...).delete().")
        return f"DELETE FROM {self._table}"

    def _guarded_where(self, method: str, params: list[Any]) -> str:
        if self._joins:
            raise ValueError(f"{method}() con join non è supportato: scrivi l'SQL con db.execute(...).")
        if not self._wheres:
            raise ValueError(
                f"{method}() senza where(...) toccherebbe tutte le righe di {self._table}: "
                "aggiungi una condizione (per svuotare la tabella c'è truncate())."
            )
        condition, values = self._compile_wheres()
        params.extend(values)
        return f" WHERE {condition}"

    def _rows(self, rows: list[Row]) -> list[T]:
        if self._factory is None:
            return cast(list[T], rows)
        return [self._factory(row) for row in rows]

    def _row(self, row: Row | None) -> T | None:
        if row is None or self._factory is None:
            return cast(T | None, row)
        return self._factory(row)

    def _into(self, cls: Callable[..., Any]) -> Any:
        twin = self.clone()
        twin._factory = cast(Any, lambda row: cls(**row))
        return twin


# -- sincrona e asincrona ---------------------------------------------------------------------


class Query[T](BaseQuery[T]):
    """Una query su una tabella, da :meth:`Connection.table`.

    ::

        db.table("users").where("active", True).order_by("name").get()
        db.table("users").where("id", 7).update({"name": "Ada"})
    """

    def __init__(self, db: Connection, table: str, factory: Callable[[Row], T] | None = None) -> None:
        super().__init__(table, db.placeholder, factory)
        self._db = db

    def into[U](self, cls: Callable[..., U]) -> Query[U]:
        """Le righe diventano oggetti: ``cls(**riga)`` (dataclass, modelli Pydantic, ...)."""
        return cast(Query[U], self._into(cls))

    # -- leggere ------------------------------------------------------------------------

    def get(self) -> list[T]:
        """Tutte le righe."""
        sql, params = self.to_sql()
        return self._rows(self._db.fetch_all(sql, params))

    def first(self) -> T | None:
        """La prima riga, o ``None``."""
        sql, params = self._first_sql()
        return self._row(self._db.fetch_one(sql, params))

    def find(self, id: Any, key: str = "id") -> T | None:
        """La riga con quell'``id`` (o con quel valore della colonna ``key``), o ``None``."""
        return self.clone().where(key, id).first()

    def value(self, column: ColumnRef) -> Any:
        """Un valore della prima riga: ``where("id", 7).value("email")``."""
        sql, params = self._value_query(column).limit(1).to_sql()
        return self._db.fetch_value(sql, params)

    def pluck(self, column: ColumnRef) -> list[Any]:
        """I valori di una colonna: ``pluck("email")`` → ``["ada@...", ...]``."""
        sql, params = self._value_query(column).to_sql()
        return [row[0] for row in self._db.execute(sql, params).fetchall()]

    def exists(self) -> bool:
        sql, params = self._exists_sql()
        return self._db.fetch_one(sql, params) is not None

    def count(self, column: ColumnRef = "*") -> int:
        sql, params = self._aggregate_sql("count", column)
        return int(self._db.fetch_value(sql, params) or 0)

    def sum(self, column: ColumnRef) -> Any:
        return self._db.fetch_value(*self._aggregate_sql("sum", column))

    def avg(self, column: ColumnRef) -> Any:
        return self._db.fetch_value(*self._aggregate_sql("avg", column))

    def min(self, column: ColumnRef) -> Any:
        return self._db.fetch_value(*self._aggregate_sql("min", column))

    def max(self, column: ColumnRef) -> Any:
        return self._db.fetch_value(*self._aggregate_sql("max", column))

    def paginate(self, page: int = 1, per_page: int = 15) -> Page[T]:
        """Una pagina di risultati con il totale: ``paginate(page=2, per_page=20)``."""
        sql, params = self._page_sql(page, per_page)
        items = self._rows(self._db.fetch_all(sql, params))
        return Page(items=items, total=self.count(), page=page, per_page=per_page)

    def chunk(self, size: int) -> Iterator[list[T]]:
        """Le righe a blocchi di ``size``, senza caricarle tutte in memoria. Vuole un :meth:`order_by`."""
        _count(size, "chunk", 1)
        index = 0
        while True:
            sql, params = self._chunk_sql(size, index)
            rows = self._rows(self._db.fetch_all(sql, params))
            if rows:
                yield rows
            if len(rows) < size:
                return
            index += 1

    # -- scrivere -----------------------------------------------------------------------

    def insert(self, rows: Row | Sequence[Row]) -> int:
        """Inserisce una riga o una lista di righe (con le stesse colonne) e restituisce quante."""
        sql, params, count = self._finish_insert(rows)
        if count:
            self._db.execute(sql, params)
        return count

    def insert_get_id(self, row: Row, key: str = "id") -> Any:
        """Inserisce una riga e restituisce il suo ``id`` (``INSERT ... RETURNING``)."""
        sql, params = self._insert_get_id_sql(row, key)
        return self._db.fetch_value(sql, params)

    def update(self, values: dict[str, Any]) -> int:
        """Aggiorna le righe del ``where`` e restituisce quante. Senza ``where`` è un errore."""
        sql, params = self._update_sql(values)
        return int(self._db.execute(sql, params).rowcount)

    def increment(self, column: str, amount: float = 1, extra: dict[str, Any] | None = None) -> int:
        """Aumenta una colonna (``views = views + 1``), aggiornando insieme le colonne di ``extra``."""
        sql, params = self._increment_sql(column, amount, extra)
        return int(self._db.execute(sql, params).rowcount)

    def decrement(self, column: str, amount: float = 1, extra: dict[str, Any] | None = None) -> int:
        return self.increment(column, -amount, extra)

    def delete(self) -> int:
        """Elimina le righe del ``where`` e restituisce quante. Senza ``where`` è un errore."""
        sql, params = self._delete_sql()
        return int(self._db.execute(sql, params).rowcount)

    def truncate(self) -> None:
        """Svuota la tabella (``DELETE FROM``: funziona dentro le transazioni, su ogni database)."""
        self._db.execute(self._truncate_sql())


class AsyncQuery[T](BaseQuery[T]):
    """Una query su una tabella, da :meth:`AsyncConnection.table`: come :class:`Query`, con ``await``.

    ::

        users = await db.table("users").where("active", True).get()
        async for rows in db.table("events").order_by("id").chunk(1000): ...
    """

    def __init__(self, db: AsyncConnection, table: str, factory: Callable[[Row], T] | None = None) -> None:
        super().__init__(table, db.placeholder, factory)
        self._db = db

    def into[U](self, cls: Callable[..., U]) -> AsyncQuery[U]:
        """Come :meth:`Query.into`."""
        return cast(AsyncQuery[U], self._into(cls))

    async def get(self) -> list[T]:
        sql, params = self.to_sql()
        return self._rows(await self._db.fetch_all(sql, params))

    async def first(self) -> T | None:
        sql, params = self._first_sql()
        return self._row(await self._db.fetch_one(sql, params))

    async def find(self, id: Any, key: str = "id") -> T | None:
        return await self.clone().where(key, id).first()

    async def value(self, column: ColumnRef) -> Any:
        sql, params = self._value_query(column).limit(1).to_sql()
        return await self._db.fetch_value(sql, params)

    async def pluck(self, column: ColumnRef) -> list[Any]:
        sql, params = self._value_query(column).to_sql()
        cursor = await self._db.execute(sql, params)
        return [row[0] for row in await cursor.fetchall()]

    async def exists(self) -> bool:
        sql, params = self._exists_sql()
        return await self._db.fetch_one(sql, params) is not None

    async def count(self, column: ColumnRef = "*") -> int:
        sql, params = self._aggregate_sql("count", column)
        return int(await self._db.fetch_value(sql, params) or 0)

    async def sum(self, column: ColumnRef) -> Any:
        return await self._db.fetch_value(*self._aggregate_sql("sum", column))

    async def avg(self, column: ColumnRef) -> Any:
        return await self._db.fetch_value(*self._aggregate_sql("avg", column))

    async def min(self, column: ColumnRef) -> Any:
        return await self._db.fetch_value(*self._aggregate_sql("min", column))

    async def max(self, column: ColumnRef) -> Any:
        return await self._db.fetch_value(*self._aggregate_sql("max", column))

    async def paginate(self, page: int = 1, per_page: int = 15) -> Page[T]:
        sql, params = self._page_sql(page, per_page)
        items = self._rows(await self._db.fetch_all(sql, params))
        return Page(items=items, total=await self.count(), page=page, per_page=per_page)

    async def chunk(self, size: int) -> AsyncIterator[list[T]]:
        _count(size, "chunk", 1)
        index = 0
        while True:
            sql, params = self._chunk_sql(size, index)
            rows = self._rows(await self._db.fetch_all(sql, params))
            if rows:
                yield rows
            if len(rows) < size:
                return
            index += 1

    async def insert(self, rows: Row | Sequence[Row]) -> int:
        sql, params, count = self._finish_insert(rows)
        if count:
            await self._db.execute(sql, params)
        return count

    async def insert_get_id(self, row: Row, key: str = "id") -> Any:
        sql, params = self._insert_get_id_sql(row, key)
        return await self._db.fetch_value(sql, params)

    async def update(self, values: dict[str, Any]) -> int:
        sql, params = self._update_sql(values)
        return int((await self._db.execute(sql, params)).rowcount)

    async def increment(self, column: str, amount: float = 1, extra: dict[str, Any] | None = None) -> int:
        sql, params = self._increment_sql(column, amount, extra)
        return int((await self._db.execute(sql, params)).rowcount)

    async def decrement(self, column: str, amount: float = 1, extra: dict[str, Any] | None = None) -> int:
        return await self.increment(column, -amount, extra)

    async def delete(self) -> int:
        sql, params = self._delete_sql()
        return int((await self._db.execute(sql, params)).rowcount)

    async def truncate(self) -> None:
        await self._db.execute(self._truncate_sql())
