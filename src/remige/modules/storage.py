"""Storage: leggere e scrivere file in una cartella dell'applicazione, in sicurezza.

Attivalo con :class:`StorageProvider` e chiedi uno :class:`Storage` nel costruttore::

    class Report:
        def __init__(self, storage: Storage) -> None:
            self.storage = storage

        def salva(self, nome: str, csv: str) -> None:
            self.storage.put(f"report/{nome}.csv", csv)

I percorsi sono sempre **relativi** alla cartella dello storage e scritti con ``/``.
Un percorso che prova a uscirne (``../segreti``, ``/etc/passwd``) solleva
:class:`~remige.exceptions.UnsafePathError`.

    =================  ===================================================
    ``STORAGE_DRIVER``   Implementazione
    =================  ===================================================
    ``local``            :class:`LocalStorage`: file su disco (default)
    ``memory``           :class:`MemoryStorage`: in memoria (test, prototipi)
    =================  ===================================================

Impostazioni: ``STORAGE_ROOT`` (default ``storage``), la cartella di ``local``.
"""

from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from pathlib import Path, PurePosixPath

from ..config import Config
from ..exceptions import ConfigError, UnsafePathError
from ..provider import ServiceProvider


def normalize_path(path: str) -> str:
    """Normalizza un percorso relativo (``a/./b`` -> ``a/b``) rifiutando quelli che escono dalla radice."""
    pure = PurePosixPath(path.replace("\\", "/"))
    if pure.is_absolute() or ".." in pure.parts or (pure.parts and pure.parts[0].endswith(":")):
        raise UnsafePathError(f"Percorso non consentito: '{path}'. Usa percorsi relativi, senza '..'.")
    normalized = "/".join(part for part in pure.parts if part not in ("", "."))
    if not normalized:
        raise UnsafePathError("Il percorso non può essere vuoto.")
    return normalized


class Storage(ABC):
    """Interfaccia dello storage dei file. I percorsi sono relativi e usano ``/``."""

    @abstractmethod
    def put(self, path: str, content: bytes | str) -> None:
        """Scrive un file (le cartelle intermedie vengono create). Il testo è salvato in UTF-8."""

    @abstractmethod
    def get(self, path: str) -> bytes:
        """Legge un file. Solleva ``FileNotFoundError`` se non esiste."""

    @abstractmethod
    def exists(self, path: str) -> bool:
        """``True`` se il file esiste."""

    @abstractmethod
    def delete(self, path: str) -> bool:
        """Elimina un file; ``True`` se esisteva."""

    @abstractmethod
    def files(self, directory: str = "") -> list[str]:
        """Tutti i file dentro ``directory`` (anche nelle sottocartelle), in ordine alfabetico."""

    def get_text(self, path: str, encoding: str = "utf-8") -> str:
        """Legge un file di testo."""
        return self.get(path).decode(encoding)


class LocalStorage(Storage):
    """File su disco, dentro la cartella ``root``."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()

    def path(self, path: str) -> Path:
        """Il percorso assoluto sul disco di ``path``, verificando che resti dentro ``root``."""
        full = (self.root / normalize_path(path)).resolve()
        if not full.is_relative_to(self.root):  # anche attraverso link simbolici
            raise UnsafePathError(f"Percorso non consentito: '{path}' esce dalla cartella dello storage.")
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
    """File in memoria: utile nei test e nei prototipi. Sicuro tra thread."""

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
    """Registra lo :class:`Storage` scelto da ``STORAGE_DRIVER`` (singleton)."""

    def register(self) -> None:
        self.app.singleton(Storage, storage_from_config)

    def boot(self) -> None:
        # Crea subito il servizio: un'impostazione sbagliata ferma l'avvio, non la prima richiesta.
        self.app.resolve(Storage)


def storage_from_config(config: Config) -> Storage:
    """Crea lo :class:`Storage` indicato dalle impostazioni ``STORAGE_*``."""
    driver = config.get_str("STORAGE_DRIVER", "local").lower()
    if driver == "local":
        return LocalStorage(config.get_path("STORAGE_ROOT", "storage"))
    if driver == "memory":
        return MemoryStorage()
    raise ConfigError(f"STORAGE_DRIVER '{driver}' non valido. Ammessi: local, memory.")
