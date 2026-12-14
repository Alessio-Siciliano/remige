# Il primo progetto

Questa pagina costruisce due volte la stessa piccola applicazione, che registra utenti in un
database:

1. **tutta in un file**, per vedere i pezzi di Remige in azione;
2. **come un progetto vero**, con le cartelle, il file `.env`, una migrazione e un comando
   `remige` tuo.

## Tutto in un file

Copia questo codice in `app.py` ed eseguilo con `python app.py`.

<!-- test: esegui e confronta -->
```python title="app.py"
import sqlite3

from remige import Application, ServiceProvider, transactional


class Impostazioni:
    """La configurazione: nessuna dipendenza, il container la crea con Impostazioni()."""

    def __init__(self) -> None:
        self.nome_app = "Esempio Remige"


class UtenteRepository:
    """Parla con il database: solo SQL, nessuna logica."""

    def __init__(self, db: sqlite3.Connection) -> None:  # (1)!
        self.db = db

    def crea_tabella(self) -> None:
        self.db.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT)")

    def inserisci(self, nome: str) -> None:
        self.db.execute("INSERT INTO users (name) VALUES (?)", (nome,))

    def conta(self) -> int:
        return int(self.db.execute("SELECT count(*) FROM users").fetchone()[0])


class UtenteService:
    """La logica: usa il repository e la configurazione."""

    def __init__(self, utenti: UtenteRepository, impostazioni: Impostazioni) -> None:
        self.utenti = utenti
        self.impostazioni = impostazioni

    @transactional(sqlite3.Connection)  # (2)!
    def registra(self, nome: str) -> None:
        self.utenti.crea_tabella()
        self.utenti.inserisci(nome)
        totale = self.utenti.conta()
        print(f"[{self.impostazioni.nome_app}] '{nome}' registrato (utenti: {totale})")


class AppProvider(ServiceProvider):
    def register(self) -> None:
        self.app.scoped(sqlite3.Connection, lambda: sqlite3.connect(":memory:"))  # (3)!
        self.app.singleton(Impostazioni)  # (4)!


app = Application(providers=[AppProvider])

for nome in ("Alice", "Bob"):
    with app.scope():  # (5)!
        app.resolve(UtenteService).registra(nome)  # (6)!

app.shutdown()
```

1.  Le dipendenze si dichiarano **nel costruttore, con i tipi**. Il container legge
    `sqlite3.Connection` e passa la connessione della richiesta corrente.
2.  `@transactional` fa `commit()` alla fine del metodo e `rollback()` se solleva
    un'eccezione. Vedi [Transazioni](../database/transactions.md).
3.  **`scoped`**: una connessione per scope (per "richiesta"), chiusa alla fine. Serve una
    *factory* (la `lambda`) perché una connessione non si crea con `sqlite3.Connection()`.
4.  **`singleton`**: una sola istanza per tutta l'applicazione.
5.  Ogni `with app.scope()` è una "richiesta": dentro, tutti ricevono la stessa connessione.
6.  `UtenteService` e `UtenteRepository` **non sono registrati**: sono classi concrete, e il
    container le costruisce da solo.

```text
[Esempio Remige] 'Alice' registrato (utenti: 1)
[Esempio Remige] 'Bob' registrato (utenti: 1)
```

Il conteggio è `1` entrambe le volte: ogni scope ha la **sua** connessione, a un database in
memoria nuovo e vuoto. È l'isolamento tra richieste, il cuore di Remige
([Scope e isolamento](../architecture/scopes.md)).

## Un progetto vero

In un'applicazione vera i pezzi stanno in cartelle diverse, il database è un file (o
PostgreSQL), le tabelle nascono dalle migrazioni e il modulo database di Remige dà già la
connessione. In Remige **nessun modulo è acceso da solo**: il database lo attivi tu, al passo 2.

### 1. Il progetto, con `remige new`

```text
$ remige new negozio
Creato il progetto in negozio/: 13 file.

Ora:
  cd negozio
  python -m venv .venv
  source .venv/bin/activate        # su Windows: .venv\Scripts\activate
  pip install -e ".[dev]"
  pytest
```

Esegui i passi che stampa: alla fine `pytest` passa già, con un primo test. Questa è la
cartella, con i due file che aggiungi in questa pagina:

```text
negozio/
├── app/
│   ├── __init__.py
│   ├── commands.py          # (lo aggiungi tu) i comandi remige del progetto
│   └── services.py          # (lo aggiungi tu) la logica
├── bootstrap/
│   └── app.py               # crea l'Application e sceglie i moduli: remige la trova da solo
├── database/
│   └── migrations/          # nasce con remige make:migration
├── providers/
│   └── app_provider.py      # registra servizi e comandi
├── tests/
│   ├── conftest.py          # un'applicazione nuova per ogni test
│   └── test_app.py
├── .env                     # le impostazioni (fuori da git)
├── .env.example
└── pyproject.toml           # le dipendenze: remige, e pytest per lo sviluppo
```

Tutto su `remige new`, con le opzioni `--sqlite`, `--postgres` e `--fastapi`, è in
[Installazione](installation.md#creare-un-progetto-remige-new).

### 2. Attivare il database

Il progetto appena creato non ha moduli attivi: la lista `ENABLED_PROVIDERS` in
`bootstrap/app.py` contiene solo il tuo `AppProvider`. Per il catalogo serve il database:
aggiungi `DatabaseProvider` alla lista, **prima** di `AppProvider`:

```python title="bootstrap/app.py"
"""Qui nasce l'applicazione: il comando remige, il server web e i worker usano questa `app`."""

from providers.app_provider import AppProvider
from remige import Application, DatabaseProvider

ENABLED_PROVIDERS = [
    DatabaseProvider,  # il database di DATABASE_URL
    AppProvider,  # il tuo: i servizi e i comandi del progetto
]

app = Application(providers=ENABLED_PROVIDERS)
```

e nel file `.env`, che `remige new` ha già scritto, indica quale database usare: un file
SQLite nella cartella del progetto.

```ini title=".env"
APP_NAME=Negozio
APP_ENV=local
APP_KEY=...
DATABASE_URL=sqlite:///database.sqlite3
```

Da adesso `remige --help` mostra anche i comandi del database (`make:migration`, `migrate`...)
e i servizi possono chiedere `Connection`. Se avessi dimenticato `DatabaseProvider`, il primo
servizio che chiede la connessione si fermerebbe con un messaggio che dice cosa fare:

```text
'Connection' è richiesto da 'Catalogo', ma il modulo database non è attivo.
Per attivarlo aggiungi DatabaseProvider ai provider dell'applicazione, in bootstrap/app.py:

    from remige import DatabaseProvider

    ENABLED_PROVIDERS = [
        ...,
        DatabaseProvider,
    ]

Guida: https://alessio-siciliano.github.io/remige/it/database/getting-started/
```

Con `remige new negozio --sqlite` (o `--postgres`) il database è già attivo, con SQLite (o
PostgreSQL). Come si attivano
gli altri moduli (mail, cache, coda...) è in [Moduli inclusi](../digging-deeper/modules.md#attivare-i-moduli);
tutte le impostazioni sono in [Configurazione](configuration.md).

### 3. La tabella, con una migrazione

```text
$ remige make:migration create_prodotti_table
Creata: database/migrations/2026_12_11_090000_create_prodotti_table.py
```

Il file è già pronto per creare la tabella: aggiungi le colonne.

```python title="database/migrations/2026_12_11_090000_create_prodotti_table.py"
from remige.modules.database import Connection, Migration


class CreateProdottiTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("prodotti") as table:
            table.id()
            table.string("nome")
            table.integer("prezzo")  # in centesimi
            table.timestamps()

    def down(self, db: Connection) -> None:
        with self.schema.table("prodotti") as table:
            table.drop_if_exists()
```

```text
$ remige migrate
Eseguita: 2026_12_11_090000_create_prodotti_table
```

Le migrazioni sono spiegate in [Migrazioni](../database/migrations.md), le colonne in
[Schema builder](../database/schema.md).

### 4. Il servizio

```python title="app/services.py"
from typing import Any

from remige import transactional
from remige.modules.database import Connection


class Catalogo:
    def __init__(self, db: Connection) -> None:
        self.db = db

    @transactional(Connection)
    def aggiungi(self, nome: str, prezzo: int) -> None:
        self.db.insert("prodotti", {"nome": nome, "prezzo": prezzo})

    def tutti(self) -> list[dict[str, Any]]:
        return self.db.fetch_all("SELECT nome, prezzo FROM prodotti ORDER BY nome")
```

`Connection` viene dal modulo database incluso: è la connessione della richiesta, aperta da
`DATABASE_URL` e chiusa alla fine. `insert` scrive la riga senza SQL
([Connessioni e query](../database/getting-started.md)).

### 5. Un comando

```python title="app/commands.py"
import argparse

from app.services import Catalogo
from remige import Command


class AggiungiProdottoCommand(Command):
    name = "catalogo:aggiungi"
    help = "Aggiunge un prodotto al catalogo"

    def __init__(self, catalogo: Catalogo) -> None:
        self.catalogo = catalogo

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("nome")
        parser.add_argument("--prezzo", type=int, required=True, help="in centesimi")

    def handle(self, args: argparse.Namespace) -> int:
        self.catalogo.aggiungi(args.nome, args.prezzo)
        for prodotto in self.catalogo.tutti():
            print(f"{prodotto['nome']}: {prodotto['prezzo'] / 100:.2f} €")
        return 0
```

### 6. Il provider e l'applicazione

Nel provider creato da `remige new` aggiungi il comando, in `boot()` (`register()` resta com'è):

```python title="providers/app_provider.py"
from app.commands import AggiungiProdottoCommand
from remige import ServiceProvider


class AppProvider(ServiceProvider):
    def boot(self) -> None:
        self.app.console.add(AggiungiProdottoCommand)
```

`bootstrap/app.py` non va toccato di nuovo: `AppProvider` è già nella lista, dopo
`DatabaseProvider` (passo 2). `Catalogo` non va registrato: è una classe concreta, e il
container la costruisce da solo passandole la `Connection` del modulo database.

### 7. Provalo

```text
$ remige catalogo:aggiungi Matita --prezzo 120
Matita: 1.20 €
$ remige catalogo:aggiungi Gomma --prezzo 80
Gomma: 0.80 €
Matita: 1.20 €
$ remige --help
...
 catalogo
  catalogo:aggiungi    Aggiunge un prodotto al catalogo
...
```

`remige` trova da solo `bootstrap/app.py`, apre uno scope per il comando (quindi una
connessione) e lo chiude alla fine. Tutto sulla console in [Console](../basics/console.md).

## E adesso?

- Un'API web con lo stesso `Catalogo`: [Integrazione web](../basics/web.md).
- Dati di prova con un seeder: [Seeder](../database/seeding.md).
- I test del `Catalogo` senza database vero: [Testare un'applicazione](../testing/index.md).
