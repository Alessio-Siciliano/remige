"""Archivi zip: creare ed estrarre archivi dentro lo storage, in sicurezza.

:class:`ZipArchiver` è una classe concreta: non va registrata. Basta attivare
lo storage (:class:`~remige.modules.storage.StorageProvider`) e chiederla nel costruttore::

    class Backup:
        def __init__(self, archiver: ZipArchiver) -> None:
            self.archiver = archiver

        def esegui(self) -> None:
            self.archiver.create("backup/report.zip", ["report/gennaio.csv", "report/febbraio.csv"])

L'estrazione controlla ogni file dell'archivio: un nome che prova a uscire dalla
cartella di destinazione (attacco *zip slip*) solleva
:class:`~remige.exceptions.UnsafePathError`, e un archivio che si espande oltre
``max_bytes`` (*zip bomb*) viene rifiutato.
"""

from __future__ import annotations

import io
import zipfile
from collections.abc import Iterable

from ..exceptions import UnsafePathError
from .storage import Storage, normalize_path

#: dimensione massima predefinita dei file estratti da un archivio: 100 MB.
DEFAULT_MAX_BYTES = 100 * 1024 * 1024


class ZipArchiver:
    """Crea ed estrae archivi zip, leggendo e scrivendo i file nello :class:`Storage`."""

    def __init__(self, storage: Storage) -> None:
        self.storage = storage

    def create(self, destination: str, files: Iterable[str], base: str = "") -> str:
        """Crea l'archivio ``destination`` con i ``files`` dello storage.

        Args:
            destination: dove salvare lo zip, nello storage.
            files: i file da includere, percorsi dello storage.
            base: se indicato, i nomi nell'archivio sono relativi a questa cartella
                (``base="report"``: ``report/gennaio.csv`` diventa ``gennaio.csv``).

        Returns:
            Il percorso dell'archivio creato.
        """
        prefix = normalize_path(base) + "/" if base else ""
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in files:
                name = normalize_path(path)
                arcname = name.removeprefix(prefix) if prefix and name.startswith(prefix) else name
                archive.writestr(arcname, self.storage.get(name))
        self.storage.put(destination, buffer.getvalue())
        return normalize_path(destination)

    def names(self, archive: str) -> list[str]:
        """I nomi dei file contenuti nell'archivio."""
        with zipfile.ZipFile(io.BytesIO(self.storage.get(archive))) as zf:
            return [info.filename for info in zf.infolist() if not info.is_dir()]

    def extract(self, archive: str, destination: str = "", max_bytes: int = DEFAULT_MAX_BYTES) -> list[str]:
        """Estrae l'archivio nella cartella ``destination`` dello storage.

        Args:
            archive: il percorso dello zip nello storage.
            destination: la cartella in cui estrarre (default: la radice dello storage).
            max_bytes: dimensione massima totale dei file estratti.

        Returns:
            I percorsi dei file estratti.

        Raises:
            UnsafePathError: se un file dell'archivio prova a uscire da ``destination``,
                o se l'archivio supera ``max_bytes``.
        """
        prefix = normalize_path(destination) + "/" if destination else ""
        extracted: list[str] = []
        total = 0
        with zipfile.ZipFile(io.BytesIO(self.storage.get(archive))) as zf:
            members = [info for info in zf.infolist() if not info.is_dir()]
            # Primo controllo su tutti i nomi, prima di scrivere qualsiasi file.
            targets = [(info, prefix + normalize_path(info.filename)) for info in members]
            for info, target in targets:
                with zf.open(info) as source:
                    data = source.read(max_bytes - total + 1)  # mai più di quanto consentito
                total += len(data)
                if total > max_bytes:
                    raise UnsafePathError(
                        f"L'archivio '{archive}' supera la dimensione massima consentita ({max_bytes} byte)."
                    )
                self.storage.put(target, data)
                extracted.append(target)
        return extracted
