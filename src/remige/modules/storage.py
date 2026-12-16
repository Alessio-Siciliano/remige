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

Settings: ``STORAGE_ROOT`` (default ``storage``), the folder of the files. A relative path is
relative to the folder the application runs from.
"""

from __future__ import annotations

from pathlib import Path

from ..exceptions import UnsafePathError
from ..provider import ServiceProvider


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

    def get_bytes(self, path: str) -> bytes:
        """Read a file as bytes. Raises ``FileNotFoundError`` if it doesn't exist."""
        return self.path(path).read_bytes()

    def get_text(self, path: str, encoding: str = "utf-8") -> str:
        """Read a file as text. Raises ``FileNotFoundError`` if it doesn't exist."""
        return self.get_bytes(path).decode(encoding)

    def exists(self, path: str) -> bool:
        """``True`` if the file exists."""
        return self.path(path).is_file()

    def delete(self, path: str) -> bool:
        """Delete a file; ``True`` if it existed."""
        full = self.path(path)
        if not full.is_file():
            return False
        full.unlink()
        return True

    def files(self, directory: str = "") -> list[str]:
        """All the files inside ``directory`` (subfolders included), sorted."""
        base = self.path(directory) if directory else self.root
        if not base.is_dir():
            return []
        return sorted(p.relative_to(self.root).as_posix() for p in base.rglob("*") if p.is_file())


class StorageProvider(ServiceProvider):
    """Registers the :class:`Storage` on the ``STORAGE_ROOT`` folder (singleton)."""

    def register(self) -> None:
        root = self.app.config.get_path("STORAGE_ROOT", "storage")
        self.app.singleton(Storage, lambda: Storage(root))
