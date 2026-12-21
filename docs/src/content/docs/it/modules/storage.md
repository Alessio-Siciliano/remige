---
title: "Storage"
---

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

```python title="app/services/report.py"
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
| `read_csv(path, delimiter=",", encoding="utf-8-sig")` | legge un file CSV: una lista di righe, ognuna un dizionario con i nomi dell'intestazione come chiavi |
| `write_csv(path, rows, fieldnames=None, delimiter=",", encoding="utf-8", escape_formulas=False)` | scrive le righe (dizionari) in un file CSV, prima l'intestazione, creando le cartelle; `escape_formulas=True` per un file che le persone aprono in Excel ([dettagli](#formule-in-un-csv-escape_formulas)) |
| `path(path)` | il percorso vero sul disco, un `pathlib.Path`, dopo aver controllato che non esca dalla cartella: per tutto il resto |

<!-- test: run and compare -->
```python title="script.py"
from remige.modules.storage import Storage

storage = Storage("storage")   # in un'applicazione: chiedi Storage nel costruttore
storage.put("reports/january.csv", "name;total\nAda;3")   # scrive il file
print(storage.files("reports"))                           # i file della cartella
print(storage.path("reports/january.csv"))                # il percorso vero, un pathlib.Path
```

```text
['reports/january.csv']
/srv/shop/storage/reports/january.csv
```

`put` scrive il file; `files` e `path` **restituiscono** un valore da usare nel codice (per
esempio `for name in storage.files("reports"):`, oppure
`storage.path("reports/january.csv").read_text()`).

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
file = storage.path("imports/old.txt")

if file.is_file():
    text = file.read_text()
    file.replace(storage.path("imports/done.txt"))   # fatto: lo rinomina
```

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">Solo `put` e `write_csv` creano le cartelle</span>


Scrivere, spostare o copiare con `pathlib` e `shutil` in una cartella che non esiste
solleva `FileNotFoundError`. Usa `put`, oppure crea prima la cartella:
`target.parent.mkdir(parents=True, exist_ok=True)`.

</div>
</div>

### CSV

`write_csv` scrive una lista di dizionari, `read_csv` la restituisce:

<!-- test: run and compare -->
```python
from remige.modules.storage import Storage

storage = Storage("storage")   # in un'applicazione: chiedi Storage nel costruttore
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

- **L'intestazione** sono le chiavi della prima riga. Passa `fieldnames=["email", "name"]` per
  un altro ordine, o per scrivere l'intestazione senza righe.
- **I valori sono testo** quando li leggi, come in ogni CSV: `int(row["total"])` se ti serve
  un numero. Quando scrivi, ogni valore diventa testo, e `None` una cella vuota.
- **Il separatore** è `,`. I file salvati da Excel in italiano spesso usano `;`:
  `read_csv(path, delimiter=";")`.
- **I file di Excel.** `read_csv` legge l'UTF-8 con o senza il BOM, il carattere invisibile che
  Excel a volte mette all'inizio. I file più vecchi sono spesso `cp1252`: passa
  `encoding="cp1252"`. Perché Excel mostri gli accenti di un file che scrivi, usa
  `write_csv(..., encoding="utf-8-sig")`.
- **Righe che non tornano con l'intestazione.** In lettura, una riga con meno valori riceve `""`
  per quelli mancanti, e una con più valori è un errore. In scrittura, una colonna che non è
  nell'intestazione è un errore, e non viene scritto niente. Gli errori sono `ValueError`, con
  il file e la riga:

```text
'imports/old.csv' is not utf-8 text. If it comes from Excel, try encoding="cp1252".
'imports/old.csv', line 7: more values than the columns of the header.
'export/users.csv': row 2 has columns that aren't in the header: age.
```

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">File molto grossi</span>


`read_csv` carica tutto il file in memoria: va bene fino a qualche decina di MB. Per uno più
grosso, leggilo una riga alla volta con il modulo `csv`, sul percorso:

```python
import csv

with storage.path("imports/huge.csv").open(newline="", encoding="utf-8-sig") as f:
    for row in csv.DictReader(f):
        ...
```

</div>
</div>

### Formule in un CSV: `escape_formulas`

Excel, LibreOffice e Google Sheets eseguono come **formula** una cella che inizia con `=`, `+`,
`-` o `@`. Quando i valori arrivano dagli utenti è un attacco ("CSV injection"): Bob scrive una
formula come nota del suo profilo, tu esporti i clienti, un collega apre il file e la formula
gira sul suo computer. Con `escape_formulas=True` quei testi prendono un `'` davanti:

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

Cosa vede il collega in Excel:

| | senza `escape_formulas` | con `escape_formulas=True` |
|---|---|---|
| la nota di Bob | <u>Click here</u>: un **link funzionante** al sito di Bob | `=HYPERLINK("http://evil.example","Click here")`: solo testo |
| il telefono di Ada | `+39 333 1234567` | `+39 333 1234567` |

Per Excel un `'` all'inizio vuol dire "questa cella è testo, non calcolarla", e non lo mostra.
La nota di Ada non cambia: non inizia con uno di quei caratteri.

- Cambiano solo i **testi** che iniziano con `=`, `+`, `-`, `@`, una tabulazione o un ritorno a
  capo, intestazione compresa; i numeri (`-5`) e gli altri valori restano come sono.
- È **spenta di default**, perché il `'` nel file c'è davvero: Excel lo nasconde, un programma
  no. Un programma che legge il file (un import, `read_csv`) riceve `'+39 333 1234567`, un
  telefono sbagliato. Quindi: `escape_formulas=True` per i file che le persone aprono in un
  foglio di calcolo, spenta per i file che leggono i programmi.

### JSON

Non ci sono funzioni per il JSON: con `put` e `path` è già una riga, con il modulo `json` di
Python.

<!-- test: run and compare -->
```python
import json

from remige.modules.storage import Storage

storage = Storage("storage")   # in un'applicazione: chiedi Storage nel costruttore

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

- **`indent=2`** scrive una chiave per riga: un file che si legge e si confronta in git.
- **`ensure_ascii=False`** scrive `"café"` così com'è, invece di `"caf\u00e9"`. `put` salva
  il testo in UTF-8.
- **Date e decimali** non sono JSON: `json.dumps` solleva `TypeError`. Trasformali prima in
  testo (`when.isoformat()`, `str(price)`), oppure passa `default=str`.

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
storage.path("../../etc/passwd")
```

```text
UnsafePathError: Path not allowed: '../../etc/passwd' is outside the storage folder.
```

### Più file in un archivio

Per mettere file dello storage in un unico `.zip` o `.tar.gz` (un export da mandare, un
backup), o per estrarre in sicurezza quello caricato da un utente, usa `storage.path(...)` con
le funzioni degli [Archivi](archives.md#con-lo-storage-e-la-mail).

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

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">Il log non va nella cartella condivisa</span>

`LOG_FILE` non dipende da `STORAGE_ROOT`: `LOG_FILE=storage/logs/app.log` parte dalla
cartella in cui gira l'applicazione, quindi resta sul disco locale anche quando lo storage è
su una cartella condivisa. Lascialo lì. Se `LOG_FILE` punta alla cartella
condivisa, ogni istanza scrive nello stesso file. Su una cartella di rete le righe scritte da
macchine diverse possono mescolarsi, e non si capisce quale istanza ha scritto quale riga.

Nei container usa il canale `console`: la piattaforma raccoglie da sola il log di ogni istanza.
Con i file, dai a ogni istanza il suo file, su un disco che non è condiviso
([i canali](logging.md#dove-va-il-log-i-canali)).

=== "Container"

    ```ini title=".env.production"
    STORAGE_ROOT=/mnt/shared/storage
    LOG_CHANNELS=console
    ```

=== "Server, con i file"

    ```ini title=".env.production"
    STORAGE_ROOT=/mnt/shared/storage
    LOG_CHANNELS=console,daily
    LOG_FILE=/var/log/shop/app.log
    ```

    `/var/log/shop` è sul disco locale di ogni server: ogni macchina tiene i suoi file.

</div>
</div>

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
