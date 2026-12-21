"""Archives: create_archive and extract_archive, every format, the password and the attacks."""

from __future__ import annotations

import base64
import io
import stat
import sys
import tarfile
import zipfile
from pathlib import Path
from typing import Any

import pytest

from remige import ConfigError
from remige.modules import archive as module
from remige.modules.archive import ArchiveError, create_archive, extract_archive

FORMATS = [".zip", ".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tar.xz"]


@pytest.fixture
def files(tmp_path: Path) -> dict[str, Path]:
    (tmp_path / "orders.csv").write_text("id;total\n1;42\n", encoding="utf-8")
    (tmp_path / "readme.txt").write_text("Exported orders", encoding="utf-8")
    return {"orders.csv": tmp_path / "orders.csv", "docs/README.txt": tmp_path / "readme.txt"}


def names(folder: Path) -> list[str]:
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file())


# --- creating and extracting ---------------------------------------------------------------


@pytest.mark.parametrize("extension", FORMATS)
def test_every_format_round_trips(extension: str, files: dict[str, Path], tmp_path: Path) -> None:
    archive = create_archive(tmp_path / "out" / f"orders{extension}", files)
    assert archive == tmp_path / "out" / f"orders{extension}"
    extracted = extract_archive(archive, tmp_path / "in")
    assert extracted == [tmp_path / "in" / "orders.csv", tmp_path / "in" / "docs" / "README.txt"]
    assert (tmp_path / "in" / "docs" / "README.txt").read_text(encoding="utf-8") == "Exported orders"


def test_the_format_is_detected_from_the_content_of_tar(files: dict[str, Path], tmp_path: Path) -> None:
    archive = create_archive(tmp_path / "orders.tar.gz", files)
    with tarfile.open(archive) as tar:
        assert tar.getnames() == ["orders.csv", "docs/README.txt"]
    assert zipfile.is_zipfile(create_archive(tmp_path / "ORDERS.ZIP", files))  # case doesn't matter


def test_a_folder_with_its_relative_paths(tmp_path: Path) -> None:
    (tmp_path / "report" / "data").mkdir(parents=True)
    (tmp_path / "report" / "summary.txt").write_text("s", encoding="utf-8")
    (tmp_path / "report" / "data" / "rows.csv").write_text("r", encoding="utf-8")
    archive = create_archive(tmp_path / "report.zip", tmp_path / "report")
    with zipfile.ZipFile(archive) as zip_:
        assert sorted(zip_.namelist()) == ["data/rows.csv", "summary.txt"]


def test_tar_members_carry_no_server_user(files: dict[str, Path], tmp_path: Path) -> None:
    archive = create_archive(tmp_path / "x.tar", files)
    with tarfile.open(archive) as tar:
        member = tar.getmember("orders.csv")
    assert (member.uid, member.gid, member.uname, member.gname) == (0, 0, "", "")


def test_an_existing_archive_is_replaced_only_when_complete(files: dict[str, Path], tmp_path: Path) -> None:
    target = tmp_path / "orders.zip"
    target.write_bytes(b"old")
    with pytest.raises(ArchiveError):
        create_archive(target, {"a.csv": tmp_path / "missing.csv"})
    assert target.read_bytes() == b"old"  # a failed creation leaves the old one
    assert [path.name for path in tmp_path.iterdir() if path.name.startswith(".")] == []
    create_archive(target, files)
    assert zipfile.is_zipfile(target)


def test_a_failure_while_writing_leaves_no_temporary_file(
    files: dict[str, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(module, "_write_tar", broken)
    with pytest.raises(OSError, match="disk full"):
        create_archive(tmp_path / "x.tar", files)
    assert list(tmp_path.glob(".x.tar.*")) == []


@pytest.mark.parametrize(
    ("files", "message"),
    [
        ({}, "No files to put in the archive"),
        ({"../up.csv": "orders.csv"}, "Unsafe file name '../up.csv'"),
        ({"/etc/x": "orders.csv"}, "Unsafe file name '/etc/x'"),
        ({"C:/x": "orders.csv"}, "Unsafe file name 'C:/x'"),
        ({"": "orders.csv"}, "Unsafe file name ''"),
        ({"ok.csv": "missing.csv"}, "'ok.csv': .*missing.csv is not a file"),
    ],
)
def test_bad_files_to_archive(
    files: dict[str, str], message: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "orders.csv").write_text("x", encoding="utf-8")
    with pytest.raises(ArchiveError, match=message):
        create_archive("out.zip", files)


def test_names_are_normalized(tmp_path: Path) -> None:
    (tmp_path / "a.csv").write_text("x", encoding="utf-8")
    archive = create_archive(tmp_path / "x.zip", {"./reports\\a.csv": tmp_path / "a.csv"})
    with zipfile.ZipFile(archive) as zip_:
        assert zip_.namelist() == ["reports/a.csv"]


def test_not_a_folder(tmp_path: Path) -> None:
    with pytest.raises(ArchiveError, match="is not a folder"):
        create_archive(tmp_path / "x.zip", tmp_path / "missing")


def test_an_unknown_extension(tmp_path: Path, files: dict[str, Path]) -> None:
    with pytest.raises(
        ArchiveError, match=r"x\.rar: unknown archive type\. The extension must be one of: \.zip, \.tar"
    ):
        create_archive(tmp_path / "x.rar", files)
    with pytest.raises(ArchiveError, match="unknown archive type"):
        extract_archive(tmp_path / "x.7z", tmp_path / "in")


# --- the password ---------------------------------------------------------------------------


def test_a_zip_with_a_password(files: dict[str, Path], tmp_path: Path) -> None:
    archive = create_archive(tmp_path / "secret.zip", files, password="s3cret")
    with zipfile.ZipFile(archive) as zip_:  # the standard library sees it's AES (method 99)
        assert all(info.compress_type == 99 for info in zip_.infolist())
    extract_archive(archive, tmp_path / "in", password="s3cret")
    assert names(tmp_path / "in") == ["docs/README.txt", "orders.csv"]


def test_a_missing_or_wrong_password(files: dict[str, Path], tmp_path: Path) -> None:
    archive = create_archive(tmp_path / "secret.zip", files, password="s3cret")
    with pytest.raises(
        ArchiveError,
        match=r"secret\.zip is encrypted: pass its password, extract_archive\(\.\.\., password=\.\.\.\)",
    ):
        extract_archive(archive, tmp_path / "a")
    with pytest.raises(ArchiveError, match=r"secret\.zip is encrypted and the password is wrong"):
        extract_archive(archive, tmp_path / "b", password="wrong")
    assert not (tmp_path / "a").exists() and not (tmp_path / "b").exists()


def test_a_zipcrypto_zip_without_password(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # an old-style encrypted zip: the standard library reads it, but asks for the password
    archive = tmp_path / "old.zip"
    with zipfile.ZipFile(archive, "w") as zip_:
        zip_.writestr("a.txt", "x")

    def encrypted(*_: Any, **__: Any) -> Any:
        raise RuntimeError("File 'a.txt' is encrypted, password required for extraction")

    monkeypatch.setattr(zipfile.ZipFile, "open", encrypted)
    with pytest.raises(ArchiveError, match="is encrypted: pass its password"):
        extract_archive(archive, tmp_path / "in")


def test_other_runtime_errors_are_not_hidden(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    archive = tmp_path / "x.zip"
    with zipfile.ZipFile(archive, "w") as zip_:
        zip_.writestr("a.txt", "x")

    def failing(*_: Any, **__: Any) -> Any:
        raise RuntimeError("something else")

    monkeypatch.setattr(zipfile.ZipFile, "open", failing)
    with pytest.raises(RuntimeError, match="something else"):
        extract_archive(archive, tmp_path / "in")


def test_a_password_needs_a_zip(files: dict[str, Path], tmp_path: Path) -> None:
    with pytest.raises(ArchiveError, match="only .zip archives can have a password"):
        create_archive(tmp_path / "x.tar.gz", files, password="p")
    tar = create_archive(tmp_path / "y.tar", files)
    with pytest.raises(ArchiveError, match="tar archives have no password"):
        extract_archive(tar, tmp_path / "in", password="p")


def test_an_empty_password(files: dict[str, Path], tmp_path: Path) -> None:
    with pytest.raises(ArchiveError, match="The password is empty"):
        create_archive(tmp_path / "x.zip", files, password="")


def test_without_pyzipper_a_clear_error(
    files: dict[str, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, "pyzipper", None)  # as if it weren't installed
    with pytest.raises(ConfigError, match=r'pip install "remige\[zip-password\]"'):
        create_archive(tmp_path / "x.zip", files, password="p")
    plain = create_archive(tmp_path / "plain.zip", files)  # without a password it isn't needed
    with pytest.raises(ConfigError, match="zip-password"):
        extract_archive(plain, tmp_path / "in", password="p")


# --- safe extraction -----------------------------------------------------------------------


def zip_with(path: Path, entries: dict[str, bytes], mode: int | None = None) -> Path:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zip_:
        for name, content in entries.items():
            info = zipfile.ZipInfo(name)
            info.compress_type = zipfile.ZIP_DEFLATED
            if mode is not None:
                info.external_attr = mode << 16
            zip_.writestr(info, content)
    return path


def tar_with(path: Path, *infos: tarfile.TarInfo) -> Path:
    with tarfile.open(path, "w") as tar:
        for info in infos:
            tar.addfile(info, io.BytesIO(b"x" * info.size) if info.isfile() else None)
    return path


@pytest.mark.parametrize(
    "name", ["../evil.txt", "/etc/cron.d/x", "a/../../evil", "C:\\Windows\\x", "..\\evil"]
)
def test_no_file_outside_the_destination(name: str, tmp_path: Path) -> None:
    archive = zip_with(tmp_path / "slip.zip", {name: b"x"})
    with pytest.raises(ArchiveError, match="Unsafe name in the archive"):
        extract_archive(archive, tmp_path / "in" / "deep")
    assert not (tmp_path / "in" / "deep").exists()
    assert not (tmp_path / "evil.txt").exists() and not (tmp_path / "in" / "evil.txt").exists()


@pytest.mark.parametrize("kind", [tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.CHRTYPE, tarfile.FIFOTYPE])
def test_no_links_or_special_files_in_tar(kind: bytes, tmp_path: Path) -> None:
    info = tarfile.TarInfo("link")
    info.type = kind
    info.linkname = "/etc/passwd"
    with pytest.raises(ArchiveError, match="'link' is a link or a special file"):
        extract_archive(tar_with(tmp_path / "x.tar", info), tmp_path / "in")


def test_no_links_in_zip(tmp_path: Path) -> None:
    archive = zip_with(tmp_path / "x.zip", {"link": b"/etc/passwd"}, mode=stat.S_IFLNK | 0o777)
    with pytest.raises(ArchiveError, match="'link' is a link or a special file"):
        extract_archive(archive, tmp_path / "in")


def test_zip_entries_with_only_permissions_are_files(tmp_path: Path) -> None:
    archive = zip_with(tmp_path / "x.zip", {"a.txt": b"x"}, mode=0o644)  # no file type: a file
    assert extract_archive(archive, tmp_path / "in") == [tmp_path / "in" / "a.txt"]


def test_folders_in_the_archive(tmp_path: Path) -> None:
    folder = tarfile.TarInfo("empty")
    folder.type = tarfile.DIRTYPE
    file = tarfile.TarInfo("empty/a.txt")
    file.size = 3
    assert extract_archive(tar_with(tmp_path / "x.tar", folder, file), tmp_path / "in") == [
        tmp_path / "in" / "empty" / "a.txt"
    ]


def test_a_zip_bomb_stops_and_leaves_nothing(tmp_path: Path) -> None:
    archive = zip_with(tmp_path / "bomb.zip", {"zeros.bin": b"\0" * 5_000_000})
    assert archive.stat().st_size < 10_000  # 5 MB that weigh a few KB
    with pytest.raises(ArchiveError, match=r"exceed max_size=1,000,000 bytes"):
        extract_archive(archive, tmp_path / "in", max_size=1_000_000)
    assert not (tmp_path / "in").exists()
    assert [path.name for path in tmp_path.iterdir()] == ["bomb.zip"]


def test_the_bytes_written_are_counted_even_if_the_index_lies(tmp_path: Path) -> None:
    # an archive's index can declare a small size: what counts is what is really written
    member = module._Member("big.bin", is_dir=False, size=0, open=lambda: io.BytesIO(b"x" * 3_000_000))
    with pytest.raises(ArchiveError, match="exceed max_size=1,000,000 bytes"):
        module._write([member], tmp_path, max_size=1_000_000)


def test_too_many_files(tmp_path: Path) -> None:
    archive = zip_with(tmp_path / "many.zip", {f"{n}.txt": b"x" for n in range(11)})
    with pytest.raises(ArchiveError, match="The archive has 11 files, more than max_files=10"):
        extract_archive(archive, tmp_path / "in", max_files=10)


def test_a_file_twice(tmp_path: Path) -> None:
    archive = zip_with(tmp_path / "x.zip", {"Report.csv": b"1", "report.csv": b"2"})
    with pytest.raises(ArchiveError, match="'report.csv' is in the archive twice"):
        extract_archive(archive, tmp_path / "in")


def test_nothing_is_overwritten(files: dict[str, Path], tmp_path: Path) -> None:
    archive = create_archive(tmp_path / "x.zip", files)
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "orders.csv").write_text("mine", encoding="utf-8")
    with pytest.raises(
        ArchiveError, match="'orders.csv' already exists in .*in: extract into an empty folder"
    ):
        extract_archive(archive, tmp_path / "in")
    assert names(tmp_path / "in") == ["orders.csv"]  # the folder is as it was
    assert (tmp_path / "in" / "orders.csv").read_text(encoding="utf-8") == "mine"


def test_into_a_folder_with_other_files(files: dict[str, Path], tmp_path: Path) -> None:
    archive = create_archive(tmp_path / "x.zip", files)
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "other.txt").write_text("keep", encoding="utf-8")
    extract_archive(archive, tmp_path / "in")
    assert names(tmp_path / "in") == ["docs/README.txt", "orders.csv", "other.txt"]


def test_the_destination_is_a_file(files: dict[str, Path], tmp_path: Path) -> None:
    archive = create_archive(tmp_path / "x.zip", files)
    (tmp_path / "in").write_text("a file", encoding="utf-8")
    with pytest.raises(ArchiveError, match="is a file: the destination must be a folder"):
        extract_archive(archive, tmp_path / "in")


def test_a_damaged_or_missing_archive(tmp_path: Path) -> None:
    (tmp_path / "bad.zip").write_text("not a zip", encoding="utf-8")
    with pytest.raises(ArchiveError, match=r"bad\.zip is not a valid \.zip archive, or it is damaged"):
        extract_archive(tmp_path / "bad.zip", tmp_path / "in")
    (tmp_path / "bad.tar.gz").write_bytes(b"\x1f\x8b broken")
    with pytest.raises(ArchiveError, match=r"bad\.tar\.gz is not a valid \.tar\.gz archive"):
        extract_archive(tmp_path / "bad.tar.gz", tmp_path / "in")
    with pytest.raises(ArchiveError, match=r"missing\.zip doesn't exist"):
        extract_archive(tmp_path / "missing.zip", tmp_path / "in")


def test_a_compression_python_cant_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    archive = zip_with(tmp_path / "x.zip", {"a.txt": b"x"})

    def unsupported(*_: Any, **__: Any) -> Any:
        raise NotImplementedError("That compression method is not supported")

    monkeypatch.setattr(zipfile.ZipFile, "open", unsupported)
    with pytest.raises(ArchiveError, match=r"x\.zip can't be read: That compression method is not supported"):
        extract_archive(archive, tmp_path / "in")


# a.txt ("hello\n") encrypted with the old ZipCrypto and the password "s3cret": Remige can't
# create these (the cipher is weak), but reads the ones it receives
LEGACY_ZIP = (
    "UEsDBBQAAQAAAAAAAAAgMDo2EgAAAAYAAAAFAAAAYS50eHQC+LTiMrGMDNidQQSFtuPmhOZQSwECFAAUAAEAAAAAAA"
    "AAIDA6NhIAAAAGAAAABQAAAAAAAAAAAAAAAAAAAAAAYS50eHRQSwUGAAAAAAEAAQAzAAAANQAAAAAA"
)


def test_a_zipcrypto_zip_is_read(tmp_path: Path) -> None:
    archive = tmp_path / "legacy.zip"
    archive.write_bytes(base64.b64decode(LEGACY_ZIP))
    assert extract_archive(archive, tmp_path / "in", password="s3cret") == [tmp_path / "in" / "a.txt"]
    assert (tmp_path / "in" / "a.txt").read_text(encoding="utf-8") == "hello\n"
    with pytest.raises(ArchiveError, match="legacy.zip is encrypted: pass its password"):
        extract_archive(archive, tmp_path / "again")
