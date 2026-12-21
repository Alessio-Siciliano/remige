"""The ``remige db:export`` and ``remige db:import`` commands: file, screen, options, production."""

from __future__ import annotations

import re
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

from remige import Application, Config, DatabaseProvider, DataTransferError, MigrationError
from remige.modules.database import Connection, Database

from .conftest import create_tables, fill


def _app(tmp_path: Path, name: str = "test.db", **other: str) -> Application:
    values = {
        "DATABASE_URL": f"sqlite:///{tmp_path / name}",
        "IMPORTS_PATH": str(tmp_path / "import"),
        "EXPORTS_PATH": str(tmp_path / "export"),
        **other,
    }
    config = Config(values)
    return Application(providers=[DatabaseProvider], config=config)


@pytest.fixture
def app(tmp_path: Path) -> Application:
    """An application on an SQLite file with teams, users and migrations."""
    app = _app(tmp_path)
    db = app.resolve(Database).connect()
    create_tables(db)
    fill(db)
    db.close()
    return app


def _count(app: Application, table: str) -> int:
    with app.scope():
        return int(app.resolve(Connection).fetch_value(f'SELECT count(*) FROM "{table}"'))


def test_export_to_the_screen(app: Application, capsys: pytest.CaptureFixture[str]) -> None:
    assert app.console.run(["db:export", "-"]) == 0
    output = capsys.readouterr().out
    assert output.startswith("-- remige: dialect=sqlite\n")
    assert 'CREATE TABLE "users"' in output
    assert 'INSERT INTO "users"' in output


def test_export_to_a_file_and_import(
    app: Application, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file = tmp_path / "backup" / "today" / "dump.sql"  # the folders are created
    assert app.console.run(["db:export", str(file)]) == 0
    assert capsys.readouterr().err == f"Exported: {file}\n"
    assert file.read_text(encoding="utf-8").startswith("-- remige: dialect=sqlite\n")
    assert not file.with_name("dump.sql.tmp").exists()

    other = _app(tmp_path, "other.db")
    assert other.console.run(["db:import", str(file)]) == 0
    assert capsys.readouterr().out.startswith(f"Imported: {file} (")
    assert _count(other, "users") == 3
    assert _count(other, "migrations") == 1


def test_export_without_a_name_goes_to_the_exports_folder(
    app: Application, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert app.console.run(["db:export"]) == 0
    (file,) = (tmp_path / "export").glob("export_*.sql")  # the folder is created
    assert re.fullmatch(r"export_\d{4}_\d{2}_\d{2}_\d{6}\.sql", file.name)
    assert capsys.readouterr().err == f"Exported: {file}\n"
    assert file.read_text(encoding="utf-8").startswith("-- remige: dialect=sqlite\n")
    assert not (tmp_path / "import").exists()  # the two folders don't get mixed up


def test_export_goes_to_one_folder_and_import_reads_from_the_other(
    app: Application, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert app.console.run(["db:export", "backup.sql", "--schema-only"]) == 0
    exported = tmp_path / "export" / "backup.sql"
    assert capsys.readouterr().err == f"Exported: {exported}\n"

    other = _app(tmp_path, "other.db")
    assert other.console.run(["db:import", "backup.sql"]) == 1  # it isn't among the imports
    assert (
        capsys.readouterr().err == f"Error: The file '{tmp_path / 'import' / 'backup.sql'}' doesn't exist.\n"
    )

    (tmp_path / "import").mkdir()
    shutil.copy(exported, tmp_path / "import" / "backup.sql")
    assert other.console.run(["db:import", "backup.sql"]) == 0
    assert f"Imported: {tmp_path / 'import' / 'backup.sql'} (" in capsys.readouterr().out


def test_import_without_a_name_runs_the_whole_imports_folder(
    app: Application, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / "import"
    assert app.console.run(["db:import"]) == 1
    assert capsys.readouterr().err == f"Error: The folder '{folder}' doesn't exist.\n"

    folder.mkdir()
    (folder / "001_teams.sql").write_text("INSERT INTO teams (name) VALUES ('Green');\n")
    (folder / "002_users.sql").write_text("INSERT INTO users (name, points, team_id) VALUES ('Ivo', 1, 3);\n")
    (folder / "readme.txt").write_text("not SQL")
    (folder / "old").mkdir()  # a subfolder is imported only when asked for
    (folder / "old" / "001.sql").write_text("INSERT INTO teams (name) VALUES ('Old');\n")
    assert app.console.run(["db:import"]) == 0
    assert capsys.readouterr().out == f"Imported: {folder} (2 files, 2 statements)\n"
    assert _count(app, "teams") == 3  # Green (id 3) before Ivo, who refers to it
    assert _count(app, "users") == 4


def test_import_of_a_file_that_isnt_sql(
    app: Application, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "import").mkdir()
    (tmp_path / "import" / "data.txt").write_text("SELECT 1;")
    assert app.console.run(["db:import", "data.txt"]) == 1
    assert "isn't a .sql file" in capsys.readouterr().err


def test_a_path_with_a_folder_is_taken_as_it_is(
    app: Application, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert app.console.run(["db:export", "./here.sql", "--schema-only"]) == 0
    assert (tmp_path / "here.sql").is_file()
    assert not (tmp_path / "export").exists()


def test_failed_export_leaves_no_file(app: Application, tmp_path: Path) -> None:
    file = tmp_path / "dump.sql"
    with pytest.raises(MigrationError, match="The table 'missing' doesn't exist"):
        app.console.run(["db:export", str(file), "--table", "missing"])
    assert list(tmp_path.glob("dump.sql*")) == []


def test_export_doesnt_replace_a_file(
    app: Application, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file = tmp_path / "dump.sql"
    file.write_text("last week's backup\n", encoding="utf-8")
    with pytest.raises(
        DataTransferError, match="dump.sql' already exists: choose another name, or pass --overwrite"
    ):
        app.console.run(["db:export", str(file)])
    assert file.read_text(encoding="utf-8") == "last week's backup\n"
    assert app.console.run(["db:export", str(file), "--overwrite"]) == 0
    assert file.read_text(encoding="utf-8").startswith("-- remige: dialect=sqlite")
    capsys.readouterr()
    assert app.console.run(["db:export", "folder", "--per-table", "--overwrite"]) == 1
    assert "--overwrite replaces a file; --per-table never replaces a folder" in capsys.readouterr().err


def test_export_unknown_dialect(app: Application, tmp_path: Path) -> None:
    with pytest.raises(MigrationError, match="no dialect for the database 'mysql'"):
        app.console.run(["db:export", str(tmp_path / "dump.sql"), "--dialect", "mysql"])
    assert not (tmp_path / "dump.sql").exists()


def test_export_options(app: Application, capsys: pytest.CaptureFixture[str]) -> None:
    app.console.run(["db:export", "-", "--dialect", "postgresql", "--table", "teams", "--table", "users"])
    output = capsys.readouterr().out
    assert output.startswith("-- remige: dialect=postgresql\n")
    assert "2 tables." in output
    assert '"migrations"' not in output

    app.console.run(["db:export", "-", "--schema-only"])
    output = capsys.readouterr().out
    assert "CREATE TABLE" in output and "INSERT" not in output

    app.console.run(["db:export", "-", "--data-only"])
    output = capsys.readouterr().out
    assert "CREATE TABLE" not in output and 'INSERT INTO "users"' in output
    assert '"migrations"' not in output  # the migrations table of MIGRATIONS_TABLE

    assert app.console.run(["db:export", "--schema-only", "--data-only"]) == 2  # they exclude each other
    assert "argument --data-only: not allowed with argument --schema-only" in capsys.readouterr().err


def test_import_of_a_file_that_doesnt_exist(
    app: Application, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert app.console.run(["db:import", str(tmp_path / "missing.sql")]) == 1
    assert "doesn't exist" in capsys.readouterr().err


def test_failed_import(app: Application, tmp_path: Path) -> None:
    file = tmp_path / "data.sql"
    file.write_text(
        "INSERT INTO teams (name) VALUES ('Green');\nINSERT INTO missing VALUES (1);\n", encoding="utf-8"
    )
    with pytest.raises(DataTransferError, match=r"data\.sql failed \(statement 2\)"):
        app.console.run(["db:import", str(file)])
    assert _count(app, "teams") == 2  # nothing changed


def test_import_with_dialect(app: Application, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    file = tmp_path / "data.sql"
    file.write_text(
        "-- remige: dialect=postgresql\nINSERT INTO teams (name) VALUES ('Green');\n", encoding="utf-8"
    )
    with pytest.raises(DataTransferError, match="SQL for postgresql"):
        app.console.run(["db:import", str(file)])
    assert app.console.run(["db:import", str(file), "--dialect", "sqlite"]) == 0
    assert capsys.readouterr().out == f"Imported: {file} (1 statement)\n"
    assert _count(app, "teams") == 3


def test_import_in_production_needs_confirmation_or_force(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    app = _app(tmp_path, APP_ENV="production")
    file = tmp_path / "data.sql"
    file.write_text("CREATE TABLE t (a INTEGER);\n", encoding="utf-8")

    monkeypatch.setattr("sys.stdin.isatty", lambda: False)  # without a terminal: it refuses
    assert app.console.run(["db:import", str(file)]) == 1
    assert "--force" in capsys.readouterr().out

    monkeypatch.setattr("sys.stdin.isatty", lambda: True)  # with a terminal: it asks
    monkeypatch.setattr("builtins.input", _answers("n"))
    assert app.console.run(["db:import", str(file)]) == 1
    assert "Command cancelled." in capsys.readouterr().out
    monkeypatch.setattr("builtins.input", _answers("y"))
    assert app.console.run(["db:import", str(file)]) == 0

    file.write_text("CREATE TABLE u (a INTEGER);\n", encoding="utf-8")
    monkeypatch.setattr("builtins.input", _answers("n"))  # with --force it doesn't ask
    assert app.console.run(["db:import", str(file), "--force"]) == 0
    assert "Imported" in capsys.readouterr().out


def test_export_doesnt_ask_for_confirmation_in_production(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = _app(tmp_path, APP_ENV="production")
    db = app.resolve(Database).connect()
    create_tables(db)
    db.commit()
    db.close()
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert app.console.run(["db:export", "-", "--schema-only"]) == 0


def _answers(answer: str) -> Callable[[str], str]:
    """A fake ``input()`` that always answers ``answer``."""

    def fake_input(question: str) -> str:
        return answer

    return fake_input


def test_export_per_table_and_import_of_the_folder(
    app: Application, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert app.console.run(["db:export", "--per-table"]) == 0
    (folder,) = (tmp_path / "export").glob("export_*")
    assert re.fullmatch(r"export_\d{4}_\d{2}_\d{2}_\d{6}", folder.name)
    assert capsys.readouterr().err == f"Exported: {folder} (4 files)\n"
    assert [p.name for p in sorted(folder.iterdir())] == [
        "001_empty.sql",
        "002_migrations.sql",
        "003_teams.sql",
        "004_users.sql",
    ]

    to_import = tmp_path / "import" / folder.name
    shutil.copytree(folder, to_import)
    other = _app(tmp_path, "other.db")
    assert other.console.run(["db:import", folder.name]) == 0  # a subfolder of the imports
    assert capsys.readouterr().out.startswith(f"Imported: {to_import} (4 files, ")
    assert _count(other, "users") == 3

    third = _app(tmp_path, "third.db")
    assert third.console.run(["db:import", f"{folder.name}/003_teams.sql"]) == 0  # one file only
    assert capsys.readouterr().out.startswith(f"Imported: {to_import / '003_teams.sql'} (")
    assert _count(third, "teams") == 2


def test_export_per_table_with_a_name(
    app: Application, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = [
        "db:export",
        "pg",
        "--per-table",
        "--dialect",
        "postgresql",
        "--table",
        "teams",
        "--table",
        "users",
    ]
    assert app.console.run(argv) == 0
    folder = tmp_path / "export" / "pg"
    assert capsys.readouterr().err == f"Exported: {folder} (3 files)\n"
    assert (folder / "003_foreign_keys.sql").is_file()
    with pytest.raises(DataTransferError, match="already exists"):  # it doesn't overwrite
        app.console.run(argv)


def test_export_per_table_of_a_single_table(
    app: Application, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert app.console.run(["db:export", "one", "--per-table", "--table", "teams"]) == 0
    assert capsys.readouterr().err == f"Exported: {tmp_path / 'export' / 'one'} (1 file)\n"


def test_export_per_table_doesnt_go_to_the_screen(
    app: Application, capsys: pytest.CaptureFixture[str]
) -> None:
    assert app.console.run(["db:export", "-", "--per-table"]) == 1
    assert (
        capsys.readouterr().err
        == "Error: --per-table writes a folder, so it can't be used with - (the screen).\n"
    )


def test_import_of_an_empty_folder(
    app: Application, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "import" / "empty").mkdir(parents=True)
    assert app.console.run(["db:import", "empty"]) == 1
    assert "No .sql files in the folder" in capsys.readouterr().err
