"""Test dello storage: il contratto comune alle implementazioni, le protezioni sui percorsi e il provider."""

from __future__ import annotations

from pathlib import Path

import pytest

from remige import Application, Config, ConfigError, StorageProvider, UnsafePathError
from remige.modules.archive import ZipArchiver
from remige.modules.storage import LocalStorage, MemoryStorage, Storage, normalize_path, storage_from_config


@pytest.fixture(params=["local", "memory"])
def storage(request: pytest.FixtureRequest, tmp_path: Path) -> Storage:
    """Ogni implementazione di Storage: i test del contratto girano su tutte."""
    if request.param == "local":
        return LocalStorage(str(tmp_path))
    return MemoryStorage()


# --- il contratto: gli stessi test per ogni implementazione ------------------------------


def test_scrivi_leggi_elimina(storage: Storage) -> None:
    storage.put("report/gennaio.csv", "a;b\n1;2\n")
    storage.put("report/2026/febbraio.bin", b"\x00\x01")

    assert storage.exists("report/gennaio.csv")
    assert storage.get_text("report/gennaio.csv") == "a;b\n1;2\n"
    assert storage.get("report/./2026/febbraio.bin") == b"\x00\x01"
    assert storage.files("report") == ["report/2026/febbraio.bin", "report/gennaio.csv"]
    assert storage.delete("report/gennaio.csv")
    assert not storage.delete("report/gennaio.csv")
    with pytest.raises(FileNotFoundError):
        storage.get("report/gennaio.csv")


def test_files_di_una_cartella_inesistente(storage: Storage) -> None:
    assert storage.files("mancante") == []


@pytest.mark.parametrize("percorso", ["../fuori.txt", "/etc/passwd", "a/../../fuori.txt", "C:/windows", ""])
def test_percorsi_non_consentiti(storage: Storage, percorso: str) -> None:
    with pytest.raises(UnsafePathError):
        storage.put(percorso, "x")


# --- LocalStorage ---------------------------------------------------------------------------


def test_link_simbolico_verso_l_esterno_rifiutato(tmp_path: Path) -> None:
    radice = tmp_path / "radice"
    esterna = tmp_path / "esterna"
    radice.mkdir()
    esterna.mkdir()
    (radice / "link").symlink_to(esterna)
    with pytest.raises(UnsafePathError):
        LocalStorage(str(radice)).put("link/file.txt", "x")


# --- StorageProvider e impostazioni ------------------------------------------------------------


def test_driver_dalle_impostazioni() -> None:
    app = Application(providers=[StorageProvider], config=Config({"STORAGE_DRIVER": "memory"}))
    assert isinstance(app.resolve(Storage), MemoryStorage)
    assert isinstance(storage_from_config(Config({"STORAGE_ROOT": "x"})), LocalStorage)
    with pytest.raises(ConfigError):
        storage_from_config(Config({"STORAGE_DRIVER": "ftp"}))


def test_zip_archiver_si_costruisce_da_solo() -> None:
    app = Application(providers=[StorageProvider], config=Config({"STORAGE_DRIVER": "memory"}))
    assert app.resolve(ZipArchiver).storage is app.resolve(Storage)


def test_normalize_path() -> None:
    assert normalize_path("a/./b//c.txt") == "a/b/c.txt"
    assert normalize_path("a\\b.txt") == "a/b.txt"


def test_errori_di_configurazione_fermano_l_avvio() -> None:
    with pytest.raises(ConfigError):
        Application(providers=[StorageProvider], config=Config({"STORAGE_DRIVER": "ftp"}))
