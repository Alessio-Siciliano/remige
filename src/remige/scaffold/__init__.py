"""``remige new``: creates a new project, ready to install, migrate and test.

::

    remige new shop                 # the shop/ folder
    remige new .                    # the current folder, if it is empty
    remige new shop --sqlite        # the database module turned on, with an SQLite file
    remige new shop --postgres      # the database module turned on, with PostgreSQL (remige[postgres])
    remige new shop --fastapi       # also main.py, a FastAPI API with RemigeMiddleware

No module is turned on in the new project (only ``--sqlite`` or ``--postgres`` turn on the
database): you add them to ``ENABLED_PROVIDERS``, in ``bootstrap/app.py``.

The command never overwrites anything and works outside a project: ``remige`` doesn't look
for the application before running it (see :func:`remige.console.main`).
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from ..config import write_env_file
from ..console import Command, _Parser

STUBS = Path(__file__).parent / "stubs"

#: a project name: starts with a letter, then letters, digits, ``-`` and ``_``.
PROJECT_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,99}")

#: the files of every project: where they go → their template in ``stubs/``.
FILES: dict[str, str] = {
    "app/__init__.py": "app/__init__.py.stub",
    "bootstrap/__init__.py": "",
    "bootstrap/app.py": "bootstrap/app.py.stub",
    "providers/__init__.py": "",
    "providers/app_provider.py": "providers/app_provider.py.stub",
    "tests/__init__.py": "",
    "tests/conftest.py": "tests/conftest.py.stub",
    "tests/test_app.py": "tests/test_app.py.stub",
    ".env": "env.stub",
    ".env.example": "env.example.stub",
    ".gitignore": "gitignore.stub",
    "pyproject.toml": "pyproject.toml.stub",
    "README.md": "README.md.stub",
}

#: the extra files, with ``--fastapi``.
FASTAPI_FILES: dict[str, str] = {
    "main.py": "main.py.stub",
    "tests/test_web.py": "tests/test_web.py.stub",
}

#: the entries an "empty" folder may already have (e.g. after ``git init``).
ALLOWED: frozenset[str] = frozenset({".git"})


def create_project(
    folder: Path, name: str, *, sqlite: bool = False, postgres: bool = False, fastapi: bool = False
) -> list[str]:
    """Creates the project ``name`` in ``folder`` and returns the files created (relative paths).

    Raises:
        ValueError: if the name is not valid, if ``folder`` exists and is not empty, or if
            ``sqlite`` and ``postgres`` are both asked for.
    """
    if sqlite and postgres:
        raise ValueError("Choose only one database: --sqlite or --postgres.")
    if not PROJECT_NAME.fullmatch(name):
        raise ValueError(
            f"Invalid name '{name}': use letters, digits, '-' and '_', starting with a letter "
            "(e.g. shop, my-shop)."
        )
    if folder.exists() and not folder.is_dir():
        raise ValueError(f"'{folder}' already exists and is not a folder.")
    if folder.is_dir():
        extra = sorted(entry.name for entry in folder.iterdir() if entry.name not in ALLOWED)
        if extra:
            shown = ", ".join(extra[:5]) + (", ..." if len(extra) > 5 else "")
            raise ValueError(
                f"The folder '{folder}' is not empty ({shown}): nothing was overwritten. "
                "Choose another name, or empty it."
            )

    values = _values(name, sqlite=sqlite, postgres=postgres, fastapi=fastapi)
    files = {**FILES, **(FASTAPI_FILES if fastapi else {})}
    for target, stub in files.items():
        path = folder / target
        path.parent.mkdir(parents=True, exist_ok=True)
        content = _render((STUBS / stub).read_text(encoding="utf-8"), values) if stub else ""
        if target == ".env.example":
            content = _with_database(content, sqlite=sqlite, postgres=postgres)
        if target == ".env":  # APP_KEY: readable only by its owner
            write_env_file(path, content)
        else:
            path.write_text(content, encoding="utf-8")
    return sorted(files)


def title_of(name: str) -> str:
    """The readable name, for ``APP_NAME``: ``my-shop`` → ``My shop``."""
    words = re.sub(r"[-_]+", " ", name).strip()
    return words[:1].upper() + words[1:]


def _values(name: str, *, sqlite: bool, postgres: bool, fastapi: bool) -> dict[str, str]:
    from .. import __version__
    from ..modules.security.commands import generate_key

    database = re.sub(r"[^a-z0-9_]", "_", name.lower())
    providers = ""
    provider_imports = ""
    readme_steps = ""
    readme_commands = ""
    test_app = (
        "\n\ndef test_the_application_starts(app: Application) -> None:\n"
        '    assert app.config.get("APP_ENV") == "testing"\n'
    )
    with_database = sqlite or postgres
    if with_database:
        if postgres:
            dsn = "# PostgreSQL: create the database first (e.g. createdb {db})\nDATABASE_URL=postgresql://{auth}@localhost:5432/{db}"
            database_lines = "\n" + dsn.format(auth="postgres:postgres", db=database) + "\n"
            kind = "PostgreSQL"
        else:
            database_lines = (
                "\n# SQLite: a file in the project folder, kept out of git (see .gitignore)\n"
                "DATABASE_URL=sqlite:///database.sqlite3\n"
            )
            kind = "SQLite"
        provider_imports = ", DatabaseProvider"
        providers = f"    DatabaseProvider,  # the database of DATABASE_URL ({kind})\n"
        readme_steps = "remige migrate\n"
        readme_commands = (
            "| `remige make:migration create_products_table` "
            "| a new migration, in `database/migrations/` |\n"
            "| `remige migrate` | creates or updates the tables |\n"
        )
        test_app = (
            "from remige.modules.database import Connection, Migrator\n\n\n"
            "def test_the_application_starts_with_the_database(app: Application) -> None:\n"
            "    with app.scope():\n"
            "        app.resolve(Migrator).migrate()  # the project's tables, from the migrations\n"
            '        assert app.resolve(Connection).fetch_value("SELECT 1") == 1\n'
        )
    else:
        database_lines = ""

    dependencies = [f"remige[postgres]>={__version__}" if postgres else f"remige>={__version__}"]
    dev_dependencies = ["pytest>=8"]
    readme_extra = ""
    conftest_imports = conftest_project_imports = conftest_remige_imports = client_fixture = ""
    if fastapi:
        conftest_imports = "from fastapi.testclient import TestClient\n"
        conftest_project_imports = "from main import create_api\n"
        migrate = ""
        if with_database:
            conftest_remige_imports = "from remige.modules.database import Migrator\n"
            migrate = (
                "    with app.scope():\n"
                "        app.resolve(Migrator).migrate()  # the project's tables, from the migrations\n"
            )
        client_fixture = (
            "\n\n\n@pytest.fixture\n"
            "def client(app: Application) -> Iterator[TestClient]:\n"
            '    """The API, with the application and the database of this test."""\n'
            f"{migrate}"
            "    with TestClient(create_api(app)) as client:\n"
            "        yield client"
        )
        dependencies += ["fastapi>=0.110", "uvicorn>=0.30"]
        # FastAPI's TestClient: recent Starlette uses httpx2, older versions httpx
        dev_dependencies += ["httpx>=0.27", "httpx2"]
        readme_extra = (
            "\nThe web API is in `main.py`:\n\n```bash\nuvicorn main:api --reload\n```\n\n"
            "Then open <http://127.0.0.1:8000/> (and <http://127.0.0.1:8000/docs>).\n"
        )
    return {
        "name": name,
        "app_key": generate_key(),
        "title": title_of(name),
        "database": database_lines,
        "database_name": database,
        "dependencies": _toml_list(dependencies),
        "dev_dependencies": _toml_list(dev_dependencies),
        "readme_extra": readme_extra,
        "readme_steps": readme_steps,
        "readme_commands": readme_commands,
        "providers": providers,
        "provider_imports": provider_imports,
        "test_app": test_app,
        "conftest_imports": conftest_imports,
        "conftest_project_imports": conftest_project_imports,
        "conftest_remige_imports": conftest_remige_imports,
        "client_fixture": client_fixture,
    }


def _with_database(env_example: str, *, sqlite: bool, postgres: bool) -> str:
    """The ``.env.example`` template lists both ``DATABASE_URL`` lines turned off, so that it reads
    complete as it is: ``--sqlite`` or ``--postgres`` turns the right one on."""
    kind = "sqlite" if sqlite else "postgresql" if postgres else None
    if kind is None:
        return env_example
    return env_example.replace(f"\n# DATABASE_URL={kind}:", f"\nDATABASE_URL={kind}:", 1)


def _toml_list(items: list[str]) -> str:
    return "\n".join(f'    "{item}",' for item in items)


def _render(template: str, values: dict[str, str]) -> str:
    return re.sub(r"\{\{\s*(\w+)\s*\}\}", lambda match: values[match[1]], template)


class NewCommand(Command):
    name = "new"
    help = "Create a new project, ready to install and test"

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "name", help="the name of the project and of its folder; '.' for the current folder"
        )
        database = parser.add_mutually_exclusive_group()
        database.add_argument(
            "--sqlite",
            action="store_true",
            help="turn on the database, with an SQLite file: no server needed",
        )
        database.add_argument(
            "--postgres", action="store_true", help="turn on the database, with PostgreSQL (remige[postgres])"
        )
        parser.add_argument(
            "--fastapi",
            action="store_true",
            help="add main.py, a web API with FastAPI and RemigeMiddleware",
        )

    def handle(self, args: argparse.Namespace) -> int:
        here = args.name in (".", "./")
        folder = Path.cwd() if here else Path(args.name)
        name = folder.resolve().name  # also from a path: projects/shop → shop
        try:
            files = create_project(
                folder, name, sqlite=args.sqlite, postgres=args.postgres, fastapi=args.fastapi
            )
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

        where = "in the current folder" if here else f"in {args.name.rstrip('/')}/"
        print(f"Created the project {where}: {len(files)} files.")
        print()
        print("Next:")
        steps = [] if here else [f"cd {args.name}"]
        steps += [
            "python -m venv .venv",
            "source .venv/bin/activate        # on Windows: .venv\\Scripts\\activate",
            'pip install -e ".[dev]"',
        ]
        if args.postgres:
            steps.append("# create the database in PostgreSQL and check DATABASE_URL in .env")
        steps += ["remige migrate", "pytest"] if args.sqlite or args.postgres else ["pytest"]
        if args.fastapi:
            steps.append("uvicorn main:api --reload")
        for step in steps:
            print(f"  {step}")
        return 0

    @classmethod
    def main(cls, argv: list[str]) -> int:
        """Runs ``remige new`` without an application: the project doesn't exist yet."""
        parser = _Parser(prog="remige new", description=cls.help)
        cls.configure(parser)
        try:
            args = parser.parse_args(argv)
        except SystemExit as exc:  # --help or invalid arguments
            return exc.code if isinstance(exc.code, int) else 0
        return cls().handle(args)


__all__ = ["NewCommand", "create_project", "title_of"]
