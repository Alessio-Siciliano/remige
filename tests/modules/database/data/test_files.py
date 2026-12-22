"""The folders of the SQL files: :class:`SqlFiles`, ``IMPORTS_PATH`` and ``EXPORTS_PATH``."""

from __future__ import annotations

import os
import stat
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

import pytest

from remige import Config, DataTransferError
from remige.modules.database.data import SqlFiles
from remige.modules.database.data.files import _sql_files


def test_the_default_folders() -> None:
    files = SqlFiles(Config({}))
    assert files.import_path == Path("database/imports")
    assert files.export_path == Path("storage/exports")
    assert files.import_path_of("customers.sql") == Path("database/imports/customers.sql")
    assert files.export_path_of("backup.sql") == Path("storage/exports/backup.sql")


def test_the_exports_follow_the_storage_folder() -> None:
    files = SqlFiles(Config({"STORAGE_ROOT": "/var/lib/shop"}))
    assert files.export_path == Path("/var/lib/shop/exports")
    assert files.import_path == Path("database/imports")  # the imports stay with the code


def test_exports_path_wins_over_the_storage_folder() -> None:
    files = SqlFiles(Config({"STORAGE_ROOT": "/var/lib/shop", "EXPORTS_PATH": "/backups"}))
    assert files.export_path == Path("/backups")


@pytest.mark.parametrize(
    ("name", "path"),
    [
        ("backup.sql", "/project/export/backup.sql"),  # relative: inside the folder
        ("dump/today.sql", "/project/export/dump/today.sql"),
        ("./backup.sql", "./backup.sql"),  # from the current folder: as it is
        ("../other/backup.sql", "../other/backup.sql"),
        (".", "."),
        ("/tmp/backup.sql", "/tmp/backup.sql"),  # absolute: as it is
    ],
)
def test_paths(name: str, path: str) -> None:
    files = SqlFiles(Config({"IMPORTS_PATH": "/project/import", "EXPORTS_PATH": "/project/export"}))
    assert files.export_path_of(name) == Path(path)
    assert files.import_path_of(name) == Path(path.replace("/project/export", "/project/import"))


def test_export_file() -> None:
    files = SqlFiles(Config({"EXPORTS_PATH": "out"}))
    assert files.export_file(datetime(2026, 12, 11, 15, 30, 5)) == Path("out/export_2026_12_11_153005.sql")
    assert files.export_file().name.startswith("export_")


def test_export_file_folder() -> None:
    files = SqlFiles(Config({"EXPORTS_PATH": "out"}))
    assert files.export_file(datetime(2026, 12, 11, 15, 30, 5), folder=True) == Path(
        "out/export_2026_12_11_153005"
    )


def _import(tmp_path: Path) -> SqlFiles:
    return SqlFiles(Config({"IMPORTS_PATH": str(tmp_path / "import")}))


def test_to_import_without_a_name_the_whole_folder(tmp_path: Path) -> None:
    files = _import(tmp_path)
    with pytest.raises(DataTransferError, match=r"^The folder '.*import' doesn't exist\.$"):
        files.to_import(None)
    files.import_path.mkdir()
    with pytest.raises(DataTransferError, match="No .sql files in the folder"):
        files.to_import(None)
    (files.import_path / "002_b.sql").write_text("")
    (files.import_path / "001_a.sql").write_text("")
    (files.import_path / "readme.txt").write_text("")
    (files.import_path / "catalog").mkdir()  # the subfolders are imported by name
    (files.import_path / "catalog" / "001_c.sql").write_text("")
    assert [f.name for f in files.to_import(None)] == ["001_a.sql", "002_b.sql"]
    assert [f.name for f in files.to_import("catalog")] == ["001_c.sql"]
    assert files.to_import("002_b.sql") == [files.import_path / "002_b.sql"]
    assert files.to_import("catalog/001_c.sql") == [files.import_path / "catalog" / "001_c.sql"]


def test_to_import_errors(tmp_path: Path) -> None:
    files = _import(tmp_path)
    files.import_path.mkdir()
    (files.import_path / "readme.txt").write_text("")
    with pytest.raises(DataTransferError, match=r"^The file '.*missing\.sql' doesn't exist\.$"):
        files.to_import("missing.sql")
    with pytest.raises(DataTransferError, match=r"readme\.txt' isn't a \.sql file"):
        files.to_import("readme.txt")


def test_write_creates_the_folders(tmp_path: Path) -> None:
    file = tmp_path / "a" / "b" / "dump.sql"
    SqlFiles(Config({})).write(file, ["-- one", "SELECT 1;"])
    assert file.read_text(encoding="utf-8") == "-- one\nSELECT 1;\n"
    assert not file.with_name("dump.sql.tmp").exists()


def test_failed_write_leaves_no_file(tmp_path: Path) -> None:
    file = tmp_path / "dump.sql"
    file.write_text("old\n", encoding="utf-8")

    def lines() -> Iterator[str]:
        yield "-- start"
        raise RuntimeError("halfway")

    with pytest.raises(RuntimeError, match="halfway"):
        SqlFiles(Config({})).write(file, lines(), overwrite=True)
    assert file.read_text(encoding="utf-8") == "old\n"  # the file from before stays
    assert list(tmp_path.iterdir()) == [file]


def test_write_folder(tmp_path: Path) -> None:
    folder = tmp_path / "sql" / "export"
    (tmp_path / "sql").mkdir()
    (tmp_path / "sql" / "export.tmp").mkdir()  # a folder with that name: it may be someone else's
    (tmp_path / "sql" / "export.tmp" / "theirs.txt").write_text("keep", encoding="utf-8")
    written = SqlFiles(Config({})).write_folder(folder, [("002_b.sql", ["B;"]), ("001_a.sql", ["A;"])])
    assert written == [folder / "002_b.sql", folder / "001_a.sql"]
    assert (folder / "001_a.sql").read_text(encoding="utf-8") == "A;\n"
    assert _sql_files(folder) == [folder / "001_a.sql", folder / "002_b.sql"]
    assert sorted(p.name for p in (tmp_path / "sql").iterdir()) == ["export", "export.tmp"]
    assert (tmp_path / "sql" / "export.tmp" / "theirs.txt").read_text(encoding="utf-8") == "keep"  # untouched


def test_write_folder_doesnt_overwrite(tmp_path: Path) -> None:
    with pytest.raises(DataTransferError, match="already exists: choose another name"):
        SqlFiles(Config({})).write_folder(tmp_path, [])


def test_failed_write_folder_leaves_no_folder(tmp_path: Path) -> None:
    def lines() -> Iterator[str]:
        yield "A;"
        raise RuntimeError("halfway")

    with pytest.raises(RuntimeError, match="halfway"):
        SqlFiles(Config({})).write_folder(
            tmp_path / "export", [("001_a.sql", ["A;"]), ("002_b.sql", lines())]
        )
    assert list(tmp_path.iterdir()) == []


def test_only_the_sql_files_of_a_folder(tmp_path: Path) -> None:
    (tmp_path / "002_b.sql").write_text("")
    (tmp_path / "001_a.sql").write_text("")
    (tmp_path / "readme.txt").write_text("")
    (tmp_path / "inside.sql").mkdir()
    assert [p.name for p in _sql_files(tmp_path)] == ["001_a.sql", "002_b.sql"]


def test_an_existing_file_isnt_replaced(tmp_path: Path) -> None:
    file = tmp_path / "dump.sql"
    file.write_text("old\n", encoding="utf-8")
    with pytest.raises(
        DataTransferError, match="dump.sql' already exists: choose another name, or pass --overwrite."
    ):
        SqlFiles(Config({})).write(file, ["new"])
    assert file.read_text(encoding="utf-8") == "old\n"
    SqlFiles(Config({})).write(file, ["new"], overwrite=True)
    assert file.read_text(encoding="utf-8") == "new\n"


def test_a_file_created_while_writing_isnt_replaced(tmp_path: Path) -> None:
    file = tmp_path / "dump.sql"

    def lines() -> Iterator[str]:
        yield "-- start"
        file.write_text("someone else's\n", encoding="utf-8")  # another export, at the same time

    with pytest.raises(DataTransferError, match="already exists"):
        SqlFiles(Config({})).write(file, lines())
    assert file.read_text(encoding="utf-8") == "someone else's\n"
    assert list(tmp_path.iterdir()) == [file]  # no temporary file left


@pytest.mark.skipif(os.name == "nt", reason="Unix permissions and links")
def test_the_temporary_file_is_new_and_private(tmp_path: Path) -> None:
    # before: a fixed name, dump.sql.tmp, and a link put there was followed
    outside = tmp_path / "outside.txt"
    outside.write_text("keep\n", encoding="utf-8")
    (tmp_path / "dump.sql.tmp").symlink_to(outside)
    SqlFiles(Config({})).write(tmp_path / "dump.sql", ["SELECT 1;"])
    assert outside.read_text(encoding="utf-8") == "keep\n"
    assert (tmp_path / "dump.sql").read_text(encoding="utf-8") == "SELECT 1;\n"
    assert stat.S_IMODE((tmp_path / "dump.sql").stat().st_mode) == 0o600  # it has the data
