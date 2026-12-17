# Storage

Lo storage salva e legge i file dell'applicazione (report, caricamenti, esportazioni) in una
cartella sul disco, `STORAGE_ROOT`, e rifiuta qualsiasi percorso che ne uscirebbe.

## Attivarlo

Il modulo è **spento** finché non aggiungi `StorageProvider` ai provider dell'applicazione. In un
progetto creato con `remige new` la lista è `ENABLED_PROVIDERS`, in `bootstrap/app.py`:

```python title="bootstrap/app.py"
from providers.app_provider import AppProvider
from remige import Application, StorageProvider

ENABLED_PROVIDERS = [
    StorageProvider,
    AppProvider,
]

app = Application(providers=ENABLED_PROVIDERS)
```

Con `StorageProvider` puoi chiedere `Storage`, che lavora sulla cartella `STORAGE_ROOT`.
Senza, un servizio che chiede `Storage` si ferma con un messaggio che dice di aggiungere
`StorageProvider`.

## Usarlo

```python
from remige.modules.storage import Storage


class Report:
    def __init__(self, storage: Storage) -> None:
        self.storage = storage

    def save(self, month: str, rows: list[str]) -> None:
        self.storage.put(f"reports/{month}.csv", "\n".join(rows))   # crea le cartelle intermedie
```

| Chiedi | Scope | Provider |
|---|---|---|
| `Storage` | `app_singleton` | `StorageProvider` |

| Funzione | Cosa fa |
|---|---|
| `Storage(root)` | crea lo storage sulla cartella `root` (lo fa il provider per te, con `STORAGE_ROOT`) |
| `put(path, content)` | crea o sovrascrive un file con quel contenuto (`str` o `bytes`), creando le cartelle |
| `files(directory="")` | elenca i file di una cartella e delle sottocartelle, in ordine |
| `path(path)` | il percorso vero sul disco, un `pathlib.Path`, dopo aver controllato che non esca dalla cartella: per tutto il resto |

```python
storage.put("reports/january.csv", "name;total\nAda;3")
storage.files("reports")                      # ['reports/january.csv']
storage.path("reports/january.csv")           # PosixPath('/srv/shop/storage/reports/january.csv')
```

### Tutto il resto: `path()` e Python

Per leggere, aprire, spostare, copiare o cancellare un file, chiedi allo storage il suo percorso
e usa `pathlib` e `shutil` di Python, con la loro documentazione. Lo storage aggiunge solo la
cartella giusta e il controllo sul percorso.

| Per | Scrivi |
|---|---|
| leggerlo come testo | `storage.path("imports/old.csv").read_text()` |
| leggerlo in byte | `storage.path("photos/ada.jpg").read_bytes()` |
| aprirlo, anche grosso, una riga alla volta | `with storage.path("imports/old.csv").open() as f:` |
| controllare che ci sia | `storage.path("imports/old.csv").is_file()` |
| cancellarlo | `storage.path("imports/old.csv").unlink(missing_ok=True)` |
| spostarlo o rinominarlo | `storage.path("imports/old.csv").replace(storage.path("imports/done.csv"))` |
| copiarlo | `shutil.copy(storage.path("reports/january.csv"), storage.path("reports/copy.csv"))` |

```python
import csv

file = storage.path("imports/old.csv")

with file.open(newline="") as f:   # newline="" è quello che vuole il modulo csv
    for row in csv.DictReader(f):
        print(row["email"])

file.replace(storage.path("imports/done.csv"))   # fatto: lo rinomina
```

!!! note "Solo `put` crea le cartelle"

    Scrivere, spostare o copiare con `pathlib` e `shutil` in una cartella che non esiste
    solleva `FileNotFoundError`. Usa `put`, oppure crea prima la cartella:
    `target.parent.mkdir(parents=True, exist_ok=True)`.

### La cartella

`STORAGE_ROOT` è la cartella sul disco dove lo storage tiene i file.

- Il default è `storage`.
- Un percorso relativo parte dalla cartella da cui lanci l'app, cioè quella del progetto. È la
  stessa regola delle altre impostazioni con un percorso, come `MAIL_PATH`.
- Un percorso assoluto, per esempio `/srv/shop/storage`, vale così com'è.
- Non serve crearla prima: la crea `put` la prima volta che scrive.

```ini title=".env"
STORAGE_ROOT=storage
```

### Percorsi sicuri

I percorsi sono **relativi** alla cartella dello storage e usano `/`. Un percorso che prova a
uscirne (`../secrets`, `/etc/passwd`, un link simbolico verso l'esterno) solleva
`UnsafePathError` prima di toccare il disco: un nome di file scelto da un utente non può
leggere o scrivere fuori dallo storage.

```python
storage.path("../../etc/passwd")   # UnsafePathError
```

## Più istanze

I file stanno sul disco della macchina, o del container, che esegue l'applicazione.
Va bene finché ce n'è una sola. Quando sono di più, ognuna ha il suo disco, e un file scritto da
una non lo vedono le altre. Succede quando:

- l'applicazione web e il worker della coda girano separati;
- la stessa applicazione gira in più copie (più pod su Kubernetes, più istanze su Cloud Run).

Il caso tipico è un'email in coda con `Attachment.from_storage(...)`: l'applicazione web scrive
il file, il worker lo legge al momento dell'invio ([Mail](mail.md#allegati)). Se non
condividono lo storage, il worker non lo trova.

La soluzione è una **cartella condivisa**: ogni istanza monta lo stesso volume, e
`STORAGE_ROOT` punta lì. Il codice non cambia.

| Dove | La cartella condivisa |
|---|---|
| Docker Compose | un volume con nome, montato in ogni servizio ([tutorial](../tutorial/deploy.md#provarla-con-docker-compose)) |
| Kubernetes | un `PersistentVolumeClaim` con modalità di accesso `ReadWriteMany`, montato in ogni pod |
| Cloud Run | un volume NFS (per esempio Filestore), montato nel servizio |
| Un server | una cartella di rete (per esempio NFS) montata su ogni macchina |

```ini title=".env.production"
STORAGE_ROOT=/mnt/shared/storage
```

## Nei test

I test usano i file veri, in una cartella temporanea: il `tests/conftest.py` di `remige new`
imposta `STORAGE_ROOT` su una cartella nuova e vuota per ogni test, che pytest poi cancella
(`tmp_path`).

```python title="tests/conftest.py"
config = Config(
    {
        # ... le altre impostazioni dei test
        "STORAGE_ROOT": str(tmp_path / "storage"),  # una cartella vuota per ogni test
    }
)
```

Un test scrive e legge con lo stesso `Storage` dell'applicazione:

```python
from remige.modules.storage import Storage


def test_report(app: Application) -> None:
    with app.scope():
        app.resolve(Report).save("january", ["name;total", "Ada;3"])
    assert app.resolve(Storage).path("reports/january.csv").read_text() == "name;total\nAda;3"
```
