"""``remige new``: crea un progetto nuovo, pronto da installare, migrare e testare.

::

    remige new negozio              # la cartella negozio/
    remige new .                    # la cartella corrente, se è vuota
    remige new negozio --sqlite     # il modulo database attivo, con un file SQLite
    remige new negozio --postgres   # il modulo database attivo, con PostgreSQL (remige[postgres])
    remige new negozio --fastapi    # anche main.py, un'API FastAPI con RemigeMiddleware

Nessun modulo è attivo nel progetto creato (solo ``--sqlite`` o ``--postgres`` attivano il
database): si aggiungono in ``ENABLED_PROVIDERS``, in ``bootstrap/app.py``.

Il comando non sovrascrive mai niente e funziona fuori da un progetto: ``remige`` non cerca
l'applicazione prima di eseguirlo (vedi :func:`remige.console.main`).
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from ..console import Command, _Parser

STUBS = Path(__file__).parent / "stubs"

#: un nome di progetto: inizia con una lettera, poi lettere, numeri, ``-`` e ``_``.
PROJECT_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")

#: i file di ogni progetto: dove vanno → il modello in ``stubs/``.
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

#: in più, con ``--fastapi``.
FASTAPI_FILES: dict[str, str] = {
    "main.py": "main.py.stub",
    "tests/test_web.py": "tests/test_web.py.stub",
}

#: le cartelle che possono già esserci in una cartella "vuota" (es. dopo ``git init``).
ALLOWED: frozenset[str] = frozenset({".git"})


def create_project(
    folder: Path, name: str, *, sqlite: bool = False, postgres: bool = False, fastapi: bool = False
) -> list[str]:
    """Crea il progetto ``name`` in ``folder`` e restituisce i file creati (percorsi relativi).

    Raises:
        ValueError: se il nome non è valido, se ``folder`` esiste e non è vuota, o se si
            chiedono insieme ``sqlite`` e ``postgres``.
    """
    if sqlite and postgres:
        raise ValueError("Scegli un database solo: --sqlite o --postgres.")
    if not PROJECT_NAME.match(name):
        raise ValueError(
            f"Nome '{name}' non valido: usa lettere, numeri, '-' e '_', iniziando con una lettera "
            "(es. negozio, mio-negozio)."
        )
    if folder.exists() and not folder.is_dir():
        raise ValueError(f"'{folder}' esiste già e non è una cartella.")
    if folder.is_dir():
        extra = sorted(entry.name for entry in folder.iterdir() if entry.name not in ALLOWED)
        if extra:
            shown = ", ".join(extra[:5]) + (", ..." if len(extra) > 5 else "")
            raise ValueError(
                f"La cartella '{folder}' non è vuota ({shown}): non sovrascrivo niente. "
                "Scegli un altro nome, o svuotala."
            )

    values = _values(name, sqlite=sqlite, postgres=postgres, fastapi=fastapi)
    files = {**FILES, **(FASTAPI_FILES if fastapi else {})}
    for target, stub in files.items():
        path = folder / target
        path.parent.mkdir(parents=True, exist_ok=True)
        content = _render((STUBS / stub).read_text(encoding="utf-8"), values) if stub else ""
        path.write_text(content, encoding="utf-8")
    return sorted(files)


def title_of(name: str) -> str:
    """Il nome leggibile, per ``APP_NAME``: ``mio-negozio`` → ``Mio negozio``."""
    words = re.sub(r"[-_]+", " ", name).strip()
    return words[:1].upper() + words[1:]


def _values(name: str, *, sqlite: bool, postgres: bool, fastapi: bool) -> dict[str, str]:
    from .. import __version__
    from ..modules.security import generate_key

    database = re.sub(r"[^a-z0-9_]", "_", name.lower())
    providers = ""
    provider_imports = ""
    readme_steps = ""
    readme_commands = ""
    test_app = (
        "\n\ndef test_l_applicazione_parte(app: Application) -> None:\n"
        '    assert app.config.get("APP_ENV") == "testing"\n'
    )
    with_database = sqlite or postgres
    if with_database:
        if postgres:
            dsn = "# PostgreSQL: crea prima il database (es. createdb {db})\nDATABASE_URL=postgresql://{auth}@localhost:5432/{db}"
            database_lines = "\n" + dsn.format(auth="postgres:postgres", db=database) + "\n"
            example_lines = "\n" + dsn.format(auth="utente:password", db=database) + "\n"
            kind = "PostgreSQL"
        else:
            database_lines = example_lines = (
                "\n# SQLite: un file nella cartella del progetto, fuori da git (vedi .gitignore)\n"
                "DATABASE_URL=sqlite:///database.sqlite3\n"
            )
            kind = "SQLite"
        provider_imports = ", DatabaseProvider"
        providers = f"    DatabaseProvider,  # il database di DATABASE_URL ({kind})\n"
        readme_steps = "remige migrate\n"
        readme_commands = (
            "| `remige make:migration create_prodotti_table` "
            "| una nuova migrazione, in `database/migrations/` |\n"
            "| `remige migrate` | crea o aggiorna le tabelle |\n"
        )
        test_app = (
            "from remige.modules.database import Connection, Migrator\n\n\n"
            "def test_l_applicazione_parte_con_il_database(app: Application) -> None:\n"
            "    with app.scope():\n"
            "        app.resolve(Migrator).migrate()  # le tabelle del progetto, dalle migrazioni\n"
            '        assert app.resolve(Connection).fetch_value("SELECT 1") == 1\n'
        )
    else:
        database_lines = ""
        example_lines = (
            "\n# Con il database attivo (DatabaseProvider in bootstrap/app.py): un file SQLite,\n"
            "# DATABASE_URL=sqlite:///database.sqlite3\n"
            f'# o PostgreSQL (pip install "remige[postgres]")\n'
            f"# DATABASE_URL=postgresql://utente:password@localhost:5432/{database}\n"
        )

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
                "        app.resolve(Migrator).migrate()  # le tabelle del progetto, dalle migrazioni\n"
            )
        client_fixture = (
            "\n\n\n@pytest.fixture\n"
            "def client(app: Application) -> Iterator[TestClient]:\n"
            '    """L\'API, con l\'applicazione e il database di questo test."""\n'
            f"{migrate}"
            "    with TestClient(create_api(app)) as client:\n"
            "        yield client"
        )
        dependencies += ["fastapi>=0.110", "uvicorn>=0.30"]
        # il TestClient di FastAPI: Starlette recente usa httpx2, le versioni precedenti httpx
        dev_dependencies += ["httpx>=0.27", "httpx2"]
        readme_extra = (
            "\nL'API web è in `main.py`:\n\n```bash\nuvicorn main:api --reload\n```\n\n"
            "Poi apri <http://127.0.0.1:8000/> (e <http://127.0.0.1:8000/docs>).\n"
        )
    return {
        "name": name,
        "app_key": generate_key(),
        "title": title_of(name),
        "database": database_lines,
        "database_example": example_lines,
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


def _toml_list(items: list[str]) -> str:
    return "\n".join(f'    "{item}",' for item in items)


def _render(template: str, values: dict[str, str]) -> str:
    return re.sub(r"\{\{\s*(\w+)\s*\}\}", lambda match: values[match[1]], template)


class NewCommand(Command):
    name = "new"
    help = "Crea un progetto nuovo, pronto da installare e testare"

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "nome", help="il nome del progetto e della sua cartella; '.' per la cartella corrente"
        )
        database = parser.add_mutually_exclusive_group()
        database.add_argument(
            "--sqlite", action="store_true", help="attiva il database, con un file SQLite: niente server"
        )
        database.add_argument(
            "--postgres", action="store_true", help="attiva il database, con PostgreSQL (remige[postgres])"
        )
        parser.add_argument(
            "--fastapi",
            action="store_true",
            help="aggiunge main.py, un'API web con FastAPI e RemigeMiddleware",
        )

    def handle(self, args: argparse.Namespace) -> int:
        here = args.nome in (".", "./")
        folder = Path.cwd() if here else Path(args.nome)
        name = folder.resolve().name  # anche da un percorso: progetti/negozio → negozio
        try:
            files = create_project(
                folder, name, sqlite=args.sqlite, postgres=args.postgres, fastapi=args.fastapi
            )
        except ValueError as exc:
            print(f"Errore: {exc}", file=sys.stderr)
            return 1

        where = "nella cartella corrente" if here else f"in {args.nome.rstrip('/')}/"
        print(f"Creato il progetto {where}: {len(files)} file.")
        print()
        print("Ora:")
        steps = [] if here else [f"cd {args.nome}"]
        steps += [
            "python -m venv .venv",
            "source .venv/bin/activate        # su Windows: .venv\\Scripts\\activate",
            'pip install -e ".[dev]"',
        ]
        if args.postgres:
            steps.append("# crea il database in PostgreSQL e controlla DATABASE_URL in .env")
        steps += ["remige migrate", "pytest"] if args.sqlite or args.postgres else ["pytest"]
        if args.fastapi:
            steps.append("uvicorn main:api --reload")
        for step in steps:
            print(f"  {step}")
        return 0

    @classmethod
    def main(cls, argv: list[str]) -> int:
        """Esegue ``remige new`` senza un'applicazione: il progetto ancora non c'è."""
        parser = _Parser(prog="remige new", description=cls.help)
        cls.configure(parser)
        try:
            args = parser.parse_args(argv)
        except SystemExit as exc:  # --help o argomenti non validi
            return exc.code if isinstance(exc.code, int) else 0
        return cls().handle(args)


__all__ = ["NewCommand", "create_project", "title_of"]
