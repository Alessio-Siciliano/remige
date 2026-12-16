"""Storage tests: the contract shared by the implementations, the path guards and the provider."""

from __future__ import annotations

from pathlib import Path

import pytest

from remige import Application, Config, ConfigError, StorageProvider, UnsafePathError
from remige.modules.storage import LocalStorage, MemoryStorage, Storage, normalize_path, storage_from_config


@pytest.fixture(params=["local", "memory"])
def storage(request: pytest.FixtureRequest, tmp_path: Path) -> Storage:
    """Every Storage implementation: the contract tests run on all of them."""
    if request.param == "local":
        return LocalStorage(str(tmp_path))
    return MemoryStorage()


# --- the contract: the same tests for every implementation ---------------------------------


def test_write_read_delete(storage: Storage) -> None:
    storage.put("reports/january.csv", "a;b\n1;2\n")
    storage.put("reports/2026/february.bin", b"\x00\x01")

    assert storage.exists("reports/january.csv")
    assert storage.get_text("reports/january.csv") == "a;b\n1;2\n"
    assert storage.get("reports/./2026/february.bin") == b"\x00\x01"
    assert storage.files("reports") == ["reports/2026/february.bin", "reports/january.csv"]
    assert storage.delete("reports/january.csv")
    assert not storage.delete("reports/january.csv")
    with pytest.raises(FileNotFoundError):
        storage.get("reports/january.csv")


def test_files_of_a_missing_folder(storage: Storage) -> None:
    assert storage.files("missing") == []


@pytest.mark.parametrize("path", ["../outside.txt", "/etc/passwd", "a/../../outside.txt", "C:/windows", ""])
def test_paths_not_allowed(storage: Storage, path: str) -> None:
    with pytest.raises(UnsafePathError):
        storage.put(path, "x")


# --- LocalStorage ----------------------------------------------------------------------------


def test_symbolic_link_to_the_outside_refused(tmp_path: Path) -> None:
    root = tmp_path / "root"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (root / "link").symlink_to(outside)
    with pytest.raises(UnsafePathError):
        LocalStorage(str(root)).put("link/file.txt", "x")


# --- StorageProvider and settings ------------------------------------------------------------


def test_driver_from_the_settings() -> None:
    app = Application(providers=[StorageProvider], config=Config({"STORAGE_DRIVER": "memory"}))
    assert isinstance(app.resolve(Storage), MemoryStorage)
    assert isinstance(storage_from_config(Config({"STORAGE_ROOT": "x"})), LocalStorage)
    with pytest.raises(ConfigError):
        storage_from_config(Config({"STORAGE_DRIVER": "ftp"}))


def test_normalize_path() -> None:
    assert normalize_path("a/./b//c.txt") == "a/b/c.txt"
    assert normalize_path("a\\b.txt") == "a/b.txt"


def test_configuration_errors_stop_the_startup() -> None:
    with pytest.raises(ConfigError):
        Application(providers=[StorageProvider], config=Config({"STORAGE_DRIVER": "ftp"}))
