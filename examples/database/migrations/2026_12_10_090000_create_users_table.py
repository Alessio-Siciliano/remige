"""Migrazione: crea la tabella degli utenti."""

from remige.modules.database import Connection, Migration


class CreateUsersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("users") as table:
            table.id()
            table.string("name")

    def down(self, db: Connection) -> None:
        with self.schema.table("users") as table:
            table.drop_if_exists()
