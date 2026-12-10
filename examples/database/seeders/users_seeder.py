"""Seeder: alcuni utenti di prova."""

from remige.modules.database import Connection, Seeder

UTENTI = [("Ada", "ada@example.com"), ("Alan", "alan@example.com"), ("Grace", "grace@example.com")]


class UsersSeeder(Seeder):
    def __init__(self, db: Connection) -> None:
        self.db = db

    def run(self) -> None:
        for nome, email in UTENTI:
            self.db.execute("INSERT INTO users (name, email) VALUES (?, ?)", (nome, email))
