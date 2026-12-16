"""Storage tests: reading and writing in the folder, the path guards and the provider."""

from __future__ import annotations

from pathlib import Path

import pytest

from remige import Application, Config, StorageProvider, UnsafePathError
from remige.modules.storage import Storage


@pytest.fixture
def storage(tmp_path: Path) -> Storage:
    return Storage(tmp_path)


def test_write_read_delete(storage: Storage, tmp_path: Path) -> None:
    storage.put("reports/january.csv", "a;b\n1;2\n")
    storage.put("reports/2026/february.bin", b"\x00\x01")

    assert (tmp_path / "reports" / "january.csv").read_text() == "a;b\n1;2\n"  # a real file on disk
    assert storage.exists("reports/january.csv")
    assert storage.get_text("reports/january.csv") == "a;b\n1;2\n"
    assert storage.get_bytes("reports/./2026/february.bin") == b"\x00\x01"
    assert storage.files("reports") == ["reports/2026/february.bin", "reports/january.csv"]
    assert storage.files() == storage.files("reports")
    assert storage.delete("reports/january.csv")
    assert not storage.delete("reports/january.csv")
    with pytest.raises(FileNotFoundError):
        storage.get_bytes("reports/january.csv")


def test_files_of_a_missing_folder(storage: Storage) -> None:
    assert storage.files("missing") == []
    assert Storage("does-not-exist-yet").files() == []


@pytest.mark.parametrize("path", ["../outside.txt", "/etc/passwd", "a/../../outside.txt", "", "."])
def test_paths_not_allowed(storage: Storage, path: str) -> None:
    with pytest.raises(UnsafePathError):
        storage.put(path, "x")


def test_symbolic_link_to_the_outside_refused(tmp_path: Path) -> None:
    root = tmp_path / "root"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (root / "link").symlink_to(outside)
    with pytest.raises(UnsafePathError):
        Storage(root).put("link/file.txt", "x")


def test_paths_are_relative_to_the_folder(storage: Storage, tmp_path: Path) -> None:
    assert storage.path("a/./b//c.txt") == tmp_path.resolve() / "a" / "b" / "c.txt"
    assert storage.path("a/../b.txt") == tmp_path.resolve() / "b.txt"  # ".." is fine while it stays inside


# --- StorageProvider and settings ------------------------------------------------------------


def test_the_folder_from_the_settings(tmp_path: Path) -> None:
    app = Application(providers=[StorageProvider], config=Config({"STORAGE_ROOT": str(tmp_path)}))
    assert app.resolve(Storage).root == tmp_path.resolve()
    default = Application(providers=[StorageProvider], config=Config({}))
    assert default.resolve(Storage).root == Path("storage").resolve()
