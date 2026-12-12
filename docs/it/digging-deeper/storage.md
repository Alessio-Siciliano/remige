# Storage e archivi zip

Lo storage salva e legge i file dell'applicazione (report, caricamenti, esportazioni) con
un'interfaccia sola: oggi su disco o in memoria, domani su un servizio cloud, senza cambiare il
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
cartella su disco, o `memory`), e `ZipArchiver`, che lavora sullo stesso storage e non va
registrato. Senza, un servizio che chiede `Storage` o `ZipArchiver` si ferma con un messaggio
che dice di aggiungere `StorageProvider`.

## Lo storage

```python
from remige.modules.storage import Storage


class Report:
    def __init__(self, storage: Storage) -> None:
        self.storage = storage

    def salva(self, mese: str, righe: list[str]) -> None:
        self.storage.put(f"report/{mese}.csv", "\n".join(righe))   # crea le cartelle intermedie
```

| Chiedi | Scope | Provider |
|---|---|---|
| `Storage` | `app_singleton` | `StorageProvider` |

| Metodo | Cosa fa |
|---|---|
| `put(percorso, contenuto)` | scrive un file (`str` o `bytes`), creando le cartelle |
| `get(percorso)` | il contenuto in `bytes` |
| `get_text(percorso, encoding="utf-8")` | il contenuto come testo |
| `exists(percorso)` | se il file c'è |
| `delete(percorso)` | elimina il file; `True` se c'era |
| `files(cartella="")` | i file della cartella e delle sottocartelle, in ordine |

```python
storage.put("report/gennaio.csv", "nome;totale\nAda;3")
storage.get_text("report/gennaio.csv")        # "nome;totale\nAda;3"
storage.files("report")                       # ["report/gennaio.csv"]
storage.exists("report/febbraio.csv")         # False
storage.delete("report/gennaio.csv")          # True
```

### I driver

| `STORAGE_DRIVER` | Implementazione |
|---|---|
| `local` (default) | `LocalStorage`: file nella cartella `STORAGE_ROOT` (default `storage`) |
| `memory` | `MemoryStorage`: in memoria, per test e prototipi |

### Percorsi sicuri

I percorsi sono **relativi** alla cartella dello storage e usano `/`. Un percorso che prova a
uscirne (`../segreti`, `/etc/passwd`, un link simbolico verso l'esterno) solleva
`UnsafePathError` prima di toccare il disco: un nome di file scelto da un utente non può
leggere o scrivere fuori dallo storage.

```python
storage.get("../../etc/passwd")   # UnsafePathError
```

## Archivi zip

`ZipArchiver` crea ed estrae archivi zip nello storage. È una classe concreta: non va
registrata, basta lo storage attivo.

```python
from remige.modules.archive import ZipArchiver
from remige.modules.storage import Storage


class Backup:
    def __init__(self, storage: Storage, archiver: ZipArchiver) -> None:
        self.storage = storage
        self.archiver = archiver

    def report(self) -> str:
        # base="report": nell'archivio "report/gennaio.csv" diventa "gennaio.csv"
        return self.archiver.create("backup/report.zip", self.storage.files("report"), base="report")
```

| Metodo | Cosa fa |
|---|---|
| `create(destinazione, files, base="")` | crea lo zip con i file dello storage; restituisce il percorso |
| `names(archivio)` | i nomi dei file nell'archivio |
| `extract(archivio, destinazione="", max_bytes=100 MB)` | estrae nello storage; restituisce i percorsi scritti |

```python
archiver.names("backup/report.zip")                     # ["gennaio.csv", "febbraio.csv"]
archiver.extract("backup/report.zip", "ripristino")     # ["ripristino/gennaio.csv", ...]
```

!!! success "Estrazioni sicure"

    `extract` è protetto contro i due attacchi classici degli zip: i nomi che escono dalla
    cartella di destinazione (*zip slip*) e gli archivi che si espandono a dismisura (*zip
    bomb*, oltre `max_bytes`). In entrambi i casi solleva `UnsafePathError` **senza scrivere
    nulla**. Puoi estrarre anche zip caricati dagli utenti.

## Nei test

Con `STORAGE_DRIVER=memory` (o `app.override(Storage, MemoryStorage())`) i file restano in
memoria e spariscono alla fine del test:

```python
from remige.modules.storage import MemoryStorage, Storage


def test_report(app: Application) -> None:
    storage = MemoryStorage()
    with app.override(Storage, storage), app.scope():
        app.resolve(Report).salva("gennaio", ["nome;totale", "Ada;3"])
    assert storage.get_text("report/gennaio.csv") == "nome;totale\nAda;3"
```

## Un altro storage

Per S3, Google Cloud Storage o un altro servizio implementa `Storage` (`put`, `get`, `exists`,
`delete`, `files`) e registralo al posto di quello incluso, come in
[Moduli inclusi](modules.md#aggiungere-unimplementazione). `ZipArchiver` funziona con qualsiasi
storage.
