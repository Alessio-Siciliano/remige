# Storage

Lo storage salva e legge i file dell'applicazione (report, caricamenti, esportazioni) con
un'interfaccia sola: su disco o in memoria, lo scelgono le impostazioni, senza cambiare il
codice che lo usa.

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

Con `StorageProvider` puoi chiedere `Storage`, scelto da `STORAGE_DRIVER` (`local`, una
cartella su disco, o `memory`). Senza, un servizio che chiede `Storage` si ferma con un
messaggio che dice di aggiungere `StorageProvider`.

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

| Metodo | Cosa fa |
|---|---|
| `put(path, content)` | scrive un file (`str` o `bytes`), creando le cartelle |
| `get(path)` | il contenuto in `bytes` |
| `get_text(path, encoding="utf-8")` | il contenuto come testo |
| `exists(path)` | se il file c'è |
| `delete(path)` | elimina il file; `True` se c'era |
| `files(folder="")` | i file della cartella e delle sottocartelle, in ordine |

```python
storage.put("reports/january.csv", "name;total\nAda;3")
storage.get_text("reports/january.csv")       # "name;total\nAda;3"
storage.files("reports")                      # ["reports/january.csv"]
storage.exists("reports/february.csv")        # False
storage.delete("reports/january.csv")         # True
```

### I driver

| `STORAGE_DRIVER` | Implementazione |
|---|---|
| `local` (default) | `LocalStorage`: file nella cartella `STORAGE_ROOT` (default `storage`) |
| `memory` | `MemoryStorage`: in memoria, per test e prototipi |

### Percorsi sicuri

I percorsi sono **relativi** alla cartella dello storage e usano `/`. Un percorso che prova a
uscirne (`../secrets`, `/etc/passwd`, un link simbolico verso l'esterno) solleva
`UnsafePathError` prima di toccare il disco: un nome di file scelto da un utente non può
leggere o scrivere fuori dallo storage.

```python
storage.get("../../etc/passwd")   # UnsafePathError
```

## Più istanze

Con `local` i file stanno sul disco della macchina, o del container, che esegue l'applicazione.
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
STORAGE_DRIVER=local
STORAGE_ROOT=/mnt/shared/storage
```

!!! warning "`memory` non è mai condiviso"

    `MemoryStorage` vive nella memoria di un solo processo: un altro processo, anche sulla
    stessa macchina, non vede niente. Usalo solo nei test e nei prototipi.

## Nei test

Con `STORAGE_DRIVER=memory` (o `app.override(Storage, MemoryStorage())`) i file restano in
memoria e spariscono alla fine del test:

```python
from remige.modules.storage import MemoryStorage, Storage


def test_report(app: Application) -> None:
    storage = MemoryStorage()
    with app.override(Storage, storage), app.scope():
        app.resolve(Report).save("january", ["name;total", "Ada;3"])
    assert storage.get_text("reports/january.csv") == "name;total\nAda;3"
```

## Un altro storage

Per tenere i file da un'altra parte implementa `Storage` (`put`, `get`, `exists`, `delete`,
`files`) e registralo al posto di quello incluso, come in
[Moduli inclusi](modules.md#aggiungere-unimplementazione).
