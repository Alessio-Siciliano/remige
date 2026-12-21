"""Storage: read and write files in a folder of the application, safely.

Turn it on with :class:`StorageProvider` and ask for a :class:`Storage` in the constructor::

    class Report:
        def __init__(self, storage: Storage) -> None:
            self.storage = storage

        def save(self, name: str, csv: str) -> None:
            self.storage.put(f"reports/{name}.csv", csv)

Paths are always **relative** to the storage folder and written with ``/``.
A path that tries to escape it (``../secrets``, ``/etc/passwd``) raises
:class:`~remige.exceptions.UnsafePathError`.

To read, open, move or delete a file, ask for its path and use Python::

    file = storage.path("imports/old.csv")   # a pathlib.Path inside the folder
    text = file.read_text()
    file.unlink(missing_ok=True)

Settings: ``STORAGE_ROOT`` (default ``storage``), the folder of the files. A relative path is
relative to the folder the application runs from.
"""

from __future__ import annotations

import csv
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

from ..exceptions import UnsafePathError
from ..provider import ServiceProvider

__all__ = ["Storage", "StorageProvider"]


class Storage:
    """The application's files, inside the ``root`` folder. Paths are relative and use ``/``."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()

    def path(self, path: str) -> Path:
        """The absolute path on disk of ``path``, refusing those outside the storage folder."""
        full = (self.root / path).resolve()  # resolves "..", and symbolic links too
        if full == self.root or not full.is_relative_to(self.root):
            raise UnsafePathError(f"Path not allowed: '{path}' is outside the storage folder.")
        return full

    def put(self, path: str, content: bytes | str) -> None:
        """Write a file (the intermediate folders are created). Text is saved as UTF-8."""
        full = self.path(path)
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)

    def files(self, directory: str = "") -> list[str]:
        """All the files inside ``directory`` (subfolders included), sorted."""
        base = self.path(directory) if directory else self.root
        if not base.is_dir():
            return []
        return sorted(p.relative_to(self.root).as_posix() for p in base.rglob("*") if p.is_file())

    def read_csv(
        self, path: str, *, delimiter: str = ",", encoding: str = "utf-8-sig"
    ) -> list[dict[str, str]]:
        """The rows of a CSV file, as dictionaries with the names of the header as keys.

        The values are text; a row with fewer values gets ``""`` for the missing ones. The
        default encoding reads UTF-8 with or without the BOM that Excel sometimes adds.

        Raises:
            FileNotFoundError: if the file doesn't exist.
            ValueError: if the file isn't text in ``encoding``, or a row has more values than
                the header has columns.
        """
        try:
            with self.path(path).open(newline="", encoding=encoding) as file:
                reader = csv.DictReader(file, delimiter=delimiter, restval="")
                rows: list[dict[str, str]] = []
                for row in reader:
                    if None in row:  # the values beyond the header
                        raise ValueError(
                            f"'{path}', line {reader.line_num}: more values than the columns of the header."
                        )
                    rows.append(row)
                return rows
        except UnicodeDecodeError:
            name = "utf-8" if encoding.lower() == "utf-8-sig" else encoding
            hint = ' If it comes from Excel, try encoding="cp1252".' if name.lower().startswith("utf") else ""
            raise ValueError(f"'{path}' is not {name} text.{hint}") from None

    def write_csv(
        self,
        path: str,
        rows: Iterable[Mapping[str, object]],
        *,
        fieldnames: Sequence[str] | None = None,
        delimiter: str = ",",
        encoding: str = "utf-8",
        escape_formulas: bool = False,
    ) -> None:
        """Write ``rows`` to a CSV file, header first; the folders are created, the file overwritten.

        The header is ``fieldnames`` or, if omitted, the keys of the first row. A row without a
        column gets an empty value; with no rows and no ``fieldnames`` the file is empty.

        ``escape_formulas=True`` is for a file people open in Excel, LibreOffice or Google
        Sheets: a text that starts with ``=``, ``+``, ``-``, ``@``, a tab or a carriage return
        would run there as a formula, so it gets a ``'`` in front (``'=SUM(A1)``), header
        included. Numbers and other values stay as they are.

        Raises:
            ValueError: if a row has a column that isn't in the header (nothing is written).
        """
        rows = list(rows)
        header = list(fieldnames) if fieldnames is not None else list(rows[0]) if rows else []
        for number, row in enumerate(rows, start=1):
            extra = [str(key) for key in row if key not in header]
            if extra:
                raise ValueError(
                    f"'{path}': row {number} has columns that aren't in the header: {', '.join(extra)}."
                )
        file = self.path(path)
        file.parent.mkdir(parents=True, exist_ok=True)
        cell = _not_a_formula if escape_formulas else _as_is
        with file.open("w", newline="", encoding=encoding) as out:
            writer = csv.writer(out, delimiter=delimiter)
            if header:
                writer.writerow([cell(name) for name in header])
            writer.writerows([cell(row.get(name, "")) for name in header] for row in rows)


#: what a spreadsheet reads as the start of a formula (OWASP, "CSV Injection").
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def _not_a_formula(value: object) -> object:
    """A text that a spreadsheet would run as a formula, with a ``'`` in front: shown as text."""
    if isinstance(value, str) and value.startswith(_FORMULA_START):
        return "'" + value
    return value


def _as_is(value: object) -> object:
    return value


class StorageProvider(ServiceProvider):
    """Registers the :class:`Storage` on the ``STORAGE_ROOT`` folder (singleton)."""

    def register(self) -> None:
        root = self.app.config.get_path("STORAGE_ROOT", "storage")
        self.app.singleton(Storage, lambda: Storage(root))
