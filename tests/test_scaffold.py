"""``remige new``: the project it creates, the rules on the name and the folder, a project that works."""

from __future__ import annotations

import os
import re
import stat
import subprocess
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path

import pytest

from remige import Application, Command, __version__
from remige.console import main
from remige.scaffold import FASTAPI_FILES, FILES, create_project, title_of

BASE_FILES = [
    ".env",
    ".env.example",
    ".gitignore",
    "README.md",
    "app/__init__.py",
    "bootstrap/__init__.py",
    "bootstrap/app.py",
    "providers/__init__.py",
    "providers/app_provider.py",
    "pyproject.toml",
    "tests/__init__.py",
    "tests/conftest.py",
    "tests/test_app.py",
]


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """An empty folder as the current folder; the modules imported from there are forgotten afterwards."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("REMIGE_APP", raising=False)
    monkeypatch.setattr(sys, "path", list(sys.path))
    before = set(sys.modules)
    yield tmp_path
    for name in set(sys.modules) - before:
        if name.split(".")[0] in ("app", "main", "bootstrap", "providers"):
            del sys.modules[name]


def files_in(folder: Path) -> list[str]:
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


def test_creates_the_project(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["new", "shop"]) == 0
    assert files_in(folder / "shop") == BASE_FILES == sorted(FILES)
    assert capsys.readouterr().out == (
        "Created the project in shop/: 13 files.\n"
        "\n"
        "Next:\n"
        "  cd shop\n"
        "  python -m venv .venv\n"
        "  source .venv/bin/activate        # on Windows: .venv\\Scripts\\activate\n"
        '  pip install -e ".[dev]"\n'
        "  pytest\n"
    )


def test_the_project_files(folder: Path) -> None:
    create_project(folder / "my-shop", "my-shop")
    project = folder / "my-shop"
    env = (project / ".env").read_text()
    assert "APP_NAME=My shop\n" in env
    assert "DATABASE_URL" not in env  # no module turned on: no database
    key = re.search(r"^APP_KEY=(\S+)$", env, re.MULTILINE)
    assert key is not None and len(key[1]) == 43
    assert "\nAPP_KEY=\n" in (project / ".env.example").read_text()  # no real key in git
    assert (
        "# DATABASE_URL=postgresql://user:password@localhost:5432/my_shop"
        in (project / ".env.example").read_text()
    )
    gitignore = (project / ".gitignore").read_text()
    assert ".env\n" in gitignore
    assert "*.sqlite3-wal\n" in gitignore and "*.sqlite3-shm\n" in gitignore  # the WAL mode files
    assert (project / "README.md").read_text().startswith("# My shop\n")
    assert "uvicorn" not in (project / "README.md").read_text()
    bootstrap = (project / "bootstrap" / "app.py").read_text()
    assert (
        "ENABLED_PROVIDERS = [\n    AppProvider,  # yours: the project's services and commands\n]\n"
        in bootstrap
    )
    assert "app = Application(providers=ENABLED_PROVIDERS)\n" in bootstrap
    assert "DatabaseProvider" not in bootstrap
    assert "    def schedule" not in (project / "providers" / "app_provider.py").read_text()
    assert "remige migrate" not in (project / "README.md").read_text()
    assert (project / "bootstrap" / "__init__.py").read_text() == ""

    pyproject = tomllib.loads((project / "pyproject.toml").read_text())
    assert pyproject["project"]["name"] == "my-shop"
    assert pyproject["project"]["dependencies"] == [f"remige>={__version__}"]
    assert pyproject["project"]["optional-dependencies"]["dev"] == ["pytest>=8"]
    assert pyproject["tool"]["hatch"]["build"]["targets"]["wheel"]["packages"] == [
        "app",
        "bootstrap",
        "providers",
    ]


@pytest.mark.skipif(os.name == "nt", reason="Windows has no Unix permissions")
def test_only_the_owner_reads_the_env(folder: Path) -> None:
    project = folder / "shop"
    create_project(project, "shop")
    assert stat.S_IMODE((project / ".env").stat().st_mode) == 0o600  # it has APP_KEY
    assert stat.S_IMODE((project / ".env.example").stat().st_mode) != 0o600  # it goes in git


def test_every_project_has_its_own_key(folder: Path) -> None:
    create_project(folder / "one", "one")
    create_project(folder / "two", "two")
    keys = {
        re.findall(r"^APP_KEY=(.*)$", (folder / name / ".env").read_text(), re.MULTILINE)[0]
        for name in ("one", "two")
    }
    assert len(keys) == 2


def test_with_postgres(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["new", "shop", "--postgres"]) == 0
    project = folder / "shop"
    assert (
        "DATABASE_URL=postgresql://postgres:postgres@localhost:5432/shop\n" in (project / ".env").read_text()
    )
    assert (
        "DATABASE_URL=postgresql://user:password@localhost:5432/shop\n"
        in (project / ".env.example").read_text()
    )
    bootstrap = (project / "bootstrap" / "app.py").read_text()
    assert "from remige import Application, DatabaseProvider\n" in bootstrap
    assert "    DatabaseProvider,  # the database of DATABASE_URL (PostgreSQL)\n    AppProvider," in bootstrap
    assert "remige migrate\n" in (project / "README.md").read_text()
    pyproject = tomllib.loads((project / "pyproject.toml").read_text())
    assert pyproject["project"]["dependencies"] == [f"remige[postgres]>={__version__}"]
    output = capsys.readouterr().out
    assert "# create the database in PostgreSQL and check DATABASE_URL in .env\n" in output
    assert output.endswith("  remige migrate\n  pytest\n")


def test_with_sqlite(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The database without a server: a file in the project folder."""
    assert main(["new", "shop", "--sqlite"]) == 0
    project = folder / "shop"
    for file in (".env", ".env.example"):
        assert "\nDATABASE_URL=sqlite:///database.sqlite3\n" in (project / file).read_text()
    bootstrap = (project / "bootstrap" / "app.py").read_text()
    assert "from remige import Application, DatabaseProvider\n" in bootstrap
    assert "    DatabaseProvider,  # the database of DATABASE_URL (SQLite)\n    AppProvider," in bootstrap
    assert "remige migrate\n" in (project / "README.md").read_text()
    assert "Migrator" in (project / "tests" / "test_app.py").read_text()
    pyproject = tomllib.loads((project / "pyproject.toml").read_text())
    assert pyproject["project"]["dependencies"] == [f"remige>={__version__}"]  # no psycopg
    output = capsys.readouterr().out
    assert "PostgreSQL" not in output
    assert output.endswith('  pip install -e ".[dev]"\n  remige migrate\n  pytest\n')


def test_only_one_database(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["new", "shop", "--sqlite", "--postgres"]) == 2
    assert "argument --postgres: not allowed with argument --sqlite" in capsys.readouterr().err
    with pytest.raises(ValueError, match="Choose only one database"):
        create_project(folder / "shop", "shop", sqlite=True, postgres=True)
    assert not (folder / "shop").exists()


def test_with_fastapi(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["new", "api", "--fastapi"]) == 0
    project = folder / "api"
    assert files_in(project) == sorted([*BASE_FILES, *FASTAPI_FILES])
    assert "RemigeMiddleware" in (project / "main.py").read_text()
    assert "health" not in (project / "main.py").read_text()  # health checks are optional
    assert "HealthProvider" not in (project / "bootstrap" / "app.py").read_text()
    assert "uvicorn main:api --reload" in (project / "README.md").read_text()
    pyproject = tomllib.loads((project / "pyproject.toml").read_text())
    assert pyproject["project"]["dependencies"][1:] == ["fastapi>=0.110", "uvicorn>=0.30"]
    assert pyproject["project"]["optional-dependencies"]["dev"] == ["pytest>=8", "httpx>=0.27", "httpx2"]
    output = capsys.readouterr().out
    assert output.startswith("Created the project in api/: 15 files.\n")
    assert output.endswith("  pytest\n  uvicorn main:api --reload\n")


def test_in_the_current_folder(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (folder / ".git").mkdir()  # after git init the folder still counts as empty
    assert main(["new", "."]) == 0
    assert files_in(folder) == BASE_FILES
    output = capsys.readouterr().out
    assert output.startswith(
        "Created the project in the current folder: 13 files.\n\nNext:\n  python -m venv"
    )
    assert f"APP_NAME={title_of(folder.name)}\n" in (folder / ".env").read_text()


def test_from_a_path_the_name_is_the_last_folder(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (folder / "projects").mkdir()
    assert main(["new", "projects/shop/"]) == 0
    assert "APP_NAME=Shop\n" in (folder / "projects" / "shop" / ".env").read_text()
    output = capsys.readouterr().out
    assert output.startswith("Created the project in projects/shop/: 13 files.\n")
    assert "  cd projects/shop/\n" in output


def test_never_overwrites(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project = folder / "shop"
    project.mkdir()
    (project / "notes.txt").write_text("mine")
    assert main(["new", "shop"]) == 1
    error = capsys.readouterr().err
    assert error == (
        "Error: The folder 'shop' is not empty (notes.txt): nothing was overwritten. "
        "Choose another name, or empty it.\n"
    )
    assert files_in(project) == ["notes.txt"]


def test_lists_at_most_five_files(folder: Path) -> None:
    for i in range(7):
        (folder / f"f{i}").write_text("")
    with pytest.raises(ValueError, match=r"\(f0, f1, f2, f3, f4, \.\.\.\)"):
        create_project(folder, "shop")


def test_a_file_with_that_name(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (folder / "shop").write_text("")
    assert main(["new", "shop"]) == 1
    assert capsys.readouterr().err == "Error: 'shop' already exists and is not a folder.\n"


@pytest.mark.parametrize("name", ["1shop", "my shop", "shop!", "_shop", "shop\n", "s" * 101])
def test_invalid_names(folder: Path, capsys: pytest.CaptureFixture[str], name: str) -> None:
    assert main(["new", name]) == 1
    assert capsys.readouterr().err.startswith(f"Error: Invalid name '{name}': use letters, digits")
    assert not (folder / name).exists()


def test_title_of() -> None:
    assert title_of("shop") == "Shop"
    assert title_of("my-shop") == "My shop"
    assert title_of("my__super_shop") == "My super shop"
    assert title_of("API") == "API"


def test_does_not_load_the_application(folder: Path) -> None:
    """Outside a project, or in a broken one: remige new works all the same."""
    (folder / "app.py").write_text("import module_that_does_not_exist\n")
    assert main(["new", "shop"]) == 0


def test_help_and_wrong_arguments(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["new", "--help"]) == 0
    output = capsys.readouterr().out
    assert output.startswith("usage: remige new [-h] [--sqlite | --postgres] [--fastapi] name\n")
    assert "Create a new project, ready to install and test" in output
    assert main(["new"]) == 2
    assert "the following arguments are required: name" in capsys.readouterr().err


def test_shows_up_in_the_remige_help(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--help"]) == 0
    assert "  new    Create a new project, ready to install and test\n" in capsys.readouterr().out


def test_a_project_new_command_stays_in_the_help(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    class New(Command):
        name = "new"
        help = "My own command"

    app = Application(providers=[])
    app.console.add(New)
    sys.modules["main"] = type(sys)("main")
    sys.modules["main"].app = app  # type: ignore[attr-defined]
    assert main(["--help"]) == 0
    assert "My own command" in capsys.readouterr().out


def pytest_in(project: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
        cwd=project,
        capture_output=True,
        text=True,
    )


def test_the_project_tests_pass(tmp_path: Path) -> None:
    create_project(tmp_path / "shop", "shop")
    result = pytest_in(tmp_path / "shop")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "1 passed" in result.stdout


def remige_in(project: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "remige", *arguments], cwd=project, capture_output=True, text=True
    )


def test_remige_in_the_project(tmp_path: Path) -> None:
    """The base project has no modules: no database commands."""
    create_project(tmp_path / "shop", "shop")
    shown = remige_in(tmp_path / "shop", "--help")
    assert shown.returncode == 0, shown.stderr
    assert "migrate" not in shown.stdout
    assert remige_in(tmp_path / "shop", "migrate").returncode == 2  # unknown command


def test_remige_in_the_project_with_the_database(tmp_path: Path) -> None:
    create_project(tmp_path / "shop", "shop", postgres=True)
    env = tmp_path / "shop" / ".env"  # SQLite instead of PostgreSQL, so no server is needed
    env.write_text(
        env.read_text().replace("postgresql://postgres:postgres@localhost:5432/shop", "sqlite:///db.sqlite3")
    )
    result = remige_in(tmp_path / "shop", "migrate")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "Nothing to migrate.\n"
    assert (tmp_path / "shop" / "db.sqlite3").exists()


def test_remige_in_the_project_with_sqlite(tmp_path: Path) -> None:
    """With --sqlite the project works as it is: no server, no .env to change."""
    create_project(tmp_path / "shop", "shop", sqlite=True)
    result = remige_in(tmp_path / "shop", "migrate")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "Nothing to migrate.\n"
    assert (tmp_path / "shop" / "database.sqlite3").exists()
    tests = pytest_in(tmp_path / "shop")
    assert tests.returncode == 0, tests.stdout + tests.stderr


@pytest.mark.parametrize("database", ["sqlite", "postgres", None], ids=["sqlite", "postgres", "none"])
def test_the_project_tests_pass_with_fastapi(tmp_path: Path, database: str | None) -> None:
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    create_project(
        tmp_path / "api", "api", fastapi=True, sqlite=database == "sqlite", postgres=database == "postgres"
    )
    result = pytest_in(tmp_path / "api")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "2 passed" in result.stdout


# An endpoint that reads the database, and a test that writes to it first: with the project's
# `client` fixture the API uses the test's application, and its requests see the same tables.
TEST_API_AND_DATABASE = """\
from fastapi.testclient import TestClient

from main import router
from remige import Application, resolve
from remige.modules.database import Connection


@router.get("/notes")
def count_the_notes() -> int:
    return int(resolve(Connection).fetch_value("SELECT count(*) FROM notes"))


def test_the_api_sees_the_test_database(app: Application, client: TestClient) -> None:
    with app.scope():
        db = app.resolve(Connection)
        db.execute("CREATE TABLE notes (text TEXT)")
        db.insert("notes", {"text": "hello"})
        db.commit()
    assert client.get("/notes").json() == 1
"""


def test_with_fastapi_the_test_api_uses_the_test_database(tmp_path: Path) -> None:
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    create_project(tmp_path / "api", "api", fastapi=True, postgres=True)
    (tmp_path / "api" / "tests" / "test_notes.py").write_text(TEST_API_AND_DATABASE)
    result = pytest_in(tmp_path / "api")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "3 passed" in result.stdout
