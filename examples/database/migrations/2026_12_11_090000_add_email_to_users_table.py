"""Migrazione: aggiunge l'email agli utenti (una modifica successiva allo schema)."""

from remige.modules.database import Connection, Migration


class AddEmailToUsersTable(Migration):
    def up(self, db: Connection) -> None:
        db.execute("ALTER TABLE users ADD COLUMN email TEXT")

    def down(self, db: Connection) -> None:
        db.execute("ALTER TABLE users DROP COLUMN email")
