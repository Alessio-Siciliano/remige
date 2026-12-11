"""Il :class:`SeederRunner`: trova i seeder nella cartella e li esegue in una transazione."""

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
from ..connection import Connection
from ..data import script
from ..data.files import SqlFiles
from ..data.importer import DataImporter
from ..database import Database
from ..schema import Schema
from .generator import SeederGenerator
from .seeder import Seeder, current_runner

#: il seeder eseguito da ``remige db:seed`` senza ``--class``.
DEFAULT_SEEDER = "DatabaseSeeder"

_CLASS_NAME = re.compile(r"^[A-Z][A-Za-z0-9]*$")

#: i modelli dei nuovi seeder (``make:seeder``); quelli in ``STUBS_PATH`` hanno la precedenza.
STUBS = Path(__file__).parent / "stubs"


class SeederRunner:
    """Esegue i seeder della cartella ``database/seeders`` (impostazione ``SEEDERS_PATH``).

    Ogni file è un modulo con una o più sottoclassi di :class:`Seeder`. La cartella si
    importa come un pacchetto, quindi un seeder può importare gli altri con
    ``from .utenti_seeder import UtentiSeeder``. I file che iniziano con ``_`` (come
    ``__init__.py``) sono ignorati.
    """

    def __init__(self, db: Connection, config: Config, database: Database) -> None:
        self.db = db
        self.database = database
        self.path = config.get_path("SEEDERS_PATH", "database/seeders")
        self.stubs_path = config.get_path("STUBS_PATH", "stubs")
        self.sql_path = config.get_path("IMPORTS_PATH", "database/imports")
        self._executed: list[str] = []
        self._running: list[str] = []  # la pila dei seeder in corso: l'ultimo è quello che fallisce

    def seeders(self) -> dict[str, type[Seeder]]:
        """I seeder nella cartella: ``{nome della classe: classe}``."""
        found: dict[str, type[Seeder]] = {}
        for module in _import_folder(self.path):
            for obj in vars(module).values():
                if inspect.isclass(obj) and issubclass(obj, Seeder) and obj.__module__ == module.__name__:
                    if obj.__name__ in found:
                        raise SeederError(f"Due seeder si chiamano '{obj.__name__}' in {self.path}.")
                    found[obj.__name__] = obj
        return found

    def seed(self, name: str = DEFAULT_SEEDER) -> list[str]:
        """Esegue il seeder ``name`` (e quelli che chiama) in un'unica transazione.

        Returns:
            I seeder eseguiti, in ordine.

        Raises:
            SeederError: se il seeder non esiste o fallisce; in quel caso non resta nulla.
        """
        classes = self.seeders()
        if name not in classes:
            raise SeederError(
                f"Seeder '{name}' non trovato in {self.path}. Crealo con `remige make:seeder {name}`."
            )
        self._executed, self._running = [], []
        token = current_runner.set(self)
        try:
            self.run_class(classes[name])
            self.db.commit()
        except Exception as exc:
            self.db.rollback()
            failed = self._running[-1] if self._running else name
            raise SeederError(f"Il seeder '{failed}' è fallito: {exc}") from exc
        finally:
            current_runner.reset(token)
        return list(self._executed)

    def run_class(self, seeder: type[Seeder]) -> None:
        """Costruisce il seeder con le sue dipendenze e lo esegue."""
        self._executed.append(seeder.__name__)
        self._running.append(seeder.__name__)
        resolve(seeder).run()
        self._running.pop()

    def run_sql_file(self, path: str | Path, dialect: str | None = None) -> int:
        """Esegue un file SQL, o tutti i ``.sql`` di una cartella in ordine di nome, dentro la
        transazione dei seeder; restituisce le istruzioni eseguite.

        Un percorso relativo si cerca nella cartella dei seeder e poi in quella dei file da
        importare (``IMPORTS_PATH``, default ``database/imports``). Se un file dice di
        essere per un altro database (intestazione ``-- remige: dialect=...`` o ``dialect``),
        si ferma prima di eseguire qualcosa, anche degli altri file della cartella.
        """
        wanted = Path(path)
        if wanted.is_absolute():
            found = wanted if wanted.exists() else None
            missing = f"Il file SQL '{wanted}' non esiste."
        else:
            found = next(
                (place for place in (self.path / wanted, self.sql_path / wanted) if place.exists()), None
            )
            missing = f"Il file SQL '{path}' non esiste in {self.path} né in {self.sql_path}."
        if found is None:
            raise SeederError(missing)
        files = SqlFiles.sql_files(found) if found.is_dir() else [found]
        if not files:
            raise SeederError(f"Nessun file .sql nella cartella '{found}'.")
        scripts = [(file.name, file.read_text(encoding="utf-8")) for file in files]
        importer = DataImporter(self.db, self.database.scheme)
        try:
            for name, sql in scripts:
                importer.check_dialect(sql, dialect, name)
        except DataTransferError as exc:
            raise SeederError(str(exc)) from exc
        count = 0
        for _, sql in scripts:
            for statement in script.executable(script.split_statements(sql)):
                self.db.execute(statement)
                count += 1
        return count

    def make(self, name: str, tables: Sequence[str] | None = None) -> Path:
        """Crea il file di un nuovo seeder, es. ``make("UtentiSeeder")`` → ``utenti_seeder.py``.

        Con ``tables`` il seeder contiene le righe di quelle tabelle, lette dal database
        (``make:seeder Nome --from-table tabella``).
        """
        if not _CLASS_NAME.match(name):
            raise SeederError(f"Nome '{name}' non valido: usa il nome della classe, es. UtentiSeeder.")
        file = self.path / f"{_snake(name)}.py"
        if file.exists():
            raise SeederError(f"Il seeder '{file}' esiste già.")
        self.path.mkdir(parents=True, exist_ok=True)
        package = self.path / "__init__.py"
        if not package.exists():  # così mypy e gli editor risolvono `from .utenti_seeder import ...`
            package.write_text('"""I seeder del database: `remige db:seed`."""\n', encoding="utf-8")
        if tables:
            source = Schema(self.db, self.database.scheme).dialect
            try:
                content = SeederGenerator(self.db, source, list(tables)).source_code(name)
            except MigrationError as exc:
                raise SeederError(str(exc)) from exc
        else:
            stub = "seeder.database.stub" if name == DEFAULT_SEEDER else "seeder.stub"
            custom = self.stubs_path / stub
            template = (custom if custom.is_file() else STUBS / stub).read_text(encoding="utf-8")
            content = re.sub(r"\{\{\s*class\s*\}\}", name, template)
        file.write_text(content, encoding="utf-8")
        return file


def _snake(name: str) -> str:
    """``UtentiSeeder`` → ``utenti_seeder``."""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def _import_folder(path: Path) -> list[types.ModuleType]:
    """Importa i file della cartella come moduli di un pacchetto, rileggendoli ogni volta."""
    if not path.is_dir():
        return []
    package = "remige_seeders_" + hashlib.sha1(str(path.resolve()).encode()).hexdigest()[:12]  # noqa: S324
    for key in [key for key in sys.modules if key == package or key.startswith(package + ".")]:
        del sys.modules[key]  # i file potrebbero essere cambiati: si rileggono
    module = types.ModuleType(package)
    module.__path__ = [str(path)]
    sys.modules[package] = module
    importlib.invalidate_caches()
    modules: list[types.ModuleType] = []
    for file in sorted(path.glob("*.py")):
        if file.name.startswith("_"):
            continue
        if not file.stem.isidentifier():
            raise SeederError(f"Nome di file non valido: '{file.name}'. Usa lettere, cifre e '_'.")
        modules.append(importlib.import_module(f"{package}.{file.stem}"))
    return modules
