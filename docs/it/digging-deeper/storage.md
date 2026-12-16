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
| `get_bytes(path)` | legge il file, in `bytes` |
| `get_text(path, encoding="utf-8")` | legge il file come testo |
| `exists(path)` | dice se il file c'è |
| `delete(path)` | cancella il file; `True` se c'era |
| `files(directory="")` | elenca i file di una cartella e delle sottocartelle, in ordine |
| `path(path)` | il percorso vero sul disco, dopo aver controllato che non esca dalla cartella: tutte le altre ci passano |

```python
storage.put("reports/january.csv", "name;total\nAda;3")
storage.get_text("reports/january.csv")       # "name;total\nAda;3"
storage.files("reports")                      # ["reports/january.csv"]
storage.exists("reports/february.csv")        # False
storage.delete("reports/january.csv")         # True
```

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
storage.get_bytes("../../etc/passwd")   # UnsafePathError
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
    assert app.resolve(Storage).get_text("reports/january.csv") == "name;total\nAda;3"
```
