"""Strumenti comuni ai test delle migrazioni: file di prova e un progetto su SQLite."""

from __future__ import annotations

import textwrap
from dataclasses import dataclass
from pathlib import Path

import pytest

from remige import Application
from remige.modules.database import Connection, Migrator


def migrazione(classe: str, up: str, down: str = "pass") -> str:
    """Il sorgente di un file di migrazione."""
    corpo = textwrap.indent(up, " " * 8).lstrip()
    return textwrap.dedent(f"""\
        from remige.modules.database import Connection, Migration


        class {classe}(Migration):
            def up(self, db: Connection) -> None:
                {{corpo}}

            def down(self, db: Connection) -> None:
                {down}
    """).replace("{corpo}", corpo)


CREA_UTENTI = migrazione(
    "CreaUtenti",
    'db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT)")',
    'db.execute("DROP TABLE users")',
)
CREA_ORDINI = migrazione(
    "CreaOrdini",
    'db.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY)")',
    'db.execute("DROP TABLE orders")',
)
AGGIUNGI_EMAIL = migrazione(
    "AggiungiEmail",
    'db.execute("ALTER TABLE users ADD COLUMN email TEXT")',
    'db.execute("ALTER TABLE users DROP COLUMN email")',
)
UTENTI = "2026_01_01_000000_crea_utenti"
EMAIL = "2026_01_02_000000_aggiungi_email"
ORDINI = "2026_01_03_000000_crea_ordini"


@dataclass
class Progetto:
    """Un progetto di prova: l'applicazione, la cartella delle migrazioni e il database."""

    app: Application
    cartella: Path
    tabella: str

    def scrivi(self, nome: str, sorgente: str) -> None:
        self.cartella.mkdir(exist_ok=True)
        (self.cartella / f"{nome}.py").write_text(sorgente, encoding="utf-8")

    def migrator(self) -> Migrator:
        return self.app.resolve(Migrator)

    def tabelle(self) -> list[str]:
        """Le tabelle dell'applicazione (senza quella delle migrazioni)."""
        query = (
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
        with self.app.scope():
            righe = self.app.resolve(Connection).fetch_all(query)
        return [r["name"] for r in righe if r["name"] != self.tabella]

    def esegui(self, capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str]:
        codice = self.app.console.run(list(argv))
        return codice, capsys.readouterr().out
