"""The folders of the SQL files: one for those to import, one for those exported.

- ``database/imports`` (setting ``IMPORTS_PATH``): the files to load. ``remige db:import``,
  ``schema:import --file`` and ``Seeder.run_sql_file`` read from here.
- ``database/exports`` (setting ``EXPORTS_PATH``): the generated files. ``remige db:export``
  and ``migrate --pretend --output`` write here.

A relative path is taken inside the folder; one that starts with ``./`` or ``../``, or
an absolute one, is taken as it is.

.. code-block:: python

    files = SqlFiles(config)
    files.import_path_of("customers.sql")  # database/imports/customers.sql
    files.import_path_of("catalog")        # database/imports/catalog (a folder)
    files.export_path_of("backup.sql")     # database/exports/backup.sql
    files.export_path_of("./backup.sql")   # backup.sql, in the current folder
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

#: a path that starts like this begins at the current folder, not at the one of the SQL files.
_HERE = ("./", "../", ".\\", "..\\")


class SqlFiles:
    """Finds, reads and writes the SQL files in the import and export folders."""

    def __init__(self, config: Config) -> None:
        self.import_path = config.get_path("IMPORTS_PATH", "database/imports")
        self.export_path = config.get_path("EXPORTS_PATH", "database/exports")

    def import_path_of(self, name: str | Path) -> Path:
        """``name`` inside the imports folder (unless it is absolute or starts with ``./``)."""
        return _resolve(name, self.import_path)

    def export_path_of(self, name: str | Path) -> Path:
        """``name`` inside the exports folder (unless it is absolute or starts with ``./``)."""
        return _resolve(name, self.export_path)

    def export_file(self, now: datetime | None = None, folder: bool = False) -> Path:
        """The file (or with ``folder`` the folder) of an export without a name: ``export_<date>_<time>``."""
        now = now or datetime.now()
        name = f"export_{now:%Y_%m_%d_%H%M%S}"
        return self.export_path / (name if folder else f"{name}.sql")

    def write(self, file: Path, lines: Iterable[str]) -> None:
        """Writes the lines to ``file`` through a ``.tmp``: if something fails, no half-written file."""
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
        """Writes several files to a new folder; if something fails, the folder isn't there.

        Raises:
            DataTransferError: if the folder already exists (an export doesn't overwrite another one).
        """
        if folder.exists():
            raise DataTransferError(f"The folder '{folder}' already exists: choose another name.")
        temporary = folder.with_name(folder.name + ".tmp")
        shutil.rmtree(temporary, ignore_errors=True)  # what is left of an interrupted export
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

    def to_import(self, name: str | Path | None) -> list[Path]:
        """The files that ``remige db:import [name]`` runs, in order.

        - no name: the ``.sql`` files of the imports folder;
        - a folder: its ``.sql`` files, in name order;
        - a file: it must end in ``.sql``.

        Raises:
            DataTransferError: if there is nothing to import, or the file isn't a ``.sql`` file.
        """
        path = self.import_path if name is None else self.import_path_of(name)
        if path.is_dir():
            files = _sql_files(path)
            if not files:
                raise DataTransferError(f"No .sql files in the folder '{path}'.")
            return files
        if not path.is_file():
            what = "folder" if name is None else "file"
            raise DataTransferError(f"The {what} '{path}' doesn't exist.")
        if path.suffix != ".sql":
            raise DataTransferError(f"'{path}' isn't a .sql file.")
        return [path]


def _sql_files(folder: Path) -> list[Path]:
    """The ``.sql`` files of a folder (not of its subfolders), in name order.

    For ``db:import`` of a folder and for the seeders' ``run_sql_file``.
    """
    return sorted(file for file in folder.iterdir() if file.suffix == ".sql" and file.is_file())


def _resolve(name: str | Path, folder: Path) -> Path:
    path = Path(name)
    text = str(name)
    if path.is_absolute() or text in (".", "..") or text.startswith(_HERE):
        return path
    return folder / path
