"""Storage tests: writing and listing in the folder, the path guards and the provider."""

from __future__ import annotations

from pathlib import Path

import pytest

from remige import Application, Config, StorageProvider, UnsafePathError
from remige.modules.storage import Storage


@pytest.fixture
def storage(tmp_path: Path) -> Storage:
    return Storage(tmp_path)


def test_put_and_files(storage: Storage, tmp_path: Path) -> None:
    storage.put("reports/january.csv", "a;b\n1;2\n")  # text, as UTF-8
    storage.put("reports/2026/february.bin", b"\x00\x01")  # bytes; the folders are created

    assert (tmp_path / "reports" / "january.csv").read_text() == "a;b\n1;2\n"  # a real file on disk
    assert storage.path("reports/./2026/february.bin").read_bytes() == b"\x00\x01"
    assert storage.files("reports") == ["reports/2026/february.bin", "reports/january.csv"]
    assert storage.files() == storage.files("reports")

    storage.put("reports/january.csv", "new")  # overwrites
    assert storage.path("reports/january.csv").read_text() == "new"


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
