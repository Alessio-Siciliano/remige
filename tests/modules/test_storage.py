"""Storage tests: writing and listing in the folder, the path guards and the provider."""

from __future__ import annotations

import re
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


# --- CSV -------------------------------------------------------------------------------------


def test_write_csv_and_read_csv(storage: Storage) -> None:
    rows = [{"name": "Ada", "email": "ada@example.com"}, {"name": "Bob", "email": "bob@example.com"}]
    storage.write_csv("export/users.csv", rows)  # the folder is created

    assert storage.path("export/users.csv").read_bytes() == (
        b"name,email\r\nAda,ada@example.com\r\nBob,bob@example.com\r\n"
    )
    assert storage.read_csv("export/users.csv") == rows


def test_csv_with_semicolons_quotes_and_new_lines(storage: Storage) -> None:
    rows = [{"name": "Rossi; Mario", "note": 'says "hi"\non two lines'}]
    storage.write_csv("a.csv", rows, delimiter=";")
    assert storage.read_csv("a.csv", delimiter=";") == rows


def test_write_csv_header_values_and_overwrite(storage: Storage) -> None:
    storage.write_csv("a.csv", [{"total": 3, "missing": None}, {"total": 4}])  # values become text
    assert storage.read_csv("a.csv") == [{"total": "3", "missing": ""}, {"total": "4", "missing": ""}]

    storage.write_csv("a.csv", [], fieldnames=["email", "name"])  # only the header, overwritten
    assert storage.path("a.csv").read_text() == "email,name\n"
    assert storage.read_csv("a.csv") == []

    storage.write_csv("a.csv", [])  # no rows, no header: an empty file
    assert storage.path("a.csv").read_text() == ""
    assert storage.read_csv("a.csv") == []


def test_write_csv_escape_formulas_writes_no_formulas(storage: Storage) -> None:
    """CSV injection: a cell a spreadsheet would run as a formula is written as text."""
    rows: list[dict[str, object]] = [
        {"name": '=HYPERLINK("http://evil.example","click")', "phone": "+39 333", "debt": -5},
        {"name": "@SUM(A1)", "phone": "-1", "debt": 0},
        {"name": "\tTab", "phone": "\rCR", "debt": None},
        {"name": "Ada = 1", "phone": "", "debt": 1.5},
    ]
    storage.write_csv("plain.csv", rows)  # by default: as it is, for programs
    assert storage.read_csv("plain.csv")[0]["name"] == rows[0]["name"]

    storage.write_csv("people.csv", rows, fieldnames=["name", "phone", "debt", "=cmd"], escape_formulas=True)
    assert storage.read_csv("people.csv") == [
        {
            "name": '\'=HYPERLINK("http://evil.example","click")',
            "phone": "'+39 333",
            "debt": "-5",
            "'=cmd": "",
        },
        {"name": "'@SUM(A1)", "phone": "'-1", "debt": "0", "'=cmd": ""},
        {"name": "'\tTab", "phone": "'\rCR", "debt": "", "'=cmd": ""},
        {"name": "Ada = 1", "phone": "", "debt": "1.5", "'=cmd": ""},  # only the first character counts
    ]


def test_write_csv_refuses_a_column_outside_the_header(storage: Storage) -> None:
    with pytest.raises(ValueError, match=r"^'a.csv': row 2 has columns that aren't in the header: age\.$"):
        storage.write_csv("a.csv", [{"name": "Ada"}, {"name": "Bob", "age": 36}])
    assert not storage.path("a.csv").exists()  # nothing written


def test_read_csv_rows_shorter_or_longer_than_the_header(storage: Storage) -> None:
    storage.put("a.csv", "email,name\nada@example.com\n")
    assert storage.read_csv("a.csv") == [{"email": "ada@example.com", "name": ""}]

    storage.put("b.csv", "email,name\nada@example.com,Ada,extra\n")
    with pytest.raises(ValueError, match=r"^'b.csv', line 2: more values than the columns of the header\.$"):
        storage.read_csv("b.csv")


def test_read_csv_from_excel(storage: Storage) -> None:
    storage.put("bom.csv", b"\xef\xbb\xbfemail\r\nada@example.com\r\n")  # UTF-8 with BOM, Windows lines
    assert storage.read_csv("bom.csv") == [{"email": "ada@example.com"}]

    storage.put("old.csv", "email;order\nada@example.com;café\n".encode("cp1252"))
    expected = 'is not utf-8 text. If it comes from Excel, try encoding="cp1252".'
    with pytest.raises(ValueError, match=r"^'old.csv' " + re.escape(expected) + "$"):
        storage.read_csv("old.csv")
    assert storage.read_csv("old.csv", delimiter=";", encoding="cp1252") == [
        {"email": "ada@example.com", "order": "café"}
    ]


def test_read_csv_other_encodings_and_missing_files(storage: Storage) -> None:
    storage.put("ascii.csv", "order\r\n" + "café\r\n")
    with pytest.raises(ValueError, match=r"^'ascii.csv' is not ascii text\.$"):  # no Excel hint
        storage.read_csv("ascii.csv", encoding="ascii")
    with pytest.raises(FileNotFoundError):
        storage.read_csv("missing.csv")
