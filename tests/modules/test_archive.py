"""Test degli archivi zip, comprese le protezioni contro zip slip e zip bomb."""

from __future__ import annotations

import io
import zipfile

import pytest

from remige import UnsafePathError
from remige.modules.archive import ZipArchiver
from remige.modules.storage import MemoryStorage


@pytest.fixture
def storage() -> MemoryStorage:
    return MemoryStorage()


@pytest.fixture
def archiver(storage: MemoryStorage) -> ZipArchiver:
    return ZipArchiver(storage)


def metti_zip(storage: MemoryStorage, nome: str, contenuto: bytes) -> None:
    """Salva in ``in.zip`` un archivio con un solo file ``nome``."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(nome, contenuto)
    storage.put("in.zip", buffer.getvalue())


def test_crea_ed_estrai(storage: MemoryStorage, archiver: ZipArchiver) -> None:
    storage.put("report/gennaio.csv", "1")
    storage.put("report/sub/febbraio.csv", "2")

    creato = archiver.create("backup/report.zip", storage.files("report"), base="report")
    assert creato == "backup/report.zip"
    assert sorted(archiver.names(creato)) == ["gennaio.csv", "sub/febbraio.csv"]

    estratti = archiver.extract(creato, "ripristino")
    assert sorted(estratti) == ["ripristino/gennaio.csv", "ripristino/sub/febbraio.csv"]
    assert storage.get_text("ripristino/sub/febbraio.csv") == "2"


def test_zip_slip_rifiutato_senza_scrivere_nulla(storage: MemoryStorage, archiver: ZipArchiver) -> None:
    metti_zip(storage, "../../fuori.txt", b"attacco")
    with pytest.raises(UnsafePathError):
        archiver.extract("in.zip", "dest")
    assert storage.files() == ["in.zip"]


def test_zip_bomb_rifiutata(storage: MemoryStorage, archiver: ZipArchiver) -> None:
    metti_zip(storage, "grande.bin", b"\x00" * 10_000)  # si comprime in pochi byte
    with pytest.raises(UnsafePathError, match="dimensione massima"):
        archiver.extract("in.zip", max_bytes=1_000)
