"""Il :class:`SeederRunner`: trova i seeder nella cartella e li esegue in una transazione."""

from __future__ import annotations

import hashlib
import importlib
import inspect
import re
import sys
import types
from pathlib import Path

from ....config import Config
from ....container import resolve
from ....exceptions import SeederError
from ..connection import Connection
from .seeder import Seeder, current_runner

#: il seeder eseguito da ``remige db:seed`` senza ``--class``.
DEFAULT_SEEDER = "DatabaseSeeder"

_CLASS_NAME = re.compile(r"^[A-Z][A-Za-z0-9]*$")

_STUB = '''"""Seeder: {name}."""

from remige.modules.database import Connection, Seeder


class {name}(Seeder):
    def __init__(self, db: Connection) -> None:
        self.db = db

    def run(self) -> None:
        self.db.execute("...")
'''

_DATABASE_STUB = '''"""Il seeder principale: `remige db:seed` esegue questo."""

from remige.modules.database import Seeder

# from .utenti_seeder import UtentiSeeder


class DatabaseSeeder(Seeder):
    def run(self) -> None:
        # self.call(UtentiSeeder)
        pass
'''


class SeederRunner:
    """Esegue i seeder della cartella ``database/seeders`` (impostazione ``SEEDERS_PATH``).

    Ogni file è un modulo con una o più sottoclassi di :class:`Seeder`. La cartella si
    importa come un pacchetto, quindi un seeder può importare gli altri con
    ``from .utenti_seeder import UtentiSeeder``. I file che iniziano con ``_`` (come
    ``__init__.py``) sono ignorati.
    """

    def __init__(self, db: Connection, config: Config) -> None:
        self.db = db
        self.path = config.get_path("SEEDERS_PATH", "database/seeders")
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

    def make(self, name: str) -> Path:
        """Crea il file di un nuovo seeder, es. ``make("UtentiSeeder")`` → ``utenti_seeder.py``."""
        if not _CLASS_NAME.match(name):
            raise SeederError(f"Nome '{name}' non valido: usa il nome della classe, es. UtentiSeeder.")
        file = self.path / f"{_snake(name)}.py"
        if file.exists():
            raise SeederError(f"Il seeder '{file}' esiste già.")
        self.path.mkdir(parents=True, exist_ok=True)
        package = self.path / "__init__.py"
        if not package.exists():  # così mypy e gli editor risolvono `from .utenti_seeder import ...`
            package.write_text('"""I seeder del database: `remige db:seed`."""\n', encoding="utf-8")
        content = _DATABASE_STUB if name == DEFAULT_SEEDER else _STUB.format(name=name)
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
