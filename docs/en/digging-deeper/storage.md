# Storage

Storage saves and reads the application's files (reports, uploads, exports) through a single
interface: on disk or in memory, chosen by the settings, without changing the code that uses
it.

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
folder on disk, or `memory`). Without it, a service asking for `Storage` stops with a message
saying to add `StorageProvider`.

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

## More than one instance

With `local` the files are on the disk of the machine, or of the container, running the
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
STORAGE_DRIVER=local
STORAGE_ROOT=/mnt/shared/storage
```

!!! warning "`memory` is never shared"

    `MemoryStorage` lives in the memory of a single process: another process, even on the same
    machine, sees nothing. Use it only in tests and prototypes.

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

To keep the files somewhere else, implement `Storage` (`put`, `get`, `exists`, `delete`,
`files`) and register it in place of the included one, as in
[Included modules](modules.md#adding-an-implementation).
