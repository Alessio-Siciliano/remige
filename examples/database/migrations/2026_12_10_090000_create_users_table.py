"""Migrazione: crea la tabella degli utenti."""

from remige.modules.database import Connection, Migration


class CreateUsersTable(Migration):
    def up(self, db: Connection) -> None:
        db.execute("""
            CREATE TABLE users (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL
            )
        """)

    def down(self, db: Connection) -> None:
        db.execute("DROP TABLE users")
