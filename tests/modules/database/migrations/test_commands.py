"""The ``remige migrate``, ``migrate:rollback``, ... commands: output, ``--path``, production confirmation."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from remige import Application, Config, DatabaseProvider
from remige.modules.database import Connection
from remige.modules.database.commands.migrations import MigrationCommand

from .helpers import CREATE_ORDERS, CREATE_USERS, USERS, Project, migration_source


def test_commands(project: Project, capsys: pytest.CaptureFixture[str]) -> None:
    assert project.run(capsys, "migrate") == (0, "Nothing to migrate.\n")
    assert "No migrations in" in project.run(capsys, "migrate:status")[1]

    code, output = project.run(capsys, "make:migration", "create_orders")
    assert code == 0
    assert "create_orders.py" in output
    next(project.folder.glob("*_create_orders.py")).write_text(CREATE_ORDERS, encoding="utf-8")

    assert "Migrated:" in project.run(capsys, "migrate", "--step")[1]
    assert "batch 1" in project.run(capsys, "migrate:status")[1]
    assert "Rolled back:" in project.run(capsys, "migrate:rollback", "--step", "1")[1]
    assert "pending" in project.run(capsys, "migrate:status")[1]
    assert project.run(capsys, "migrate:rollback")[1] == "Nothing to roll back.\n"
    project.run(capsys, "migrate")
    output = project.run(capsys, "migrate:refresh")[1]
    assert "Rolled back:" in output and "Migrated:" in output
    assert "Tables dropped:" in project.run(capsys, "migrate:fresh")[1]
    assert "Rolled back:" in project.run(capsys, "migrate:reset")[1]
    assert project.run(capsys, "migrate:reset")[1] == "Nothing to roll back.\n"
    assert project.tables() == []


def test_path_option(project: Project, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    other = tmp_path / "other"
    other.mkdir()
    (other / f"{USERS}.py").write_text(CREATE_USERS, encoding="utf-8")
    assert "Migrated:" in project.run(capsys, "migrate", "--path", str(other))[1]
    assert "Created:" in project.run(capsys, "make:migration", "create_orders", "--path", str(other))[1]
    assert len(list(other.glob("*.py"))) == 2


def test_in_production_needs_confirmation_or_force(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    config = Config(
        {
            "DATABASE_URL": f"sqlite:///{tmp_path / 'x.db'}",
            "MIGRATIONS_PATH": str(tmp_path),
            "APP_ENV": "production",
        }
    )
    app = Application(providers=[DatabaseProvider], config=config)

    monkeypatch.setattr("sys.stdin.isatty", lambda: False)  # no terminal: refuses
    assert app.console.run(["migrate"]) == 1
    assert "--force" in capsys.readouterr().out

    monkeypatch.setattr("sys.stdin.isatty", lambda: True)  # with a terminal: asks
    monkeypatch.setattr("builtins.input", _answers("n"))
    assert app.console.run(["migrate"]) == 1
    monkeypatch.setattr("builtins.input", _answers("y"))
    assert app.console.run(["migrate"]) == 0

    assert app.console.run(["migrate:reset", "--force"]) == 0
    assert app.console.run(["migrate:status"]) == 0  # changes nothing: no confirmation


def _answers(answer: str) -> Callable[[str], str]:
    """A fake ``input()`` that always answers ``answer``."""

    def fake_input(question: str) -> str:
        return answer

    return fake_input


def test_the_command_base_must_be_extended() -> None:
    with pytest.raises(NotImplementedError):
        MigrationCommand.run(cast(MigrationCommand, object()), argparse.Namespace())


# -- --pretend, --seed, schema:dump --------------------------------------------------------

DATABASE_SEEDER = """\
from remige.modules.database import Connection, Seeder


class DatabaseSeeder(Seeder):
    def __init__(self, db: Connection) -> None:
        self.db = db

    def run(self) -> None:
        self.db.execute("INSERT INTO users (name) VALUES ('Ada')")
"""


def write_seeder(project: Project) -> None:
    folder = project.folder.parent / "seeders"
    folder.mkdir()
    (folder / "database_seeder.py").write_text(DATABASE_SEEDER, encoding="utf-8")


def count_users(project: Project) -> int:
    with project.app.scope():
        return int(project.app.resolve(Connection).fetch_value("SELECT count(*) FROM users"))


def test_pretend(project: Project, capsys: pytest.CaptureFixture[str]) -> None:
    assert project.run(capsys, "migrate", "--pretend") == (0, "Nothing to migrate.\n")
    project.write(USERS, CREATE_USERS)
    assert project.run(capsys, "migrate", "--pretend") == (
        0,
        f"{USERS}\n  CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT)\n",
    )
    assert project.tables() == []
    project.run(capsys, "migrate")
    assert project.run(capsys, "migrate:rollback", "--pretend")[1] == f"{USERS}\n  DROP TABLE users\n"
    assert project.tables() == ["users"]
    project.write("2026_01_09_000000_empty", migration_source("Empty", "pass"))
    assert "-- no queries" in project.run(capsys, "migrate", "--pretend")[1]


def test_pretend_in_production_asks_no_confirmation(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    config = Config(
        {
            "DATABASE_URL": f"sqlite:///{tmp_path / 'x.db'}",
            "MIGRATIONS_PATH": str(tmp_path),
            "APP_ENV": "production",
        }
    )
    app = Application(providers=[DatabaseProvider], config=config)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert app.console.run(["migrate", "--pretend"]) == 0
    assert app.console.run(["migrate:rollback", "--pretend"]) == 0


def test_seed_after_the_migrations(project: Project, capsys: pytest.CaptureFixture[str]) -> None:
    project.write(USERS, CREATE_USERS)
    write_seeder(project)
    output = project.run(capsys, "migrate", "--seed")[1]
    assert "Seeded: DatabaseSeeder" in output
    assert count_users(project) == 1
    project.run(capsys, "migrate:refresh", "--seed")
    assert count_users(project) == 1  # table created again and filled again
    project.run(capsys, "migrate:fresh", "--seed")
    assert count_users(project) == 1
    project.run(capsys, "migrate:fresh")
    assert count_users(project) == 0


def test_schema_dump(project: Project, capsys: pytest.CaptureFixture[str]) -> None:
    project.write(USERS, CREATE_USERS)
    project.run(capsys, "migrate")
    output = project.run(capsys, "schema:dump")[1]
    assert output.startswith("Schema saved: ") and "Deleted" not in output
    assert project.run(capsys, "schema:dump", "--prune")[1].endswith(f"Deleted: {USERS}\n")
    assert "No migrations deleted." in project.run(capsys, "schema:dump", "--prune")[1]
    assert "Schema loaded:" in project.run(capsys, "migrate:fresh")[1]
    with project.app.scope():  # an empty database: `migrate` loads the schema
        db = project.app.resolve(Connection)
        db.execute("DROP TABLE users")
        db.execute("DROP TABLE migrations")
        db.commit()
    assert "Schema loaded:" in project.run(capsys, "migrate")[1]


def test_pretend_output(project: Project, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project.write(USERS, CREATE_USERS)
    file = tmp_path / "export" / "install.sql"  # a relative path goes in EXPORTS_PATH
    assert project.run(capsys, "migrate", "--pretend", "--output", "install.sql") == (
        0,
        f"SQL written: {file}\n",
    )
    assert file.read_text().startswith("-- remige: dialect=sqlite\n")
    assert project.tables() == []

    pg = tmp_path / "pg.sql"
    argv = ["migrate", "--pretend", "--output", str(pg), "--dialect", "postgresql"]
    assert project.run(capsys, *argv)[0] == 0
    assert pg.read_text().startswith("-- remige: dialect=postgresql\n")
    # --dialect without --output: on screen only
    output = project.run(capsys, "migrate", "--pretend", "--dialect", "postgresql")[1]
    assert output == f"{USERS}\n  CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT)\n"

    project.run(capsys, "migrate")
    rollback_file = tmp_path / "rollback.sql"
    assert project.run(capsys, "migrate:rollback", "--pretend", "--output", str(rollback_file))[0] == 0
    assert f"DELETE FROM migrations WHERE migration = '{USERS}';" in rollback_file.read_text()
    assert project.tables() == ["users"]


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["migrate", "--output", "x.sql"], "Error: --output and --dialect only work with --pretend.\n"),
        (["migrate", "--dialect", "postgresql"], "Error: --output and --dialect only work with --pretend.\n"),
        (["migrate:rollback", "--output", "x.sql"], "Error: --output only works with --pretend.\n"),
    ],
)
def test_output_without_pretend(
    project: Project, capsys: pytest.CaptureFixture[str], argv: list[str], message: str
) -> None:
    project.write(USERS, CREATE_USERS)
    assert project.run(capsys, *argv) == (1, message)
    assert project.tables() == []
    assert not (project.folder.parent / "x.sql").exists()


def test_schema_import(project: Project, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with project.app.scope():
        db = project.app.resolve(Connection)
        db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT)")
        db.execute("CREATE TABLE tags (id INTEGER PRIMARY KEY AUTOINCREMENT)")
        db.commit()
    code, output = project.run(
        capsys, "schema:import", "--table", "users", "--table", "tags", "--name", "blog"
    )
    assert code == 0
    lines = output.splitlines()
    assert lines[0].startswith(f"Created: {project.folder}/") and lines[0].endswith(
        "_blog.py (tables: tags, users)"
    )
    assert lines[1] == "Recorded as already run: the tables are already there."
    assert project.run(capsys, "migrate") == (0, "Nothing to migrate.\n")

    file = tmp_path / "import" / "legacy.sql"
    file.parent.mkdir()
    file.write_text("CREATE TABLE orders (id INTEGER PRIMARY KEY AUTOINCREMENT);\n")
    # a relative path is looked up in IMPORTS_PATH
    code, output = project.run(capsys, "schema:import", "--file", "legacy.sql", "--dialect", "sqlite")
    assert code == 0
    assert output.endswith("_import_schema.py (tables: orders)\n")
    assert "Recorded" not in output
    assert "Migrated:" in project.run(capsys, "migrate")[1]
    assert project.tables() == ["orders", "tags", "users"]


def test_schema_import_with_wrong_options(
    project: Project, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert project.run(capsys, "schema:import", "--dialect", "sqlite") == (
        1,
        "Error: --dialect only works with --file.\n",
    )
    missing = tmp_path / "missing.sql"
    assert project.run(capsys, "schema:import", "--file", str(missing)) == (
        1,
        f"Error: The file '{missing}' doesn't exist.\n",
    )
    assert not project.folder.exists()
