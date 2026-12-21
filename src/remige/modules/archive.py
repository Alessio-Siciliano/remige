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
import re
import shutil
import stat
import tarfile
import tempfile
import unicodedata
import zipfile
import zlib
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, suppress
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
#: the names Windows reserves for devices, with or without an extension (``nul.txt`` too).
_WINDOWS_RESERVED = frozenset(
    {"con", "prn", "aux", "nul", *(f"com{n}" for n in range(1, 10)), *(f"lpt{n}" for n in range(1, 10))}
)
#: the characters Windows doesn't allow in a name; ``:`` also opens a hidden stream (``a.txt:x``).
_WINDOWS_CHARACTERS = re.compile(r'[<>:"|?*\x00-\x1f]')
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
    """``(name inside, file on disk)``, checked: plain relative names, each once, existing files."""
    if isinstance(files, Mapping):
        pairs = [(name, Path(source)) for name, source in files.items()]
    else:
        folder = Path(files)
        if not folder.is_dir():
            raise ArchiveError(f"{folder} is not a folder: pass a folder, or a mapping of name -> file.")
        pairs = _folder_files(folder)
    if not pairs:
        raise ArchiveError("No files to put in the archive.")
    names = _Names("the files to archive")
    entries: list[tuple[str, Path]] = []
    for name, source in pairs:
        clean = _safe_name(name, "file name")
        names.add(clean)
        if not source.is_file():
            raise ArchiveError(f"{name!r}: {source} is not a file.")
        entries.append((clean, source))
    return entries


def _folder_files(folder: Path) -> list[tuple[str, Path]]:
    """The files of ``folder``, at any depth. A link stops it: it may point outside the folder."""
    pairs: list[tuple[str, Path]] = []
    for current, folders, files in os.walk(folder):  # links to folders are listed, not followed
        for name in [*folders, *files]:
            path = Path(current, name)
            if path.is_symlink():
                raise ArchiveError(
                    f"{path.relative_to(folder).as_posix()!r} is a link: links aren't archived, they "
                    f"may point outside {folder}. Pass the files as a mapping of name -> file."
                )
            if name in files:
                pairs.append((path.relative_to(folder).as_posix(), path))
    return sorted(pairs)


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

    - every file lands inside ``destination``: a name like ``../x`` or ``/etc/x`` stops it, and
      so does a link already in ``destination`` on the way;
    - only files and folders: a link, a device or a pipe stops it;
    - at most ``max_size`` bytes in all, counted while writing (an archive's index can lie),
      and at most ``max_files`` entries, files and folders: an archive that "explodes" (a *zip
      bomb*) stops as soon as it goes over, without reading the rest;
    - a file that already exists in ``destination`` stops it: nothing is overwritten, not even
      by another extraction into the same folder at the same time;
    - if it stops, ``destination`` is as it was: the files are extracted aside first, moved in
      only at the end, and taken away again if a move fails.

    Args:
        archive: the archive; the format comes from its extension.
        destination: the folder to extract into, created if missing.
        password: for an encrypted ``.zip`` (AES-256 needs ``pip install "remige[zip-password]"``).
        max_size: the maximum total size of the extracted files, in bytes (default 1 GB).
        max_files: the maximum number of entries, files and folders (default 10,000).

    Returns:
        The extracted files, in the archive's order.

    Raises:
        ArchiveError: an unknown extension, a damaged archive, an unsafe name, a link, a limit
            exceeded, a file that already exists, a missing or wrong password, a file that
            can't be written.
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
    created = _make_folders(target)  # to take away again if it fails
    placed: list[Path] = []
    # inside the destination: on the same filesystem, so moving a file is a rename
    staging = Path(tempfile.mkdtemp(dir=target, prefix=".remige-extract-", suffix=".tmp"))
    try:
        with _members(source, kind, password) as members:
            names = _stage(members, staging, max_files, max_size)
        root = target.resolve()
        for name in names:
            _place(staging / name, root, name, target, created, placed)
        return [target / name for name in names]
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        for path in reversed(placed):
            path.unlink(missing_ok=True)
        for folder in reversed(created):  # only the empty ones: never what was already there
            with suppress(OSError):
                folder.rmdir()
        raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _make_folders(folder: Path) -> list[Path]:
    """Creates ``folder`` and its missing parents; returns the ones it created, outermost first."""
    missing: list[Path] = []
    current = folder
    while not os.path.lexists(current):
        missing.append(current)
        current = current.parent
    created: list[Path] = []
    for path in reversed(missing):
        try:
            path.mkdir()
        except FileExistsError:  # created by someone else in the meantime: not ours to remove
            continue
        except OSError as exc:
            raise ArchiveError(f"Can't create the folder {path}: {exc.strerror or exc}.") from None
        created.append(path)
    return created


def _stage(members: Iterator[_Member], staging: Path, max_files: int, max_size: int) -> list[str]:
    """Writes the files into ``staging`` one member at a time, checking the limits as it goes.

    Returns the names of the files, in the archive's order.
    """
    entries = declared = written = 0
    names = _Names("the archive")
    files: list[str] = []
    for member in members:
        entries += 1
        if entries > max_files:
            raise ArchiveError(f"The archive has more than max_files={max_files} files and folders.")
        declared += member.size
        if declared > max_size:  # from the index, before reading the data
            raise _too_big(max_size)
        names.add(member.name, is_dir=member.is_dir)
        path = staging / member.name
        try:
            if member.is_dir:
                path.mkdir(parents=True, exist_ok=True)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            written = _copy(member, path, written, max_size)
        except OSError as exc:  # e.g. the disk is full, or a name too long for the filesystem
            raise _cant_write(member.name, exc) from None
        files.append(member.name)
    return files


def _copy(member: _Member, path: Path, written: int, max_size: int) -> int:
    """Copies ``member`` to ``path``; returns the bytes written so far, this file included."""
    with member.open() as reader, path.open("xb") as writer:
        while chunk := reader.read(_CHUNK):
            written += len(chunk)
            if written > max_size:
                raise _too_big(max_size)
            writer.write(chunk)
    return written


def _place(
    staged: Path, root: Path, name: str, target: Path, created: list[Path], placed: list[Path]
) -> None:
    """Moves ``staged`` to ``name`` in the destination, never following a link, never overwriting.

    The folders on the way are created (and added to ``created``); the file is added to
    ``placed`` as soon as it's ours, so that a failure can take it away again.
    """
    *folders, file_name = PurePosixPath(name).parts
    try:
        current = root
        for part in folders:
            current = current / part
            try:
                os.mkdir(current)
                created.append(current)
                continue
            except FileExistsError:
                pass
            mode = os.lstat(current).st_mode
            shown = current.relative_to(root).as_posix()
            if stat.S_ISLNK(mode):
                raise ArchiveError(
                    f"{shown!r} in {target} is a link: extracting doesn't follow links, so that "
                    "nothing ends up outside the folder."
                )
            if not stat.S_ISDIR(mode):
                raise ArchiveError(
                    f"{shown!r} is a file in {target}, and the archive has {name!r} inside it."
                )
        final = current / file_name
        try:
            # the name is claimed first, atomically: if it exists (also a link, or a file another
            # extraction has just put there) it stops here; then the content takes its place
            os.close(os.open(final, os.O_WRONLY | os.O_CREAT | os.O_EXCL))
        except FileExistsError:
            raise ArchiveError(
                f"{name!r} already exists in {target}: extract into an empty folder, or move it first."
            ) from None
        placed.append(final)
        os.replace(staged, final)
    except OSError as exc:  # e.g. a filesystem without room, or that refuses the name
        raise _cant_write(name, exc) from None


class _Names:
    """The names seen so far: each once, and never both a file and a folder.

    Two names are the same if they differ only in case or in the Unicode form of an accent
    (``Ab.txt`` and ``ab.txt``, an accented letter as one or two code points): on Windows and macOS
    they are the same file. ``Straße`` and ``STRASSE`` are different.
    """

    def __init__(self, where: str) -> None:
        self.where = where
        self.files: dict[str, str] = {}
        self.folders: set[str] = set()

    def add(self, name: str, *, is_dir: bool = False) -> None:
        key = _key(name)
        for parent in PurePosixPath(name).parents:
            parent_key = _key(parent.as_posix())
            if parent_key in self.files:
                raise ArchiveError(f"{self.files[parent_key]!r} is both a file and a folder in {self.where}.")
            if parent_key != ".":
                self.folders.add(parent_key)
        if is_dir:
            if key in self.files:
                raise ArchiveError(f"{name!r} is both a file and a folder in {self.where}.")
            self.folders.add(key)
            return
        if key in self.folders:
            raise ArchiveError(f"{name!r} is both a file and a folder in {self.where}.")
        if key in self.files:
            raise ArchiveError(f"{name!r} is in {self.where} twice.")
        self.files[key] = name


def _key(name: str) -> str:
    return unicodedata.normalize("NFC", name).lower()


def _too_big(max_size: int) -> ArchiveError:
    return ArchiveError(
        f"The extracted files exceed max_size={max_size:,} bytes: the archive is bigger than "
        "allowed (or built to explode, a zip bomb)."
    )


def _cant_write(name: str, exc: OSError) -> ArchiveError:
    return ArchiveError(f"Can't extract {name!r}: {exc.strerror or exc}.")


@contextmanager
def _members(path: Path, kind: str, password: str | None) -> Iterator[Iterator[_Member]]:
    """The archive's members, read one at a time, with checked names; translates the libraries' errors."""
    try:
        if kind == "zip":
            with _open_zip(path, password) as zip_:
                yield (_zip_member(zip_, info) for info in zip_.infolist())
        else:
            with tarfile.open(path, "r:*") as tar:  # the compression is detected
                # one header at a time: a limit stops it before the rest is decompressed
                yield (_tar_member(tar, info) for info in tar)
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
    except (zipfile.BadZipFile, tarfile.TarError, zlib.error, EOFError, OSError, ValueError) as exc:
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
    """``name`` as a plain relative path (``a/b.txt``) that is valid everywhere.

    No ``..``, no absolute path, no drive (``C:``), and nothing Windows refuses or reads
    otherwise: reserved names (``CON``, ``nul.txt``), the characters ``<>:"|?*`` (``a.txt:x`` is
    a hidden stream there), control characters, a dot or a space at the end of a part.
    """
    clean = name.replace("\\", "/")
    parts = PurePosixPath(clean).parts
    if not clean or clean.startswith("/") or any(part in ("..", "") for part in parts) or "\0" in clean:
        raise ArchiveError(f"Unsafe {what} {name!r}: only plain relative paths, like 'reports/2026.csv'.")
    for part in parts:
        stem = part.split(".", 1)[0].rstrip(" ").lower()
        if _WINDOWS_CHARACTERS.search(part) or part.endswith((".", " ")) or stem in _WINDOWS_RESERVED:
            raise ArchiveError(
                f"Unsafe {what} {name!r}: {part!r} isn't a valid name on Windows (reserved names like "
                'CON or NUL, the characters <>:"|?*, a dot or a space at the end).'
            )
    return PurePosixPath(*[part for part in parts if part != "."]).as_posix()


def _pyzipper() -> Any:
    try:
        return importlib.import_module("pyzipper")
    except ImportError:
        raise ConfigError(
            "A zip with a password needs the pyzipper package: "
            'install it with `pip install "remige[zip-password]"`.'
        ) from None
