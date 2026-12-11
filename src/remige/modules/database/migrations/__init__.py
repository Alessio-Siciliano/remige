"""Migrazioni: le modifiche allo schema del database, versionate come il codice.

Ogni migrazione è un file in ``database/migrations/`` (impostazione ``MIGRATIONS_PATH``)
con una sottoclasse di :class:`Migration`::

    # database/migrations/2026_12_10_153000_create_users_table.py
    class CreateUsersTable(Migration):
        def up(self, db: Connection) -> None:
            with self.schema.create("users") as table:
                table.id()
                table.string("email").unique()

        def down(self, db: Connection) -> None:
            with self.schema.table("users") as table:
                table.drop_if_exists()

``self.schema`` è lo schema builder (:mod:`remige.modules.database.schema`): scrive l'SQL
giusto per il database. Si può sempre scrivere l'SQL a mano con ``db.execute(...)``.

Il nome del file inizia con data e ora, quindi l'ordine alfabetico è l'ordine di
esecuzione. Le migrazioni eseguite sono registrate nella tabella ``migrations``
(impostazione ``MIGRATIONS_TABLE``), insieme al *batch*: tutte quelle eseguite da uno
stesso ``migrate`` formano un batch, e ``rollback`` annulla l'ultimo batch. Guida
completa: ``docs/it/database/migrations.md``.

Ogni migrazione gira in una transazione: se fallisce, le sue modifiche sono annullate
e quelle successive non partono. Su SQLite e PostgreSQL questo vale anche per
``CREATE``/``ALTER TABLE``; su MySQL no (le modifiche allo schema non sono transazionali).

Il pacchetto è diviso in:

- ``migration``: :class:`Migration`, la classe base di ogni file, :class:`MigrationStatus` e
  :class:`MigrationRepository`, la tabella delle migrazioni eseguite;
- ``migrator``: :class:`Migrator`, che le esegue, le annulla e le mostra;
- ``generator``: i file nuovi: :class:`MigrationCreator` (``make:migration``, dai modelli in
  ``stubs/``) e :class:`MigrationGenerator` (``schema:import``, da tabelle che esistono già).

Lo schema builder è in :mod:`remige.modules.database.schema`, i comandi in
:mod:`remige.modules.database.commands`.
"""

from __future__ import annotations

from .generator import MigrationCreator, MigrationGenerator
from .migration import Migration, MigrationRepository, MigrationStatus
from .migrator import Migrator

__all__ = [
    "Migration",
    "MigrationCreator",
    "MigrationGenerator",
    "MigrationRepository",
    "MigrationStatus",
    "Migrator",
]
