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

    =================  ===================================================
    ``STORAGE_DRIVER``   Implementation
    =================  ===================================================
    ``local``            :class:`LocalStorage`: files on disk (default)
    ``memory``           :class:`MemoryStorage`: in memory (tests, prototypes)
    =================  ===================================================

Settings: ``STORAGE_ROOT`` (default ``storage``), the folder of ``local``.
"""

from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from pathlib import Path, PurePosixPath

from ..config import Config
from ..exceptions import ConfigError, UnsafePathError
from ..provider import ServiceProvider


def normalize_path(path: str) -> str:
    """Normalize a relative path (``a/./b`` -> ``a/b``), refusing those that escape the root."""
    pure = PurePosixPath(path.replace("\\", "/"))
    if pure.is_absolute() or ".." in pure.parts or (pure.parts and pure.parts[0].endswith(":")):
        raise UnsafePathError(f"Path not allowed: '{path}'. Use relative paths, without '..'.")
    normalized = "/".join(part for part in pure.parts if part not in ("", "."))
    if not normalized:
        raise UnsafePathError("The path can't be empty.")
    return normalized


class Storage(ABC):
    """The interface of the file storage. Paths are relative and use ``/``."""

    @abstractmethod
    def put(self, path: str, content: bytes | str) -> None:
        """Write a file (the intermediate folders are created). Text is saved as UTF-8."""

    @abstractmethod
    def get(self, path: str) -> bytes:
        """Read a file. Raises ``FileNotFoundError`` if it doesn't exist."""

    @abstractmethod
    def exists(self, path: str) -> bool:
        """``True`` if the file exists."""

    @abstractmethod
    def delete(self, path: str) -> bool:
        """Delete a file; ``True`` if it existed."""

    @abstractmethod
    def files(self, directory: str = "") -> list[str]:
        """All the files inside ``directory`` (subfolders included), sorted."""

    def get_text(self, path: str, encoding: str = "utf-8") -> str:
        """Read a text file."""
        return self.get(path).decode(encoding)


class LocalStorage(Storage):
    """Files on disk, inside the ``root`` folder."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()

    def path(self, path: str) -> Path:
        """The absolute path on disk of ``path``, checking that it stays inside ``root``."""
        full = (self.root / normalize_path(path)).resolve()
        if not full.is_relative_to(self.root):  # through symbolic links too
            raise UnsafePathError(f"Path not allowed: '{path}' leaves the storage folder.")
        return full

    def put(self, path: str, content: bytes | str) -> None:
        full = self.path(path)
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)

    def get(self, path: str) -> bytes:
        return self.path(path).read_bytes()

    def exists(self, path: str) -> bool:
        return self.path(path).is_file()

    def delete(self, path: str) -> bool:
        full = self.path(path)
        if not full.is_file():
            return False
        full.unlink()
        return True

    def files(self, directory: str = "") -> list[str]:
        base = self.path(directory) if directory else self.root
        if not base.is_dir():
            return []
        return sorted(p.relative_to(self.root).as_posix() for p in base.rglob("*") if p.is_file())


class MemoryStorage(Storage):
    """Files in memory: useful in tests and prototypes. Thread-safe."""

    def __init__(self) -> None:
        self._files: dict[str, bytes] = {}
        self._lock = threading.Lock()

    def put(self, path: str, content: bytes | str) -> None:
        data = content.encode("utf-8") if isinstance(content, str) else bytes(content)
        with self._lock:
            self._files[normalize_path(path)] = data

    def get(self, path: str) -> bytes:
        key = normalize_path(path)
        with self._lock:
            if key not in self._files:
                raise FileNotFoundError(path)
            return self._files[key]

    def exists(self, path: str) -> bool:
        with self._lock:
            return normalize_path(path) in self._files

    def delete(self, path: str) -> bool:
        with self._lock:
            return self._files.pop(normalize_path(path), None) is not None

    def files(self, directory: str = "") -> list[str]:
        prefix = normalize_path(directory) + "/" if directory else ""
        with self._lock:
            return sorted(name for name in self._files if name.startswith(prefix))


class StorageProvider(ServiceProvider):
    """Registers the :class:`Storage` chosen by ``STORAGE_DRIVER`` (singleton)."""

    def register(self) -> None:
        self.app.singleton(Storage, storage_from_config)

    def boot(self) -> None:
        # Build the service now: a wrong setting stops the startup, not the first request.
        self.app.resolve(Storage)


def storage_from_config(config: Config) -> Storage:
    """Build the :class:`Storage` chosen by the ``STORAGE_*`` settings."""
    driver = config.get_str("STORAGE_DRIVER", "local").lower()
    if driver == "local":
        return LocalStorage(config.get_path("STORAGE_ROOT", "storage"))
    if driver == "memory":
        return MemoryStorage()
    raise ConfigError(f"Invalid STORAGE_DRIVER '{driver}'. Allowed: local, memory.")
