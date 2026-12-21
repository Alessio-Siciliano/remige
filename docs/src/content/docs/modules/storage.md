---
title: "Storage"
---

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

```python title="app/services/report.py"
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
| `read_csv(path, delimiter=",", encoding="utf-8-sig")` | reads a CSV file: a list of rows, each a dictionary with the header's names as keys |
| `write_csv(path, rows, fieldnames=None, delimiter=",", encoding="utf-8", escape_formulas=False)` | writes the rows (dictionaries) to a CSV file, header first, creating the folders; `escape_formulas=True` for a file people open in Excel ([details](#formulas-in-a-csv-escape_formulas)) |
| `path(path)` | the real path on disk, a `pathlib.Path`, after checking that it doesn't leave the folder: for everything else |

<!-- test: run and compare -->
```python title="script.py"
from remige.modules.storage import Storage

storage = Storage("storage")   # in an application: ask for Storage in the constructor
storage.put("reports/january.csv", "name;total\nAda;3")   # writes the file
print(storage.files("reports"))                           # the files of the folder
print(storage.path("reports/january.csv"))                # the real path, a pathlib.Path
```

```text
['reports/january.csv']
/srv/shop/storage/reports/january.csv
```

`put` writes the file; `files` and `path` **return** a value for your code to use (e.g.
`for name in storage.files("reports"):`, or `storage.path("reports/january.csv").read_text()`).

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
file = storage.path("imports/old.txt")

if file.is_file():
    text = file.read_text()
    file.replace(storage.path("imports/done.txt"))   # done: rename it
```

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">Only `put` and `write_csv` create the folders</span>


Writing, moving or copying with `pathlib` and `shutil` into a folder that doesn't exist
raises `FileNotFoundError`. Use `put`, or create the folder first:
`target.parent.mkdir(parents=True, exist_ok=True)`.

</div>
</div>

### CSV

`write_csv` writes a list of dictionaries, `read_csv` gives it back:

<!-- test: run and compare -->
```python
from remige.modules.storage import Storage

storage = Storage("storage")   # in an application: ask for Storage in the constructor
storage.write_csv(
    "export/users.csv",
    [{"name": "Ada", "email": "ada@example.com"}, {"name": "Bob", "email": "bob@example.com"}],
)
print(storage.path("export/users.csv").read_text(), end="")
print(storage.read_csv("export/users.csv"))
```

```text
name,email
Ada,ada@example.com
Bob,bob@example.com
[{'name': 'Ada', 'email': 'ada@example.com'}, {'name': 'Bob', 'email': 'bob@example.com'}]
```

- **The header** is the keys of the first row. Pass `fieldnames=["email", "name"]` for another
  order, or to write the header with no rows.
- **The values are text** when you read them, as in every CSV: `int(row["total"])` if you need
  a number. When you write, every value becomes text, and `None` an empty cell.
- **The separator** is `,`. Files saved by Excel in Italian often use `;`:
  `read_csv(path, delimiter=";")`.
- **Files from Excel.** `read_csv` reads UTF-8 with or without the BOM, the invisible
  character Excel sometimes puts at the start. Older files are often `cp1252`: pass
  `encoding="cp1252"`. To make Excel show the accents of a file you write, use
  `write_csv(..., encoding="utf-8-sig")`.
- **Rows that don't match the header.** When reading, a row with fewer values gets `""` for the
  missing ones, and one with more values is an error. When writing, a column that isn't in the
  header is an error, and nothing is written. The errors are `ValueError`s, with the file and
  the line:

```text
'imports/old.csv' is not utf-8 text. If it comes from Excel, try encoding="cp1252".
'imports/old.csv', line 7: more values than the columns of the header.
'export/users.csv': row 2 has columns that aren't in the header: age.
```

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Very big files</span>


`read_csv` loads the whole file in memory: fine up to some tens of MB. For a bigger one,
read it one row at a time with the `csv` module, on the path:

```python
import csv

with storage.path("imports/huge.csv").open(newline="", encoding="utf-8-sig") as f:
    for row in csv.DictReader(f):
        ...
```

</div>
</div>

### Formulas in a CSV: `escape_formulas`

Excel, LibreOffice and Google Sheets run a cell that starts with `=`, `+`, `-` or `@` as a
**formula**. When the values come from users, that is an attack ("CSV injection"): Bob writes
a formula as the note of his profile, you export the customers, a colleague opens the file and
the formula runs on their computer. With `escape_formulas=True` those texts get a `'` in front:

<!-- test: run and compare -->
```python
from remige.modules.storage import Storage

storage = Storage("storage")
rows = [
    {"name": "Ada", "phone": "+39 333 1234567", "note": "Customer since 2020"},
    {"name": "Bob", "phone": "", "note": '=HYPERLINK("http://evil.example","Click here")'},
]
storage.write_csv("export/contacts.csv", rows)
print(storage.path("export/contacts.csv").read_text())
storage.write_csv("export/contacts.csv", rows, escape_formulas=True)
print(storage.path("export/contacts.csv").read_text(), end="")
```

```text
name,phone,note
Ada,+39 333 1234567,Customer since 2020
Bob,,"=HYPERLINK(""http://evil.example"",""Click here"")"

name,phone,note
Ada,'+39 333 1234567,Customer since 2020
Bob,,"'=HYPERLINK(""http://evil.example"",""Click here"")"
```

What the colleague sees in Excel:

| | without `escape_formulas` | with `escape_formulas=True` |
|---|---|---|
| Bob's note | <u>Click here</u>: a **working link** to Bob's site | `=HYPERLINK("http://evil.example","Click here")`: plain text |
| Ada's phone | `+39 333 1234567` | `+39 333 1234567` |

For Excel a `'` at the start means "this cell is text, don't compute it", and it doesn't show
it. Ada's note doesn't change: it doesn't start with one of those characters.

- Only **texts** that start with `=`, `+`, `-`, `@`, a tab or a carriage return change, the
  header too; numbers (`-5`) and the other values stay as they are.
- It is **off by default**, because the `'` is really in the file: Excel hides it, a program
  doesn't. A program that reads the file (an import, `read_csv`) gets `'+39 333 1234567`, a
  wrong phone number. So: `escape_formulas=True` for files people open in a spreadsheet, off for
  files programs read.

### JSON

There are no JSON functions: with `put` and `path` it's already one line, with Python's
`json` module.

<!-- test: run and compare -->
```python
import json

from remige.modules.storage import Storage

storage = Storage("storage")   # in an application: ask for Storage in the constructor

summary = {"imported": 3, "note": "café"}
storage.put("export/summary.json", json.dumps(summary, indent=2, ensure_ascii=False))

print(storage.path("export/summary.json").read_text())
print(json.loads(storage.path("export/summary.json").read_text()))
```

```text
{
  "imported": 3,
  "note": "café"
}
{'imported': 3, 'note': 'café'}
```

- **`indent=2`** writes one key per line: a file you can read and compare in git.
- **`ensure_ascii=False`** writes `"café"` as it is, instead of `"caf\u00e9"`. `put` saves the
  text as UTF-8.
- **Dates and decimals** aren't JSON: `json.dumps` raises `TypeError`. Turn them into text
  first (`when.isoformat()`, `str(price)`), or pass `default=str`.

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
storage.path("../../etc/passwd")
```

```text
UnsafePathError: Path not allowed: '../../etc/passwd' is outside the storage folder.
```

### Several files in one archive

To put files of the storage into one `.zip` or `.tar.gz` (an export to send, a backup), or to
extract safely one that a user uploaded, use `storage.path(...)` with the functions of
[Archives](archives.md#with-storage-and-mail).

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

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">The log doesn't go in the shared folder</span>

`LOG_FILE` doesn't depend on `STORAGE_ROOT`: `LOG_FILE=storage/logs/app.log` starts from the
folder the application runs in, so it stays on the local disk even when the storage is on a
shared folder. Leave it there. If `LOG_FILE` points to the shared
folder, every instance writes to the same file. On a network folder the lines written by
different machines can get mixed, and you can't tell which instance wrote which line.

In containers, use the `console` channel: the platform collects the log of every instance on
its own. With files, give each instance its own file, on a disk that isn't shared
([the channels](logging.md#where-the-log-goes-the-channels)).

=== "Containers"

    ```ini title=".env.production"
    STORAGE_ROOT=/mnt/shared/storage
    LOG_CHANNELS=console
    ```

=== "Servers, with files"

    ```ini title=".env.production"
    STORAGE_ROOT=/mnt/shared/storage
    LOG_CHANNELS=console,daily
    LOG_FILE=/var/log/shop/app.log
    ```

    `/var/log/shop` is on the local disk of each server: every machine keeps its own files.

</div>
</div>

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
