"""The folders of the SQL files: one for those to import, one for those exported.

- ``database/imports`` (setting ``IMPORTS_PATH``): the files to load. ``remige db:import``,
  ``schema:import --file`` and ``Seeder.run_sql_file`` read from here.
- ``storage/exports``, the ``exports`` folder inside ``STORAGE_ROOT`` (setting ``EXPORTS_PATH``):
  the generated files. ``remige db:export`` and ``migrate --pretend --output`` write here.

A relative path is taken inside the folder; one that starts with ``./`` or ``../``, or
an absolute one, is taken as it is.

.. code-block:: python

    files = SqlFiles(config)
    files.import_path_of("customers.sql")  # database/imports/customers.sql
    files.import_path_of("catalog")        # database/imports/catalog (a folder)
    files.export_path_of("backup.sql")     # storage/exports/backup.sql
    files.export_path_of("./backup.sql")   # backup.sql, in the current folder
    files.export_file()                    # storage/exports/export_2026_12_11_153000.sql
    files.export_file(folder=True)         # storage/exports/export_2026_12_11_153000/
"""

from __future__ import annotations

import os
import shutil
import tempfile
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
        storage = config.get_path("STORAGE_ROOT", "storage")
        self.export_path = config.get_path("EXPORTS_PATH", storage / "exports")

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

    def write(self, file: Path, lines: Iterable[str], *, overwrite: bool = False) -> None:
        """Writes the lines to ``file``, whole or not at all, readable only by its owner.

        The lines go into a new temporary file of the same folder (never one already there, nor
        a link someone put in its place), which takes the place of ``file`` only at the end.

        Raises:
            DataTransferError: if ``file`` already exists and ``overwrite`` is ``False``.
        """
        file.parent.mkdir(parents=True, exist_ok=True)
        if not overwrite and os.path.lexists(file):
            raise _exists(file)
        handle, temporary = tempfile.mkstemp(dir=file.parent, prefix=f".{file.name}.", suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as output:
                for line in lines:
                    output.write(line + "\n")
            if not overwrite:
                try:  # the name is claimed atomically: nobody's file is replaced in the meantime
                    os.close(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL))
                except FileExistsError:
                    raise _exists(file) from None
            os.replace(temporary, file)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise

    def write_folder(self, folder: Path, files: Iterable[tuple[str, Iterable[str]]]) -> list[Path]:
        """Writes several files to a new folder; if something fails, the folder isn't there.

        Raises:
            DataTransferError: if the folder already exists (an export doesn't overwrite another one).
        """
        if folder.exists():
            raise DataTransferError(f"The folder '{folder}' already exists: choose another name.")
        folder.parent.mkdir(parents=True, exist_ok=True)
        # a new folder, never one already there with a fixed name (it may be someone else's)
        temporary = Path(tempfile.mkdtemp(dir=folder.parent, prefix=f".{folder.name}.", suffix=".tmp"))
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


def _exists(file: Path) -> DataTransferError:
    return DataTransferError(f"'{file}' already exists: choose another name, or pass --overwrite.")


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
