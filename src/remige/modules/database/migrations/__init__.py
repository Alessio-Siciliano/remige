"""Migrazioni: le modifiche allo schema del database, versionate come il codice.

Ogni migrazione è un file in ``database/migrations/`` (impostazione ``MIGRATIONS_PATH``)
con una sottoclasse di :class:`Migration`::

    # database/migrations/2026_12_10_153000_crea_utenti.py
    class CreaUtenti(Migration):
        def up(self, db: Connection) -> None:
            db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL)")

        def down(self, db: Connection) -> None:
            db.execute("DROP TABLE users")

Il nome del file inizia con data e ora, quindi l'ordine alfabetico è l'ordine di
esecuzione. Le migrazioni eseguite sono registrate nella tabella ``migrations``
(impostazione ``MIGRATIONS_TABLE``), insieme al *batch*: tutte quelle eseguite da uno
stesso ``migrate`` formano un batch, e ``rollback`` annulla l'ultimo batch. Guida
completa: ``docs/migrazioni.md``.

Ogni migrazione gira in una transazione: se fallisce, le sue modifiche sono annullate
e quelle successive non partono. Su SQLite e PostgreSQL questo vale anche per
``CREATE``/``ALTER TABLE``; su MySQL no (le modifiche allo schema non sono transazionali).

Il pacchetto è diviso in:

- ``migration``: :class:`Migration`, la classe base di ogni file, e :class:`MigrationStatus`;
- ``migrator``: :class:`Migrator`, che le esegue, le annulla e ne crea di nuove;
- ``stubs``: i modelli dei nuovi file, precompilati dal nome;
- ``schema``: il file dello schema (``schema:dump``), caricato da ``migrate`` su un database vuoto;
- ``commands``: i comandi ``migrate``, ``make:migration``, ...
"""

from __future__ import annotations

from .commands import (
    MIGRATION_COMMANDS,
    MakeMigrationCommand,
    MigrateCommand,
    MigrateFreshCommand,
    MigrateRefreshCommand,
    MigrateResetCommand,
    MigrateRollbackCommand,
    MigrateStatusCommand,
    MigrationCommand,
    SchemaDumpCommand,
)
from .migration import Migration, MigrationStatus
from .migrator import Migrator

__all__ = [
    "Migration",
    "MigrationStatus",
    "Migrator",
    "MIGRATION_COMMANDS",
    "MakeMigrationCommand",
    "MigrateCommand",
    "MigrateStatusCommand",
    "MigrateRollbackCommand",
    "MigrateResetCommand",
    "MigrateRefreshCommand",
    "MigrateFreshCommand",
    "MigrationCommand",
    "SchemaDumpCommand",
]
