"""La classe base delle migrazioni, il loro stato e la tabella che le registra.

- :class:`Migration`: la classe base di ogni file di migrazione;
- :class:`MigrationStatus`: lo stato di una migrazione (``migrate:status``);
- :class:`MigrationRepository`: la tabella delle migrazioni eseguite (impostazione
  ``MIGRATIONS_TABLE``, default ``migrations``), una riga per migrazione con il suo *batch*.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ....exceptions import MigrationError
from ..connection import Connection
from ..schema import Schema


class Migration:
    """Una modifica allo schema del database, con il modo per annullarla.

    In ``up``/``down`` si scrive l'SQL con ``db.execute(...)`` o si usa lo schema builder,
    :attr:`schema`: ``with self.schema.create("users") as table: ...``.
    """

    _schema: Schema | None = None

    @property
    def schema(self) -> Schema:
        """Lo schema builder, sulla stessa connessione di ``db``. Lo imposta il :class:`Migrator`."""
        if self._schema is None:
            raise MigrationError(
                f"{type(self).__name__}.schema c'è solo quando la migrazione la esegue il Migrator "
                "(remige migrate)."
            )
        return self._schema

    @schema.setter
    def schema(self, schema: Schema) -> None:
        self._schema = schema

    def up(self, db: Connection) -> None:
        """Applica la modifica (es. ``CREATE TABLE``)."""
        raise NotImplementedError(f"{type(self).__name__} deve implementare up().")

    def down(self, db: Connection) -> None:
        """Annulla la modifica di :meth:`up` (es. ``DROP TABLE``)."""
        raise NotImplementedError(f"{type(self).__name__} non sa annullarsi: manca down().")


@dataclass(frozen=True)
class MigrationStatus:
    """Lo stato di una migrazione: eseguita (con il suo batch) o in sospeso."""

    name: str
    batch: int | None

    @property
    def ran(self) -> bool:
        return self.batch is not None


#: il nome della tabella e delle migrazioni finisce nell'SQL: solo lettere, cifre e "_".
NAME = re.compile(r"^[A-Za-z0-9_]+$")


class MigrationRepository:
    """Legge e scrive la tabella delle migrazioni."""

    def __init__(self, db: Connection, scheme: str, table: str) -> None:
        if not NAME.match(table):
            raise MigrationError(f"MIGRATIONS_TABLE '{table}' non valido: solo lettere, cifre e '_'.")
        self.db = db
        self.scheme = scheme
        self.table = table

    def exists(self) -> bool:
        """``True`` se la tabella esiste. Non scrive nulla nel database."""
        if self.scheme in Schema.dialects:
            return Schema(self.db, self.scheme).has_table(self.table)
        query = f"SELECT count(*) FROM information_schema.tables WHERE table_name = '{self.table}'"
        return bool(self.db.fetch_value(query))

    def ran(self) -> dict[str, int]:
        """Le migrazioni eseguite: ``{nome: batch}``, in ordine di esecuzione."""
        if not self.exists():
            return {}
        rows = self.db.fetch_all(f"SELECT migration, batch FROM {self.table} ORDER BY batch, migration")
        return {row["migration"]: row["batch"] for row in rows}

    def create(self) -> None:
        """Crea la tabella, se non c'è."""
        self.db.execute(self.create_sql())
        self.db.commit()

    def create_sql(self) -> str:
        """La ``CREATE TABLE IF NOT EXISTS`` della tabella (anche nei file di ``--pretend --output``)."""
        return (
            f"CREATE TABLE IF NOT EXISTS {self.table} "
            "(migration VARCHAR(255) PRIMARY KEY, batch INTEGER NOT NULL)"
        )

    def log_sql(self, name: str, batch: int) -> str:
        """L'SQL che registra una migrazione eseguita (nella sua stessa transazione)."""
        return f"INSERT INTO {self.table} (migration, batch) VALUES ('{name}', {batch})"

    def delete_sql(self, name: str) -> str:
        """L'SQL che cancella una migrazione annullata."""
        return f"DELETE FROM {self.table} WHERE migration = '{name}'"
