# Storage and zip archives

Storage saves and reads the application's files (reports, uploads, exports) through a single
interface: today on disk or in memory, tomorrow on a cloud service, without changing the code
that uses it.

## Enabling it

The module is **off** until you add `StorageProvider` to the application's providers. In a project
created with `remige new` the list is `ENABLED_PROVIDERS`, in `bootstrap/app.py`:

```python title="bootstrap/app.py"
from providers.app_provider import AppProvider
from remige import Application, StorageProvider

ENABLED_PROVIDERS = [
    StorageProvider,
    AppProvider,
]

app = Application(providers=ENABLED_PROVIDERS)
```

With `StorageProvider` you can ask for `Storage`, chosen by `STORAGE_DRIVER` (`local`, a
folder on disk, or `memory`), and `ZipArchiver`, which works on the same storage and needs no
registering. Without it, a service asking for `Storage` or `ZipArchiver` stops with a message
saying to add `StorageProvider`.

## Storage

```python
from remige.modules.storage import Storage


class Report:
    def __init__(self, storage: Storage) -> None:
        self.storage = storage

    def save(self, month: str, rows: list[str]) -> None:
        self.storage.put(f"reports/{month}.csv", "\n".join(rows))   # creates intermediate folders
```

| Ask for | Scope | Provider |
|---|---|---|
| `Storage` | `app_singleton` | `StorageProvider` |

| Method | What it does |
|---|---|
| `put(path, content)` | writes a file (`str` or `bytes`), creating the folders |
| `get(path)` | the content as `bytes` |
| `get_text(path, encoding="utf-8")` | the content as text |
| `exists(path)` | whether the file exists |
| `delete(path)` | deletes the file; `True` if it existed |
| `files(folder="")` | the files in the folder and its subfolders, sorted |

```python
storage.put("reports/january.csv", "name;total\nAda;3")
storage.get_text("reports/january.csv")       # "name;total\nAda;3"
storage.files("reports")                      # ["reports/january.csv"]
storage.exists("reports/february.csv")        # False
storage.delete("reports/january.csv")         # True
```

### Drivers

| `STORAGE_DRIVER` | Implementation |
|---|---|
| `local` (default) | `LocalStorage`: files in the `STORAGE_ROOT` folder (default `storage`) |
| `memory` | `MemoryStorage`: in memory, for tests and prototypes |

### Safe paths

Paths are **relative** to the storage folder and use `/`. A path that tries to escape it
(`../secrets`, `/etc/passwd`, a symbolic link pointing outside) raises `UnsafePathError` before
touching the disk: a file name chosen by a user cannot read or write outside the storage.

```python
storage.get("../../etc/passwd")   # UnsafePathError
```

## Zip archives

`ZipArchiver` creates and extracts zip archives in the storage. It is a concrete class: it does
not need to be registered, the active storage is enough.

```python
from remige.modules.archive import ZipArchiver
from remige.modules.storage import Storage


class Backup:
    def __init__(self, storage: Storage, archiver: ZipArchiver) -> None:
        self.storage = storage
        self.archiver = archiver

    def reports(self) -> str:
        # base="reports": inside the archive "reports/january.csv" becomes "january.csv"
        return self.archiver.create("backup/reports.zip", self.storage.files("reports"), base="reports")
```

| Method | What it does |
|---|---|
| `create(destination, files, base="")` | creates the zip with files from the storage; returns its path |
| `names(archive)` | the names of the files in the archive |
| `extract(archive, destination="", max_bytes=100 MB)` | extracts into the storage; returns the paths written |

```python
archiver.names("backup/reports.zip")                    # ["january.csv", "february.csv"]
archiver.extract("backup/reports.zip", "restore")       # ["restore/january.csv", ...]
```

!!! success "Safe extraction"

    `extract` is protected against the two classic zip attacks: names that escape the
    destination folder (*zip slip*) and archives that expand without limit (*zip bomb*, beyond
    `max_bytes`). In both cases it raises `UnsafePathError` **without writing anything**. You can
    safely extract zips uploaded by users too.

## In tests

With `STORAGE_DRIVER=memory` (or `app.override(Storage, MemoryStorage())`) files stay in memory
and disappear at the end of the test:

```python
from remige.modules.storage import MemoryStorage, Storage


def test_report(app: Application) -> None:
    storage = MemoryStorage()
    with app.override(Storage, storage), app.scope():
        app.resolve(Report).save("january", ["name;total", "Ada;3"])
    assert storage.get_text("reports/january.csv") == "name;total\nAda;3"
```

## Another storage

For S3, Google Cloud Storage or another service implement `Storage` (`put`, `get`, `exists`,
`delete`, `files`) and register it in place of the included one, as in
[Included modules](modules.md#adding-an-implementation). `ZipArchiver` works with any storage.
