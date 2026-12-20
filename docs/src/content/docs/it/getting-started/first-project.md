---
title: "Il primo progetto"
---

Questa pagina costruisce due volte la stessa piccola applicazione, che registra utenti in un
database:

1. **tutta in un file**, per vedere i pezzi di Remige in azione;
2. **come un progetto vero**, con le cartelle, il file `.env`, una migrazione e un comando
   `remige` tuo.

## Tutto in un file

Copia questo codice in `app.py` ed eseguilo con `python app.py`.

<!-- test: run and compare -->
```python title="app.py"
import sqlite3

from remige import Application, ServiceProvider, transactional


class Settings:
    """The configuration: no dependencies, the container creates it with Settings()."""

    def __init__(self) -> None:
        self.app_name = "Remige Example"


class UserRepository:
    """Talks to the database: just SQL, no logic."""

    def __init__(self, db: sqlite3.Connection) -> None:  # (1)
        self.db = db

    def create_table(self) -> None:
        self.db.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT)")

    def insert(self, name: str) -> None:
        self.db.execute("INSERT INTO users (name) VALUES (?)", (name,))

    def count(self) -> int:
        return int(self.db.execute("SELECT count(*) FROM users").fetchone()[0])


class UserService:
    """The logic: uses the repository and the configuration."""

    def __init__(self, users: UserRepository, settings: Settings) -> None:
        self.users = users
        self.settings = settings

    @transactional(sqlite3.Connection)  # (2)
    def register(self, name: str) -> None:
        self.users.create_table()
        self.users.insert(name)
        total = self.users.count()
        print(f"[{self.settings.app_name}] '{name}' registered (users: {total})")


class AppProvider(ServiceProvider):
    def register(self) -> None:
        self.app.scoped(sqlite3.Connection, lambda: sqlite3.connect(":memory:"))  # (3)
        self.app.singleton(Settings)  # (4)


app = Application(providers=[AppProvider])

for name in ("Alice", "Bob"):
    with app.scope():  # (5)
        app.resolve(UserService).register(name)  # (6)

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
6.  `UserService` e `UserRepository` **non sono registrati**: sono classi concrete, e il
    container le costruisce da solo.

```text
[Remige Example] 'Alice' registered (users: 1)
[Remige Example] 'Bob' registered (users: 1)
```

Il conteggio è `1` entrambe le volte: ogni scope ha la **sua** connessione, a un database in
memoria nuovo e vuoto. È l'isolamento tra richieste, il cuore di Remige
([Scope e isolamento](../under-the-hood/scopes.md)).

## Un progetto vero

In un'applicazione vera i pezzi stanno in cartelle diverse, il database è un file (o
PostgreSQL), le tabelle nascono dalle migrazioni e il modulo database di Remige dà già la
connessione. In Remige **nessun modulo è acceso da solo**: il database lo attivi tu, al passo 2.

### 1. Il progetto, con `remige new`

```text
$ remige new shop
Created the project in shop/: 13 files.

Next:
  cd shop
  python -m venv .venv
  source .venv/bin/activate        # on Windows: .venv\Scripts\activate
  pip install -e ".[dev]"
  pytest
```

Esegui i passi che stampa: alla fine `pytest` passa già, con un primo test. Questa è la
cartella, con i due file che aggiungi in questa pagina:

```text
shop/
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
"""The application is created here: the remige command, the web server and the workers use this `app`."""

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
APP_NAME=Shop
APP_ENV=local
APP_KEY=...
DATABASE_URL=sqlite:///database.sqlite3
```

Da adesso `remige --help` mostra anche i comandi del database (`make:migration`, `migrate`...)
e i servizi possono chiedere `Connection`. Se avessi dimenticato `DatabaseProvider`, il primo
servizio che chiede la connessione si fermerebbe con un messaggio che dice cosa fare:

```text
'Connection' is required by 'Catalog', but the database module is not active.
To turn it on, add DatabaseProvider to the application's providers, in bootstrap/app.py:

    from remige import DatabaseProvider

    ENABLED_PROVIDERS = [
        ...,
        DatabaseProvider,
    ]

Guide: https://alessio-siciliano.github.io/remige/database/getting-started/
```

Con `remige new shop --sqlite` (o `--postgres`) il database è già attivo, con SQLite (o
PostgreSQL). Come si attivano
gli altri moduli (mail, cache, coda...) è in [Moduli inclusi](../modules/index.md#attivare-i-moduli);
tutte le impostazioni sono in [Configurazione](configuration.md).

### 3. La tabella, con una migrazione

```text
$ remige make:migration create_products_table
Created: database/migrations/2026_12_11_090000_create_products_table.py
```

Il file è già pronto per creare la tabella: aggiungi le colonne.

```python title="database/migrations/2026_12_11_090000_create_products_table.py"
from remige.modules.database import Connection, Migration


class CreateProductsTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("products") as table:
            table.id()
            table.string("name")
            table.integer("price")  # in centesimi
            table.timestamps()

    def down(self, db: Connection) -> None:
        with self.schema.table("products") as table:
            table.drop_if_exists()
```

```text
$ remige migrate
Migrated: 2026_12_11_090000_create_products_table
```

Le migrazioni sono spiegate in [Migrazioni](../database/migrations.md), le colonne in
[Schema builder](../database/schema.md).

### 4. Il servizio

```python title="app/services.py"
from typing import Any

from remige import transactional
from remige.modules.database import Connection


class Catalog:
    def __init__(self, db: Connection) -> None:
        self.db = db

    @transactional(Connection)
    def add(self, name: str, price: int) -> None:
        self.db.insert("products", {"name": name, "price": price})

    def all(self) -> list[dict[str, Any]]:
        return self.db.fetch_all("SELECT name, price FROM products ORDER BY name")
```

`Connection` viene dal modulo database incluso: è la connessione della richiesta, aperta da
`DATABASE_URL` e chiusa alla fine. `insert` scrive la riga senza SQL
([Connessioni e query](../database/getting-started.md)).

### 5. Un comando

```python title="app/commands.py"
import argparse

from app.services import Catalog
from remige import Command


class AddProductCommand(Command):
    name = "catalog:add"
    help = "Adds a product to the catalog"

    def __init__(self, catalog: Catalog) -> None:
        self.catalog = catalog

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("name")
        parser.add_argument("--price", type=int, required=True, help="in cents")

    def handle(self, args: argparse.Namespace) -> int:
        self.catalog.add(args.name, args.price)
        for product in self.catalog.all():
            print(f"{product['name']}: {product['price'] / 100:.2f} €")
        return 0
```

### 6. Il provider e l'applicazione

Un **provider** (`ServiceProvider`) è la classe in cui dici a Remige cosa c'è nella tua
applicazione: quali servizi registrare e quali comandi aggiungere alla CLI. Ogni modulo di
Remige ha il suo provider (`DatabaseProvider`, `CacheProvider`...); `AppProvider`, creato da
`remige new` in `providers/app_provider.py`, è il tuo.

Quando l'applicazione parte, chiama due metodi su ogni provider, in ordine:

1. **`register()`** su tutti i provider — dove si registrano i servizi nel container;
2. **`boot()`** su tutti i provider — quando tutti i servizi sono già registrati e pronti da
   usare.

I comandi vanno in `boot()` (`register()` resta com'è). Tutto sui provider e sulle loro due
fasi è in [Service provider](../under-the-hood/providers.md).

```python title="providers/app_provider.py"
from app.commands import AddProductCommand
from remige import ServiceProvider


class AppProvider(ServiceProvider):
    def boot(self) -> None:
        self.app.console.add(AddProductCommand)
```

`bootstrap/app.py` non va toccato di nuovo: `AppProvider` è già in `ENABLED_PROVIDERS`, dopo
`DatabaseProvider` (passo 2). E nemmeno `Catalog` va registrato in `AppProvider`: quando una
classe è una normale classe Python con i tipi annotati nel costruttore, il container legge quei
tipi e costruisce la catena da solo (**autowiring** — vedi
[Service container](../under-the-hood/container.md)):

<!-- test: translated -->
```text
remige catalog:add
 └─ carica bootstrap/app.py → app
     └─ costruisce AddProductCommand → il costruttore chiede catalog: Catalog
         └─ Catalog è una normale classe → il container la costruisce
             └─ il costruttore chiede db: Connection → registrata da DatabaseProvider
```

### 7. Provalo

```text
$ remige catalog:add Pencil --price 120
Pencil: 1.20 €
$ remige catalog:add Eraser --price 80
Eraser: 0.80 €
Pencil: 1.20 €
$ remige --help
...
 catalog
  catalog:add          Adds a product to the catalog
...
```

`remige` trova da solo `bootstrap/app.py`, apre uno scope per il comando (quindi una
connessione — vedi [Scope e isolamento](../under-the-hood/scopes.md)) e lo chiude alla fine.
Tutto sulla console in [Comandi](../modules/console.md).

## E adesso?

- Un'API web con lo stesso `Catalog`: [Integrazione web](../modules/web.md).
- Dati di prova con un seeder: [Seeder](../database/seeding.md).
- I test del `Catalog` senza database vero: [Testare un'applicazione](testing.md).
