"""The :class:`SeederRunner`: finds the seeders in the folder and runs them in a transaction."""

from __future__ import annotations

import hashlib
import importlib
import inspect
import re
import sys
import types
from collections.abc import Sequence
from pathlib import Path

from ....config import Config
from ....container import resolve
from ....exceptions import DataTransferError, MigrationError, SeederError
from ..._generate import MAX_NAME, fill, is_class_name, write_new
from ..connection import Connection
from ..data import script
from ..data.files import _sql_files
from ..data.importer import DataImporter
from ..database import Database
from ..schema import Schema
from .generator import SeederGenerator
from .seeder import Seeder, current_runner

#: the seeder run by ``remige db:seed`` without ``--class``.
DEFAULT_SEEDER = "DatabaseSeeder"


#: the templates of new seeders (``make:seeder``); the ones in ``STUBS_PATH`` take precedence.
STUBS = Path(__file__).parent / "stubs"


class SeederRunner:
    """Runs the seeders of the ``database/seeders`` folder (setting ``SEEDERS_PATH``).

    Each file is a module with one or more subclasses of :class:`Seeder`. The folder is
    imported as a package, so a seeder can import the others with
    ``from .users_seeder import UsersSeeder``. Files starting with ``_`` (like
    ``__init__.py``) are ignored.
    """

    def __init__(self, db: Connection, config: Config, database: Database) -> None:
        self.db = db
        self.database = database
        self.path = config.get_path("SEEDERS_PATH", "database/seeders")
        self.stubs_path = config.get_path("STUBS_PATH", "stubs")
        self.sql_path = config.get_path("IMPORTS_PATH", "database/imports")
        self._executed: list[str] = []
        self._running: list[str] = []  # the stack of running seeders: the last one is the one that fails

    def seeders(self) -> dict[str, type[Seeder]]:
        """The seeders in the folder: ``{class name: class}``."""
        found: dict[str, type[Seeder]] = {}
        for module in _import_folder(self.path):
            for obj in vars(module).values():
                if inspect.isclass(obj) and issubclass(obj, Seeder) and obj.__module__ == module.__name__:
                    if obj.__name__ in found:
                        raise SeederError(f"Two seeders are named '{obj.__name__}' in {self.path}.")
                    found[obj.__name__] = obj
        return found

    def seed(self, name: str = DEFAULT_SEEDER) -> list[str]:
        """Runs the ``name`` seeder (and the ones it calls) in a single transaction.

        Returns:
            The seeders that ran, in order.

        Raises:
            SeederError: if the seeder doesn't exist or fails; in that case nothing is left behind.
        """
        classes = self.seeders()
        if name not in classes:
            raise SeederError(
                f"Seeder '{name}' not found in {self.path}. Create it with `remige make:seeder {name}`."
            )
        self._executed, self._running = [], []
        token = current_runner.set(self)
        try:
            self.run_class(classes[name])
            self.db.commit()
        except Exception as exc:
            self.db.rollback()
            failed = self._running[-1] if self._running else name
            raise SeederError(f"The seeder '{failed}' failed: {exc}") from exc
        finally:
            current_runner.reset(token)
        return list(self._executed)

    def run_class(self, seeder: type[Seeder]) -> None:
        """Builds the seeder with its dependencies and runs it."""
        self._executed.append(seeder.__name__)
        self._running.append(seeder.__name__)
        resolve(seeder).run()
        self._running.pop()

    def run_sql_file(self, path: str | Path, dialect: str | None = None) -> int:
        """Runs an SQL file, or all the ``.sql`` files of a folder in name order, inside the
        seeders' transaction; returns the statements that ran.

        A relative path is looked up in the seeders folder and then in the folder of the files
        to import (``IMPORTS_PATH``, default ``database/imports``). If a file says it's for
        another database (``-- remige: dialect=...`` header or ``dialect``), it stops before
        running anything, including the other files of the folder.
        """
        wanted = Path(path)
        if wanted.is_absolute():
            found = wanted if wanted.exists() else None
            missing = f"The SQL file '{wanted}' doesn't exist."
        else:
            found = next(
                (place for place in (self.path / wanted, self.sql_path / wanted) if place.exists()), None
            )
            missing = f"The SQL file '{path}' doesn't exist in {self.path} or in {self.sql_path}."
        if found is None:
            raise SeederError(missing)
        files = _sql_files(found) if found.is_dir() else [found]
        if not files:
            raise SeederError(f"No .sql files in the folder '{found}'.")
        scripts = [(file.name, file.read_text(encoding="utf-8")) for file in files]
        importer = DataImporter(self.db, self.database.scheme)
        try:
            for name, sql in scripts:
                importer.check_dialect(sql, dialect, name)
        except DataTransferError as exc:
            raise SeederError(str(exc)) from exc
        try:
            batches = [script.executable(script.split_statements(sql), name) for name, sql in scripts]
        except DataTransferError as exc:
            raise SeederError(str(exc)) from None
        count = 0
        for statements in batches:
            for statement in statements:
                self.db.execute(statement)
                count += 1
        return count

    def make(self, name: str, tables: Sequence[str] | None = None) -> Path:
        """Creates the file of a new seeder, e.g. ``make("UsersSeeder")`` → ``users_seeder.py``.

        With ``tables`` the seeder contains the rows of those tables, read from the database
        (``make:seeder Name --from-table table``).
        """
        if not is_class_name(name):
            raise SeederError(
                f"Invalid name {name!r}: use the class name, e.g. UsersSeeder "
                f"(at most {MAX_NAME} characters)."
            )
        file = self.path / f"{_snake(name)}.py"
        if file.exists():
            raise SeederError(f"The seeder '{file}' already exists.")
        if tables:
            source = Schema(self.db, self.database.scheme).dialect
            try:
                content = SeederGenerator(self.db, source, list(tables)).source_code(name)
            except MigrationError as exc:
                raise SeederError(str(exc)) from exc
        else:
            stub = "seeder.database.stub" if name == DEFAULT_SEEDER else "seeder.stub"
            custom = self.stubs_path / stub
            chosen = custom if custom.is_file() else STUBS / stub
            try:
                content = fill(chosen.read_text(encoding="utf-8"), {"class": name}, chosen)
            except ValueError as exc:
                raise SeederError(str(exc)) from None
        try:
            package = self.path / "__init__.py"
            if not package.exists():  # so mypy and editors resolve `from .users_seeder import ...`
                write_new(package, '"""The database seeders: `remige db:seed`."""\n')
            write_new(file, content)
        except OSError as exc:
            raise SeederError(str(exc)) from None
        return file


def _snake(name: str) -> str:
    """``UsersSeeder`` → ``users_seeder``."""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def _import_folder(path: Path) -> list[types.ModuleType]:
    """Imports the files of the folder as modules of a package, reading them again every time."""
    if not path.is_dir():
        return []
    package = "remige_seeders_" + hashlib.sha1(str(path.resolve()).encode()).hexdigest()[:12]  # noqa: S324
    for key in [key for key in sys.modules if key == package or key.startswith(package + ".")]:
        del sys.modules[key]  # the files may have changed: read them again
    module = types.ModuleType(package)
    module.__path__ = [str(path)]
    sys.modules[package] = module
    importlib.invalidate_caches()
    modules: list[types.ModuleType] = []
    for file in sorted(path.glob("*.py")):
        if file.name.startswith("_"):
            continue
        if not file.stem.isidentifier():
            raise SeederError(f"Invalid file name: '{file.name}'. Use letters, digits and '_'.")
        modules.append(importlib.import_module(f"{package}.{file.stem}"))
    return modules
