"""The ``remige db:seed`` and ``remige make:seeder`` commands."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import cast

import pytest

from remige import Application, Config, DatabaseProvider
from remige.modules.database import Connection
from remige.modules.database.commands.seeders import SeederCommand

from .conftest import Project
from .test_runner import USERS


def run(project: Project, capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str]:
    code = project.app.console.run(list(argv))
    return code, capsys.readouterr().out


def test_make_seeder_and_db_seed(project: Project, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(project, capsys, "make:seeder", "DatabaseSeeder")[1].startswith("Created: ")
    assert run(project, capsys, "db:seed") == (0, "Seeded: DatabaseSeeder\n")
    project.write("users_seeder.py", USERS)
    assert run(project, capsys, "db:seed", "--class", "UsersSeeder") == (0, "Seeded: UsersSeeder\n")
    assert project.users() == ["Ada"]


def test_path_option(project: Project, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    other = tmp_path / "other_seeders"
    assert "other_seeders" in run(project, capsys, "make:seeder", "DatabaseSeeder", "--path", str(other))[1]
    assert run(project, capsys, "db:seed", "--path", str(other))[0] == 0


def test_in_production_needs_confirmation_or_force(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "seeders"
    folder.mkdir()
    (folder / "empty.py").write_text(
        "from remige.modules.database import Seeder\n\n"
        "class EmptySeeder(Seeder):\n    def run(self) -> None: ...\n"
    )
    config = Config(
        {"DATABASE_URL": "sqlite:///:memory:", "SEEDERS_PATH": str(folder), "APP_ENV": "production"}
    )
    app = Application(providers=[DatabaseProvider], config=config)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)  # an automated deploy: no terminal
    assert app.console.run(["db:seed", "--class", "EmptySeeder"]) == 1
    assert "--force" in capsys.readouterr().out
    assert app.console.run(["db:seed", "--class", "EmptySeeder", "--force"]) == 0


def test_the_command_base_must_be_extended() -> None:
    with pytest.raises(NotImplementedError):
        SeederCommand.run(cast(SeederCommand, object()), argparse.Namespace())


def test_make_seeder_from_table(project: Project, capsys: pytest.CaptureFixture[str]) -> None:
    with project.app.scope():
        db = project.app.resolve(Connection)
        db.execute("CREATE TABLE roles (code TEXT PRIMARY KEY)")
        db.execute("INSERT INTO users (id, name) VALUES (1, 'Ada')")
        db.execute("INSERT INTO roles (code) VALUES ('admin')")
        db.commit()
    argv = ["make:seeder", "BaseSeeder", "--from-table", "users", "--from-table", "roles"]
    code, output = run(project, capsys, *argv)
    file = project.folder / "base_seeder.py"
    assert (code, output) == (0, f"Created: {file}\n")
    content = file.read_text()
    assert '{"code": "admin"}' in content
    assert '{"id": 1, "name": "Ada"}' in content
    assert content.index('"roles"') < content.index('"users"')

    with project.app.scope():
        db = project.app.resolve(Connection)
        db.execute("DELETE FROM users")
        db.execute("DELETE FROM roles")
        db.commit()
    assert run(project, capsys, "db:seed", "--class", "BaseSeeder") == (0, "Seeded: BaseSeeder\n")
    assert project.users() == ["Ada"]
