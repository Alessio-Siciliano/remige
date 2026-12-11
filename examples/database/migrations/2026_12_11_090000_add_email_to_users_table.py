"""Migrazione: aggiunge l'email agli utenti (una modifica successiva allo schema)."""

from remige.modules.database import Connection, Migration


class AddEmailToUsersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.table("users") as table:
            table.string("email").nullable().unique()

    def down(self, db: Connection) -> None:
        with self.schema.table("users") as table:
            table.drop_column("email")
