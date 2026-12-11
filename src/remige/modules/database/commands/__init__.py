"""I comandi del database, aggiunti da :class:`DatabaseProvider`, divisi per area.

- ``migrations``: ``make:migration``, ``migrate``, ``migrate:status``, ``migrate:rollback``,
  ``migrate:reset``, ``migrate:refresh``, ``migrate:fresh``, ``schema:dump``, ``schema:import``;
- ``seeders``: ``db:seed``, ``make:seeder``;
- ``data``: ``db:export``, ``db:import``.
"""

from __future__ import annotations

from ....console import Command
from .data import DATA_COMMANDS, DataCommand, DbExportCommand, DbImportCommand
from .migrations import (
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
    SchemaImportCommand,
)
from .seeders import SEEDER_COMMANDS, MakeSeederCommand, SeedCommand, SeederCommand

#: tutti i comandi del database.
DATABASE_COMMANDS: tuple[type[Command], ...] = (
    *MIGRATION_COMMANDS,
    *SEEDER_COMMANDS,
    *DATA_COMMANDS,
)

__all__ = [
    "DATABASE_COMMANDS",
    "DATA_COMMANDS",
    "MIGRATION_COMMANDS",
    "SEEDER_COMMANDS",
    "DataCommand",
    "DbExportCommand",
    "DbImportCommand",
    "MakeMigrationCommand",
    "MakeSeederCommand",
    "MigrateCommand",
    "MigrateFreshCommand",
    "MigrateRefreshCommand",
    "MigrateResetCommand",
    "MigrateRollbackCommand",
    "MigrateStatusCommand",
    "MigrationCommand",
    "SchemaDumpCommand",
    "SchemaImportCommand",
    "SeedCommand",
    "SeederCommand",
]
