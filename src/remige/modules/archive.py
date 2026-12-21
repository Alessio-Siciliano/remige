"""Archives: :func:`create_archive` and :func:`extract_archive`, for zip and tar files.

Only what the standard library doesn't already do in one line. For a whole folder, without
limits or password, ``shutil.make_archive`` and ``shutil.unpack_archive(..., filter="data")``
are enough; these two functions add:

- **an archive from a list of files**, with the names they get inside it;
- **a password** for ``.zip`` files: AES-256, with the optional extra
  ``pip install "remige[zip-password]"`` (``pyzipper``);
- **safe extraction** of archives that come from outside (an upload): no file outside the
  destination, no links or devices, a limit on the total size (counted while extracting, not
  trusted from the archive's index) and on the number of files, nothing left behind if it
  fails, and no file overwritten.

The format comes from the extension: ``.zip``, ``.tar``, ``.tar.gz`` (or ``.tgz``),
``.tar.bz2``, ``.tar.xz``. No provider and no settings: import the functions and call them.
"""

from __future__ import annotations

import importlib
import os
import shutil
import tarfile
import tempfile
import zipfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import IO, Any, Literal

from ..exceptions import ConfigError, RemigeError

__all__ = ["DEFAULT_MAX_FILES", "DEFAULT_MAX_SIZE", "ArchiveError", "create_archive", "extract_archive"]

#: :func:`extract_archive`'s default limit on the total size of the extracted files: 1 GB.
DEFAULT_MAX_SIZE = 1_000_000_000
#: :func:`extract_archive`'s default limit on the number of files.
DEFAULT_MAX_FILES = 10_000

#: extension -> the format: ``"zip"`` or the ``tarfile`` compression (``""`` for none).
_FORMATS = {
    ".zip": "zip",
    ".tar": "",
    ".tar.gz": "gz",
    ".tgz": "gz",
    ".tar.bz2": "bz2",
    ".tar.xz": "xz",
}
#: the ``tarfile`` mode that writes each compression.
_TAR_WRITE: dict[str, Literal["w", "w:gz", "w:bz2", "w:xz"]] = {
    "": "w",
    "gz": "w:gz",
    "bz2": "w:bz2",
    "xz": "w:xz",
}
_CHUNK = 1024 * 1024
_REGULAR, _DIRECTORY = 0o100000, 0o040000  # Unix file types (stat.S_IFREG, stat.S_IFDIR)


class ArchiveError(RemigeError):
    """An archive can't be created or extracted: an unknown extension, an unsafe name, a limit
    exceeded, a missing or wrong password, a damaged file..."""


# --- creating ------------------------------------------------------------------------------


def create_archive(
    archive: str | Path,
    files: Mapping[str, str | Path] | str | Path,
    *,
    password: str | None = None,
) -> Path:
    """Creates ``archive`` with ``files``; the format comes from its extension.

    Args:
        archive: the file to create, e.g. ``exports/orders.zip``. Its folder is created if
            missing; an existing file is replaced, only once the new one is complete.
        files: what goes inside. A mapping ``{name inside the archive: file on disk}``
            (``{"orders.csv": path, "docs/README.txt": readme}``), or a folder: all its files,
            with their path relative to it.
        password: only for ``.zip``: AES-256 encryption (``pip install "remige[zip-password]"``).

    Returns:
        The path of the archive.

    Raises:
        ArchiveError: an unknown extension, a name that isn't a plain relative path, a file
            that doesn't exist, a password for a tar archive.
        ConfigError: a password without the ``zip-password`` extra.
    """
    target = Path(archive)
    kind = _format(target)
    entries = _entries(files)
    if password is not None:
        if kind != "zip":
            raise ArchiveError(f"{target.name}: only .zip archives can have a password, tar archives can't.")
        if not password:
            raise ArchiveError("The password is empty: pass a non-empty one, or none.")
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    os.close(handle)
    try:
        if kind == "zip":
            _write_zip(Path(temporary), entries, password)
        else:
            _write_tar(Path(temporary), entries, kind)
        os.replace(temporary, target)  # all or nothing: never a half-written archive
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    return target


def _entries(files: Mapping[str, str | Path] | str | Path) -> list[tuple[str, Path]]:
    """``(name inside, file on disk)``, checked: plain relative names, existing files."""
    if isinstance(files, Mapping):
        pairs = [(name, Path(source)) for name, source in files.items()]
    else:
        folder = Path(files)
        if not folder.is_dir():
            raise ArchiveError(f"{folder} is not a folder: pass a folder, or a mapping of name -> file.")
        pairs = [
            (path.relative_to(folder).as_posix(), path)
            for path in sorted(folder.rglob("*"))
            if path.is_file()
        ]
    if not pairs:
        raise ArchiveError("No files to put in the archive.")
    entries: list[tuple[str, Path]] = []
    for name, source in pairs:
        entries.append((_safe_name(name, "file name"), source))
        if not source.is_file():
            raise ArchiveError(f"{name!r}: {source} is not a file.")
    return entries


def _write_zip(path: Path, entries: list[tuple[str, Path]], password: str | None) -> None:
    if password is None:
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zip_:
            for name, source in entries:
                zip_.write(source, name)
        return
    pyzipper = _pyzipper()
    with pyzipper.AESZipFile(path, "w", compression=zipfile.ZIP_DEFLATED, encryption=pyzipper.WZ_AES) as zip_:
        zip_.setpassword(password.encode())
        zip_.setencryption(pyzipper.WZ_AES, nbits=256)
        for name, source in entries:
            zip_.write(source, name)


def _write_tar(path: Path, entries: list[tuple[str, Path]], compression: str) -> None:
    def anonymous(info: tarfile.TarInfo) -> tarfile.TarInfo:
        # the server's user and group mean nothing to whoever opens the archive
        info.uid = info.gid = 0
        info.uname = info.gname = ""
        return info

    with tarfile.open(path, _TAR_WRITE[compression]) as tar:
        for name, source in entries:
            tar.add(source, arcname=name, recursive=False, filter=anonymous)


# --- extracting ----------------------------------------------------------------------------


@dataclass
class _Member:
    """A file or folder of the archive, the same for zip and tar."""

    name: str
    is_dir: bool
    size: int  # as the archive declares it: it can lie, so the bytes written are counted too
    open: Any  # () -> a readable binary file


def extract_archive(
    archive: str | Path,
    destination: str | Path,
    *,
    password: str | None = None,
    max_size: int = DEFAULT_MAX_SIZE,
    max_files: int = DEFAULT_MAX_FILES,
) -> list[Path]:
    """Extracts ``archive`` into ``destination``, safely even when the archive comes from outside.

    - every file lands inside ``destination``: a name like ``../x`` or ``/etc/x`` stops it;
    - only files and folders: a link, a device or a pipe stops it;
    - at most ``max_size`` bytes in all, counted while writing (an archive's index can lie),
      and at most ``max_files`` files: an archive that "explodes" (a *zip bomb*) stops it;
    - a file that already exists in ``destination`` stops it: nothing is overwritten;
    - if it stops, ``destination`` is as it was: the files are extracted elsewhere first and
      moved in only at the end.

    Args:
        archive: the archive; the format comes from its extension.
        destination: the folder to extract into, created if missing.
        password: for an encrypted ``.zip`` (AES-256 needs ``pip install "remige[zip-password]"``).
        max_size: the maximum total size of the extracted files, in bytes (default 1 GB).
        max_files: the maximum number of files (default 10,000).

    Returns:
        The extracted files, in the archive's order.

    Raises:
        ArchiveError: an unknown extension, a damaged archive, an unsafe name, a link, a limit
            exceeded, a file that already exists, a missing or wrong password.
        ConfigError: a password for an AES zip without the ``zip-password`` extra.
    """
    source = Path(archive)
    kind = _format(source)
    if not source.is_file():
        raise ArchiveError(f"{source} doesn't exist.")
    if password is not None and kind != "zip":
        raise ArchiveError(f"{source.name}: tar archives have no password.")
    target = Path(destination)
    if target.exists() and not target.is_dir():
        raise ArchiveError(f"{target} is a file: the destination must be a folder.")
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp"))
    try:
        with _members(source, kind, password) as members:
            names = _check(members, max_files, max_size)
            extracted = _write(members, staging, max_size)
        clashes = [name for name in names if (target / name).exists()]
        if clashes:
            raise ArchiveError(
                f"{clashes[0]!r} already exists in {target}: extract into an empty folder, or move it first."
            )
        target.mkdir(exist_ok=True)
        result: list[Path] = []
        for name in extracted:
            final = target / name
            final.parent.mkdir(parents=True, exist_ok=True)
            os.replace(staging / name, final)
            result.append(final)
        return result
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _check(members: list[_Member], max_files: int, max_size: int) -> list[str]:
    """The names of the files, after checking duplicates and the limits on the index (fast)."""
    files = [member.name for member in members if not member.is_dir]
    if len(files) > max_files:
        raise ArchiveError(f"The archive has {len(files)} files, more than max_files={max_files}.")
    declared = sum(member.size for member in members)
    if declared > max_size:
        raise _too_big(max_size)
    seen: set[str] = set()
    for name in files:
        key = name.casefold()  # Ab.txt and ab.txt are the same file on Windows and macOS
        if key in seen:
            raise ArchiveError(f"{name!r} is in the archive twice.")
        seen.add(key)
    return files


def _write(members: list[_Member], staging: Path, max_size: int) -> list[str]:
    """Writes the files into ``staging``, counting the bytes really written."""
    written = 0
    extracted: list[str] = []
    for member in members:
        path = staging / member.name
        if member.is_dir:
            path.mkdir(parents=True, exist_ok=True)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        with member.open() as reader, path.open("xb") as writer:
            while chunk := reader.read(_CHUNK):
                written += len(chunk)
                if written > max_size:
                    raise _too_big(max_size)
                writer.write(chunk)
        extracted.append(member.name)
    return extracted


def _too_big(max_size: int) -> ArchiveError:
    return ArchiveError(
        f"The extracted files exceed max_size={max_size:,} bytes: the archive is bigger than "
        "allowed (or built to explode, a zip bomb)."
    )


@contextmanager
def _members(path: Path, kind: str, password: str | None) -> Iterator[list[_Member]]:
    """The archive's members, with checked names; translates the libraries' errors."""
    try:
        if kind == "zip":
            with _open_zip(path, password) as zip_:
                yield [_zip_member(zip_, info) for info in zip_.infolist()]
        else:
            with tarfile.open(path, "r:*") as tar:  # the compression is detected
                yield [_tar_member(tar, info) for info in tar.getmembers()]
    except (ArchiveError, ConfigError):  # ours: already clear (ConfigError is also a ValueError)
        raise
    except NotImplementedError as exc:  # zipfile: a compression method Python can't read
        # (before RuntimeError: it's a subclass of it)
        raise ArchiveError(f"{path.name} can't be read: {exc}.") from exc
    except RuntimeError as exc:  # zipfile: "Bad password", "File ... is encrypted"
        message = str(exc)
        if "password" in message.lower() or "encrypted" in message.lower():
            if password is None:
                raise ArchiveError(
                    f"{path.name} is encrypted: pass its password, extract_archive(..., password=...)."
                ) from exc
            raise ArchiveError(f"{path.name} is encrypted and the password is wrong.") from exc
        raise
    except (zipfile.BadZipFile, tarfile.TarError, EOFError, OSError, ValueError) as exc:
        raise ArchiveError(
            f"{path.name} is not a valid {_extension(path)} archive, or it is damaged: {exc}"
        ) from exc


def _open_zip(path: Path, password: str | None) -> Any:
    if password is None:
        return zipfile.ZipFile(path)
    pyzipper = _pyzipper()
    zip_ = pyzipper.AESZipFile(path)
    zip_.setpassword(password.encode())
    return zip_


def _zip_member(zip_: Any, info: zipfile.ZipInfo) -> _Member:
    name = _safe_name(info.filename, "name in the archive")
    # the Unix file type, when the zip records one (zips made on Windows don't): links are refused
    kind = (info.external_attr >> 16) & 0o170000
    if kind not in (0, _REGULAR, _DIRECTORY):
        raise ArchiveError(
            f"{info.filename!r} is a link or a special file: only files and folders are extracted."
        )
    return _Member(name, info.is_dir(), info.file_size, lambda: zip_.open(info))


def _tar_member(tar: tarfile.TarFile, info: tarfile.TarInfo) -> _Member:
    name = _safe_name(info.name, "name in the archive")
    if not (info.isfile() or info.isdir()):
        raise ArchiveError(
            f"{info.name!r} is a link or a special file: only files and folders are extracted."
        )

    def open_() -> IO[bytes]:
        reader = tar.extractfile(info)
        assert reader is not None  # a regular file always has a reader
        return reader

    return _Member(name, info.isdir(), info.size, open_)


# --- shared --------------------------------------------------------------------------------


def _format(path: Path) -> str:
    extension = _extension(path)
    if extension not in _FORMATS:
        known = ", ".join(_FORMATS)
        raise ArchiveError(f"{path.name}: unknown archive type. The extension must be one of: {known}.")
    return _FORMATS[extension]


def _extension(path: Path) -> str:
    name = path.name.lower()
    for extension in sorted(_FORMATS, key=len, reverse=True):  # .tar.gz before .tar
        if name.endswith(extension):
            return extension
    return path.suffix.lower()


def _safe_name(name: str, what: str) -> str:
    """``name`` as a plain relative path (``a/b.txt``): no ``..``, no absolute path, no drive."""
    clean = name.replace("\\", "/")
    parts = PurePosixPath(clean).parts
    if (
        not clean
        or clean.startswith("/")
        or (len(clean) > 1 and clean[1] == ":")  # C:...
        or any(part in ("..", "") for part in parts)
        or "\0" in clean
    ):
        raise ArchiveError(f"Unsafe {what} {name!r}: only plain relative paths, like 'reports/2026.csv'.")
    return PurePosixPath(*[part for part in parts if part != "."]).as_posix()


def _pyzipper() -> Any:
    try:
        return importlib.import_module("pyzipper")
    except ImportError:
        raise ConfigError(
            "A zip with a password needs the pyzipper package: "
            'install it with `pip install "remige[zip-password]"`.'
        ) from None
