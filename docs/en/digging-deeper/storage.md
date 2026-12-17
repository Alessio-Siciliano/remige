# Storage

Storage saves and reads the application's files (reports, uploads, exports) in one folder on
disk, `STORAGE_ROOT`, and refuses any path that would leave it.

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

With `StorageProvider` you can ask for `Storage`, which works on the `STORAGE_ROOT` folder.
Without it, a service asking for `Storage` stops with a message saying to add
`StorageProvider`.

## Using it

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

| Function | What it does |
|---|---|
| `Storage(root)` | creates the storage on the `root` folder (the provider does it for you, with `STORAGE_ROOT`) |
| `put(path, content)` | creates or overwrites a file with that content (`str` or `bytes`), creating the folders |
| `files(directory="")` | lists the files of a folder and its subfolders, sorted |
| `path(path)` | the real path on disk, a `pathlib.Path`, after checking that it doesn't leave the folder: for everything else |

```python
storage.put("reports/january.csv", "name;total\nAda;3")
storage.files("reports")                      # ['reports/january.csv']
storage.path("reports/january.csv")           # PosixPath('/srv/shop/storage/reports/january.csv')
```

### Everything else: `path()` and Python

To read, open, move, copy or delete a file, ask the storage for its path and use Python's
`pathlib` and `shutil`, with their documentation. The storage adds only the right folder and
the check on the path.

| To | Write |
|---|---|
| read it as text | `storage.path("imports/old.csv").read_text()` |
| read it as bytes | `storage.path("photos/ada.jpg").read_bytes()` |
| open it, a big one too, one line at a time | `with storage.path("imports/old.csv").open() as f:` |
| check that it's there | `storage.path("imports/old.csv").is_file()` |
| delete it | `storage.path("imports/old.csv").unlink(missing_ok=True)` |
| move or rename it | `storage.path("imports/old.csv").replace(storage.path("imports/done.csv"))` |
| copy it | `shutil.copy(storage.path("reports/january.csv"), storage.path("reports/copy.csv"))` |

```python
import csv

file = storage.path("imports/old.csv")

with file.open(newline="") as f:   # newline="" is what the csv module wants
    for row in csv.DictReader(f):
        print(row["email"])

file.replace(storage.path("imports/done.csv"))   # done: rename it
```

!!! note "Only `put` creates the folders"

    Writing, moving or copying with `pathlib` and `shutil` into a folder that doesn't exist
    raises `FileNotFoundError`. Use `put`, or create the folder first:
    `target.parent.mkdir(parents=True, exist_ok=True)`.

### The folder

`STORAGE_ROOT` is the folder on disk where the storage keeps the files.

- The default is `storage`.
- A relative path starts from the folder you run the application from, which is the project
  folder. It's the same rule as the other settings with a path, such as `MAIL_PATH`.
- An absolute path, for example `/srv/shop/storage`, is used as it is.
- It doesn't need to exist first: `put` creates it the first time it writes.

```ini title=".env"
STORAGE_ROOT=storage
```

### Safe paths

Paths are **relative** to the storage folder and use `/`. A path that tries to escape it
(`../secrets`, `/etc/passwd`, a symbolic link pointing outside) raises `UnsafePathError` before
touching the disk: a file name chosen by a user cannot read or write outside the storage.

```python
storage.path("../../etc/passwd")   # UnsafePathError
```

## More than one instance

The files are on the disk of the machine, or of the container, running the
application. That's fine as long as there is one. When there are more, each has its own disk,
and a file written by one is not seen by the others. It happens when:

- the web application and the worker of the queue run separately;
- the same application runs in several copies (several pods on Kubernetes, several instances on
  Cloud Run).

The typical case is an email in the queue with `Attachment.from_storage(...)`: the web
application writes the file, the worker reads it when sending
([Mail](mail.md#attachments)). If they don't share the storage, the worker doesn't find it.

The solution is a **shared folder**: every instance mounts the same volume, and `STORAGE_ROOT`
points there. The code doesn't change.

| Where | The shared folder |
|---|---|
| Docker Compose | one named volume, mounted in every service ([tutorial](../tutorial/deploy.md#trying-it-with-docker-compose)) |
| Kubernetes | a `PersistentVolumeClaim` with access mode `ReadWriteMany`, mounted in every pod |
| Cloud Run | an NFS volume (e.g. Filestore), mounted in the service |
| A server | a network folder (e.g. NFS) mounted on every machine |

```ini title=".env.production"
STORAGE_ROOT=/mnt/shared/storage
```

## In tests

The tests use the real files, in a temporary folder: the `tests/conftest.py` of
`remige new` sets `STORAGE_ROOT` to a new empty folder for every test, which pytest deletes
later (`tmp_path`).

```python title="tests/conftest.py"
config = Config(
    {
        # ... the other test settings
        "STORAGE_ROOT": str(tmp_path / "storage"),  # an empty folder for every test
    }
)
```

A test writes and reads with the same `Storage` as the application:

```python
from remige.modules.storage import Storage


def test_report(app: Application) -> None:
    with app.scope():
        app.resolve(Report).save("january", ["name;total", "Ada;3"])
    assert app.resolve(Storage).path("reports/january.csv").read_text() == "name;total\nAda;3"
```
