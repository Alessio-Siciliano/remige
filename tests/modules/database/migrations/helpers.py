"""Shared tools for the migration tests: test files and a project on SQLite."""

from __future__ import annotations

import textwrap
from dataclasses import dataclass
from pathlib import Path

import pytest

from remige import Application
from remige.modules.database import Connection, Migrator


def migration_source(class_name: str, up: str, down: str = "pass") -> str:
    """The source of a migration file."""
    body = textwrap.indent(up, " " * 8).lstrip()
    return textwrap.dedent(f"""\
        from remige.modules.database import Connection, Migration


        class {class_name}(Migration):
            def up(self, db: Connection) -> None:
                {{body}}

            def down(self, db: Connection) -> None:
                {down}
    """).replace("{body}", body)


CREATE_USERS = migration_source(
    "CreateUsers",
    'db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT)")',
    'db.execute("DROP TABLE users")',
)
CREATE_ORDERS = migration_source(
    "CreateOrders",
    'db.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY)")',
    'db.execute("DROP TABLE orders")',
)
ADD_EMAIL = migration_source(
    "AddEmail",
    'db.execute("ALTER TABLE users ADD COLUMN email TEXT")',
    'db.execute("ALTER TABLE users DROP COLUMN email")',
)
USERS = "2026_01_01_000000_create_users"
EMAIL = "2026_01_02_000000_add_email"
ORDERS = "2026_01_03_000000_create_orders"


@dataclass
class Project:
    """A test project: the application, the migrations folder and the database."""

    app: Application
    folder: Path
    table: str

    def write(self, name: str, source: str) -> None:
        self.folder.mkdir(exist_ok=True)
        (self.folder / f"{name}.py").write_text(source, encoding="utf-8")

    def migrator(self) -> Migrator:
        return self.app.resolve(Migrator)

    def tables(self) -> list[str]:
        """The application's tables (without the migrations table)."""
        query = (
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
        with self.app.scope():
            rows = self.app.resolve(Connection).fetch_all(query)
        return [r["name"] for r in rows if r["name"] != self.table]

    def run(self, capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str]:
        code = self.app.console.run(list(argv))
        return code, capsys.readouterr().out
