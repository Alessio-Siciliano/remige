"""Gli errori di integrità, uguali con ogni database: un vincolo violato da una riga.

Ogni driver ha le sue eccezioni (``sqlite3.IntegrityError``, gli errori di psycopg, ...):
:class:`Connection` e :class:`AsyncConnection` le traducono in queste, così lo stesso codice
funziona su SQLite e PostgreSQL::

    try:
        db.insert("subscribers", {"email": email})
    except UniqueViolation as exc:
        raise AlreadySubscribed(email) from exc

L'eccezione del driver resta in ``__cause__``. Il messaggio dice tabella e colonne, mai i
valori: quello di PostgreSQL li contiene (``Key (email)=(ada@example.com)``), e un messaggio
d'errore finisce spesso nei log.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

__all__ = ["IntegrityError", "UniqueViolation", "ForeignKeyViolation", "NotNullViolation", "integrity_error"]


class IntegrityError(Exception):
    """Il database ha rifiutato una riga perché viola un vincolo.

    Attributes:
        table: la tabella, se il database la dice.
        columns: le colonne coinvolte, se il database le dice (altrimenti vuota).
        constraint: il nome del vincolo, se il database lo dice (PostgreSQL sempre, SQLite solo
            per un CHECK con un nome).
    """

    #: cosa è successo, per il messaggio
    reason = "vincolo di integrità violato"

    def __init__(
        self, table: str | None = None, columns: Sequence[str] = (), constraint: str | None = None
    ) -> None:
        self.table = table
        self.columns = tuple(columns)
        self.constraint = constraint
        where = ""
        if table and self.columns:
            where = " in " + ", ".join(f"{table}.{column}" for column in self.columns)
        elif table:
            where = f" nella tabella {table}"
        named = f" (vincolo {constraint})" if constraint else ""
        super().__init__(f"{self.reason[:1].upper()}{self.reason[1:]}{where}{named}.")


class UniqueViolation(IntegrityError):
    """Un valore già presente in una colonna unica (o in una chiave primaria)."""

    reason = "valore già presente"


class ForeignKeyViolation(IntegrityError):
    """Una riga che punta a una riga che non esiste (o che è ancora puntata da altre)."""

    reason = "riferimento a una riga che non esiste, o riga ancora usata da altre"


class NotNullViolation(IntegrityError):
    """Una colonna obbligatoria lasciata vuota."""

    reason = "valore obbligatorio mancante"


# I codici SQLSTATE dello standard SQL, classe 23: li usano PostgreSQL e altri database.
_SQLSTATE: dict[str, type[IntegrityError]] = {
    "23505": UniqueViolation,
    "23503": ForeignKeyViolation,
    "23502": NotNullViolation,
}

# I codici estesi di SQLite (``sqlite3.Error.sqlite_errorname``).
_SQLITE: dict[str, type[IntegrityError]] = {
    "SQLITE_CONSTRAINT_UNIQUE": UniqueViolation,
    "SQLITE_CONSTRAINT_PRIMARYKEY": UniqueViolation,
    "SQLITE_CONSTRAINT_FOREIGNKEY": ForeignKeyViolation,
    "SQLITE_CONSTRAINT_NOTNULL": NotNullViolation,
}

# "UNIQUE constraint failed: subscribers.email, subscribers.list" → tabella e colonne; solo la
# forma tabella.colonna: per un CHECK SQLite scrive l'espressione (`length(email) > 3`)
_SQLITE_COLUMNS = re.compile(r"constraint failed: (?P<columns>\w+\.\w+(?:, \w+\.\w+)*)$")
# "CHECK constraint failed: t_stato_check": il nome, se il vincolo ne ha uno
_SQLITE_CHECK = re.compile(r"constraint failed: (?P<constraint>\w+)$")
# il dettaglio di PostgreSQL: 'Key (email, list)=(...) already exists.'
_POSTGRES_KEY = re.compile(r"^Key \((?P<columns>.*?)\)=\(")
_IDENTIFIER = re.compile(r"\w+")


def integrity_error(exc: BaseException) -> IntegrityError | None:
    """L'errore di integrità che corrisponde all'eccezione del driver, o ``None`` se non lo è."""
    sqlite_name = getattr(exc, "sqlite_errorname", None)
    if isinstance(sqlite_name, str):
        return _from_sqlite(exc, sqlite_name)

    sqlstate = getattr(exc, "sqlstate", None) or getattr(exc, "pgcode", None)
    if isinstance(sqlstate, str) and sqlstate.startswith("23"):
        return _from_sqlstate(exc, sqlstate)

    # un altro driver DB-API (PEP 249): le sue eccezioni di integrità si chiamano IntegrityError
    if any(cls.__name__ == "IntegrityError" for cls in type(exc).__mro__):
        return IntegrityError()
    return None


def _from_sqlite(exc: BaseException, name: str) -> IntegrityError | None:
    if not name.startswith("SQLITE_CONSTRAINT"):
        return None
    kind = _SQLITE.get(name, IntegrityError)
    if name == "SQLITE_CONSTRAINT_CHECK":
        check = _SQLITE_CHECK.search(str(exc))
        return kind(constraint=check["constraint"] if check else None)
    match = _SQLITE_COLUMNS.search(str(exc))
    if match is None:
        return kind()
    qualified = [column.partition(".") for column in match["columns"].split(", ")]
    return kind(qualified[0][0], [column for _, _, column in qualified])  # un vincolo, una tabella


def _from_sqlstate(exc: BaseException, sqlstate: str) -> IntegrityError:
    kind = _SQLSTATE.get(sqlstate, IntegrityError)
    diag = getattr(exc, "diag", None)
    table = getattr(diag, "table_name", None)
    constraint = getattr(diag, "constraint_name", None)
    columns: list[str] = []
    column = getattr(diag, "column_name", None)
    if column:
        columns = [column]
    else:
        match = _POSTGRES_KEY.match(getattr(diag, "message_detail", None) or "")
        if match is not None:
            parts = [part.strip().strip('"') for part in match["columns"].split(",")]
            # un indice su un'espressione (`lower(email)`) non ha nomi di colonna: meglio
            # nessuna colonna che una sbagliata
            if all(_IDENTIFIER.fullmatch(part) for part in parts):
                columns = parts
    return kind(table, columns, constraint)
