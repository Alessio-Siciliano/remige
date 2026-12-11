"""Lo :class:`Schema`: creare, modificare ed eliminare tabelle dalle migrazioni, in Python.

Ogni migrazione lo trova in ``self.schema``::

    def up(self, db: Connection) -> None:
        with self.schema.create("users") as table:
            table.id()
            table.string("email").unique()
            table.timestamps()

    def down(self, db: Connection) -> None:
        with self.schema.table("users") as table:
            table.drop_if_exists()

L'SQL dipende dal database: lo scrive il dialetto registrato per lo schema dell'URL
(``sqlite``, ``postgresql``). Per un altro database si registra la sua con
:meth:`Schema.register_dialect`.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import ClassVar

from ....exceptions import MigrationError
from ..connection import Connection
from .dialects import Dialect, PostgresDialect, SQLiteDialect
from .inspection import TableInfo
from .table import Table


class Schema:
    """Lo schema builder di una connessione.

    Args:
        db: la connessione su cui eseguire le modifiche.
        scheme: lo schema dell'URL del database (``sqlite``, ``postgresql``, ...).
        reader: da dove leggere la struttura attuale; di default ``db``.
    """

    #: il dialetto di ogni database, per schema dell'URL.
    dialects: ClassVar[dict[str, type[Dialect]]] = {
        "sqlite": SQLiteDialect,
        "postgresql": PostgresDialect,
        "postgres": PostgresDialect,
    }

    def __init__(self, db: Connection, scheme: str, reader: Connection | None = None) -> None:
        self.db = db
        self.scheme = scheme
        self.reader = reader or db

    @classmethod
    def register_dialect(cls, scheme: str, dialect: type[Dialect]) -> None:
        """Registra il dialetto per un database, es. ``Schema.register_dialect("mysql", MySqlDialect)``."""
        cls.dialects[scheme] = dialect

    @classmethod
    def dialect_class(cls, scheme: str) -> type[Dialect]:
        """Il dialetto registrato per ``scheme`` (``sqlite``, ``postgresql``, ``postgres``, ...)."""
        try:
            return cls.dialects[scheme]
        except KeyError:
            raise MigrationError(
                f"Lo schema builder non ha un dialetto per il database '{scheme}' "
                f"(disponibili: {', '.join(sorted(cls.dialects))}): registralo con "
                "Schema.register_dialect(...), o scrivi l'SQL con db.execute(...)."
            ) from None

    @classmethod
    def same_database(cls, a: str, b: str) -> bool:
        """``True`` se i due schemi usano lo stesso dialetto (``postgres`` e ``postgresql``)."""
        return a == b or (a in cls.dialects and cls.dialects.get(a) is cls.dialects.get(b))

    @classmethod
    def database_name(cls, scheme: str) -> str:
        """Il nome del database nei file SQL: ``sqlite``, ``postgresql`` (anche per ``postgres``)."""
        dialect = cls.dialects.get(scheme)
        return dialect.name if dialect is not None and dialect.name else scheme

    @property
    def dialect(self) -> Dialect:
        return self.dialect_class(self.scheme)(self.db, self.reader)

    # -- schema:dump ---------------------------------------------------------

    def dump(self, url: str, migrations_table: str, ran: dict[str, int]) -> str:
        """Il file di ``schema:dump``: lo schema e le righe della tabella delle migrazioni.

        Su un database vuoto ``migrate`` carica prima questo file (:meth:`load`), poi esegue
        solo le migrazioni successive. Lo schema lo scrive il dialetto (:meth:`Dialect.dump_schema`).
        """
        dialect = self._dump_dialect("schema:dump non è supportato")
        when = f"{datetime.now():%Y-%m-%d %H:%M}"
        header = f"-- Schema {self.database_name(self.scheme)} generato da `remige schema:dump` il {when}.\n"
        body = dialect.dump_schema(url)
        target = dialect.schema_table(migrations_table)
        inserts = "".join(
            f"INSERT INTO {target} (migration, batch) VALUES ('{name}', {batch});\n"
            for name, batch in ran.items()
        )
        return header + "\n" + body.rstrip() + "\n\n" + inserts

    def load(self, url: str, sql: str, file: str) -> None:
        """Esegue il file di ``schema:dump`` in un'unica transazione."""
        self._dump_dialect("Il caricamento dello schema non è supportato").load_schema(url, sql, file)

    def _dump_dialect(self, unsupported: str) -> Dialect:
        if self.scheme not in self.dialects:
            raise MigrationError(f"{unsupported} per il database '{self.scheme}'.")
        return self.dialect

    # -- tabelle -------------------------------------------------------------

    @contextmanager
    def create(self, table: str) -> Iterator[Table]:
        """Crea una tabella: le colonne si definiscono nel blocco ``with``."""
        definition = Table(table, creating=True)
        yield definition
        self.dialect.create(definition)

    @contextmanager
    def table(self, table: str) -> Iterator[Table]:
        """Modifica una tabella esistente: colonne, indici, chiavi, e la tabella stessa
        (``table.rename(...)``, ``table.drop()``). Tutto avviene alla chiusura del blocco."""
        definition = Table(table, creating=False)
        yield definition
        self.dialect.alter(definition)

    # -- lettura -------------------------------------------------------------

    def has_table(self, table: str) -> bool:
        return self.dialect.has_table(table)

    def has_column(self, table: str, column: str) -> bool:
        return self.dialect.has_column(table, column)

    def columns(self, table: str) -> list[str]:
        """I nomi delle colonne, in ordine (lista vuota se la tabella non esiste)."""
        return self.dialect.columns(table)

    def tables(self) -> list[str]:
        """I nomi delle tabelle (su PostgreSQL dello schema corrente), in ordine alfabetico."""
        return self.dialect.tables()

    def inspect(self, table: str) -> TableInfo:
        """La struttura della tabella: colonne, chiavi, indici, vincoli (vedi :class:`TableInfo`)."""
        return self.dialect.inspect(table)

    # -- dati ----------------------------------------------------------------

    def sync_auto_increment(self, *tables: str, column: str = "id") -> None:
        """Riallinea il contatore di ``id()``/``increments()`` dopo aver inserito righe con il loro id.

        Su PostgreSQL il contatore non si accorge degli id scritti a mano: il prossimo
        ``insert`` senza id ripartirebbe da 1 e fallirebbe. Su SQLite non serve e non fa nulla::

            db.insert("stati", [{"id": 1, "nome": "bozza"}, {"id": 2, "nome": "pubblicato"}])
            schema.sync_auto_increment("stati")

        Non legge il database: funziona anche in ``migrate --pretend``.
        """
        dialect = self.dialect
        for table in tables:
            for statement in dialect.sync_auto_increment_sql(table, column):
                self.db.execute(statement)

    # -- tutto il database ---------------------------------------------------

    def drop_all_tables(self) -> list[str]:
        """Elimina tutte le tabelle (e su SQLite le viste; su PostgreSQL con ``CASCADE``).

        Restituisce i nomi delle tabelle eliminate. Lo usa ``migrate:fresh``.
        """
        return self.dialect.drop_all_tables()
