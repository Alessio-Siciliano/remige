"""Le cartelle dei file SQL: una per quelli da importare, una per quelli esportati.

- ``database/imports`` (impostazione ``IMPORTS_PATH``): i file da caricare. Da qui
  leggono ``remige db:import``, ``schema:import --file`` e ``Seeder.run_sql_file``.
- ``database/exports`` (impostazione ``EXPORTS_PATH``): i file generati. Qui scrivono
  ``remige db:export`` e ``migrate --pretend --output``.

Un percorso relativo vale dentro la cartella; uno che inizia con ``./`` o ``../``, o
assoluto, vale così com'è.

.. code-block:: python

    files = SqlFiles(config)
    files.import_path_of("clienti.sql")    # database/imports/clienti.sql
    files.import_path_of("catalogo")       # database/imports/catalogo (una cartella)
    files.export_path_of("backup.sql")     # database/exports/backup.sql
    files.export_path_of("./backup.sql")   # backup.sql, nella cartella corrente
    files.export_file()                    # database/exports/export_2026_12_11_153000.sql
    files.export_file(folder=True)         # database/exports/export_2026_12_11_153000/
"""

from __future__ import annotations

import shutil
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path

from ....config import Config
from ....exceptions import DataTransferError

#: un percorso che inizia così parte dalla cartella corrente, non da quella dei file SQL.
_HERE = ("./", "../", ".\\", "..\\")


class SqlFiles:
    """Trova, legge e scrive i file SQL nelle cartelle di import e di export."""

    def __init__(self, config: Config) -> None:
        self.import_path = config.get_path("IMPORTS_PATH", "database/imports")
        self.export_path = config.get_path("EXPORTS_PATH", "database/exports")

    def import_path_of(self, name: str | Path) -> Path:
        """``name`` dentro la cartella degli import (se non è assoluto e non inizia con ``./``)."""
        return _resolve(name, self.import_path)

    def export_path_of(self, name: str | Path) -> Path:
        """``name`` dentro la cartella degli export (se non è assoluto e non inizia con ``./``)."""
        return _resolve(name, self.export_path)

    def export_file(self, now: datetime | None = None, folder: bool = False) -> Path:
        """Il file (o con ``folder`` la cartella) di un export senza nome: ``export_<data>_<ora>``."""
        now = now or datetime.now()
        name = f"export_{now:%Y_%m_%d_%H%M%S}"
        return self.export_path / (name if folder else f"{name}.sql")

    def write(self, file: Path, lines: Iterable[str]) -> None:
        """Scrive le righe in ``file`` passando da un ``.tmp``: se qualcosa fallisce, nessun file a metà."""
        file.parent.mkdir(parents=True, exist_ok=True)
        temporary = file.with_name(file.name + ".tmp")
        try:
            with temporary.open("w", encoding="utf-8") as output:
                for line in lines:
                    output.write(line + "\n")
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
        temporary.replace(file)

    def write_folder(self, folder: Path, files: Iterable[tuple[str, Iterable[str]]]) -> list[Path]:
        """Scrive più file in una cartella nuova; se qualcosa fallisce, la cartella non c'è.

        Raises:
            DataTransferError: se la cartella esiste già (un export non ne sovrascrive un altro).
        """
        if folder.exists():
            raise DataTransferError(f"La cartella '{folder}' esiste già: scegli un altro nome.")
        temporary = folder.with_name(folder.name + ".tmp")
        shutil.rmtree(temporary, ignore_errors=True)  # i resti di un export interrotto
        temporary.mkdir(parents=True)
        written: list[str] = []
        try:
            for name, lines in files:
                with (temporary / name).open("w", encoding="utf-8") as output:
                    for line in lines:
                        output.write(line + "\n")
                written.append(name)
        except BaseException:
            shutil.rmtree(temporary, ignore_errors=True)
            raise
        temporary.rename(folder)
        return [folder / name for name in written]

    @staticmethod
    def sql_files(folder: Path) -> list[Path]:
        """I file ``.sql`` di una cartella (non delle sottocartelle), in ordine di nome."""
        return sorted(file for file in folder.iterdir() if file.suffix == ".sql" and file.is_file())

    def to_import(self, name: str | Path | None) -> list[Path]:
        """I file che ``remige db:import [name]`` esegue, in ordine.

        - nessun nome: i ``.sql`` della cartella degli import;
        - una cartella: i suoi ``.sql``, in ordine di nome;
        - un file: deve finire in ``.sql``.

        Raises:
            DataTransferError: se non c'è nulla da importare, o il file non è un ``.sql``.
        """
        path = self.import_path if name is None else self.import_path_of(name)
        if path.is_dir():
            files = self.sql_files(path)
            if not files:
                raise DataTransferError(f"Nessun file .sql nella cartella '{path}'.")
            return files
        if not path.is_file():
            what = "La cartella" if name is None else "Il file"
            raise DataTransferError(f"{what} '{path}' non esiste.")
        if path.suffix != ".sql":
            raise DataTransferError(f"'{path}' non è un file .sql.")
        return [path]


def _resolve(name: str | Path, folder: Path) -> Path:
    path = Path(name)
    text = str(name)
    if path.is_absolute() or text in (".", "..") or text.startswith(_HERE):
        return path
    return folder / path
