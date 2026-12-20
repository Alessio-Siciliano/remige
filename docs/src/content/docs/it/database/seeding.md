---
title: "Seeder"
---

I **seeder** riempiono il database di dati: quelli iniziali che servono sempre (ruoli,
categorie, un utente amministratore) o quelli di prova per lo sviluppo. Sono classi Python in
`database/seeders/`, eseguite con `remige db:seed`.

Le [migrazioni](migrations.md) creano le tabelle; i seeder le riempiono.

## In breve

```text
$ remige make:seeder DatabaseSeeder        # il seeder principale
$ remige make:seeder UsersSeeder           # un seeder per area
$ remige db:seed                           # esegue DatabaseSeeder
$ remige db:seed --class UsersSeeder       # esegue un seeder solo
$ remige migrate:fresh --seed              # ricrea il database e lo riempie
$ remige make:seeder StatusesSeeder --from-table statuses   # un seeder con le righe di una tabella
$ remige make:seeder DemoSeeder --path tests/seeders   # in un'altra cartella (anche db:seed --path)
```

Ogni opzione, con tutte le combinazioni ammesse e quelle rifiutate: [Comandi](../modules/console.md#comandi-inclusi).

I dati che l'applicazione deve avere **sempre**, caricati una volta sola (configurazione, ruoli,
stati), stanno meglio in una [migrazione di dati](migrations.md#3-dati-nelle-migrazioni-la-configurazione-al-primo-avvio):
la differenza è spiegata [sotto](#9-seeder-o-migrazione-di-dati).

## 1. Dove stanno

```text
my_project/
└── database/
    ├── migrations/
    └── seeders/
        ├── __init__.py              # creato da make:seeder
        ├── database_seeder.py       # DatabaseSeeder: quello che esegue `remige db:seed`
        ├── users_seeder.py          # UsersSeeder
        └── products_seeder.py       # ProductsSeeder
```

Ogni file contiene una (o più) sottoclassi di `Seeder`. La cartella si cambia con
l'impostazione `SEEDERS_PATH` o, per un solo comando, con `--path`. I file che iniziano con `_`
sono ignorati: vanno bene per funzioni di aiuto condivise.

## 2. Scrivere un seeder

```text
$ remige make:seeder UsersSeeder
Created: database/seeders/users_seeder.py
```

```python title="database/seeders/users_seeder.py"
from remige.modules.database import Connection, Seeder


class UsersSeeder(Seeder):
    def __init__(self, db: Connection) -> None:
        self.db = db

    def run(self) -> None:
        for name, email in [("Ada", "ada@example.com"), ("Alan", "alan@example.com")]:
            self.db.execute("INSERT INTO users (name, email) VALUES (?, ?)", (name, email))
```

Per inserire righe senza scrivere l'SQL ci sono `insert`, `update` e `delete` della connessione:
scrivono i segnaposto giusti per il database (`?` su SQLite, `%s` su PostgreSQL), quindi il
seeder funziona ovunque.

```python title="database/seeders/users_seeder.py"
class UsersSeeder(Seeder):
    def __init__(self, db: Connection) -> None:
        self.db = db

    def run(self) -> None:
        self.db.insert(
            "users",
            [
                {"name": "Ada", "email": "ada@example.com"},
                {"name": "Alan", "email": "alan@example.com", "admin": True},
            ],
        )
        self.db.update("users", {"verified": True}, {"email": ["ada@example.com"]})
```

Un seeder è un servizio come gli altri: **le dipendenze si chiedono nel costruttore**, e Remige
le costruisce. Puoi quindi usare i tuoi repository e servizi invece dell'SQL, con le stesse
regole (es. le password cifrate dal servizio di registrazione):

```python title="database/seeders/admin_seeder.py"
class AdminSeeder(Seeder):
    def __init__(self, registration: Registration) -> None:
        self.registration = registration

    def run(self) -> None:
        self.registration.register("admin@example.com", password="changeme")
```

## 3. Il seeder principale

`remige db:seed` esegue `DatabaseSeeder`, che chiama gli altri **nell'ordine giusto** (prima gli
utenti, poi gli ordini che li usano) con `call()`:

```python title="database/seeders/database_seeder.py"
# database/seeders/database_seeder.py
from remige.modules.database import Seeder

from .orders_seeder import OrdersSeeder
from .users_seeder import UsersSeeder


class DatabaseSeeder(Seeder):
    def run(self) -> None:
        self.call(UsersSeeder, OrdersSeeder)
```

I seeder si importano tra loro con `from .file_name import Class`: Remige carica la cartella
come un pacchetto. Il file `__init__.py` creato da `make:seeder` serve a mypy e agli editor per
seguire questi import.

```text
$ remige db:seed
Seeded: DatabaseSeeder
Seeded: UsersSeeder
Seeded: OrdersSeeder
```

### Cosa scrive e cosa chiama un seeder

| Funzione | Async | Cosa fa |
|---|---|---|
| `Seeder.run()` | — | la scrivi tu: inserisce i dati; Remige la chiama quando il seeder viene eseguito |
| `Seeder.call(*seeders)` | — | esegue altri seeder, in ordine, ognuno costruito con le sue dipendenze; fuori da `db:seed` (es. in un test) li esegue semplicemente uno dopo l'altro |
| `Seeder.run_sql_file(path, dialect=None)` | — | esegue un file SQL, o tutti i file `.sql` di una cartella in ordine di nome, nella transazione dei seeder, e restituisce quante istruzioni ha eseguito; un percorso relativo si cerca in `SEEDERS_PATH`, poi in `IMPORTS_PATH`; si ferma prima di eseguire qualsiasi cosa se un file è per un altro database ([dettagli](#5-esempi)) |
| `SeederRunner.seed(name="DatabaseSeeder")` | — | dal codice (es. nei test): esegue il seeder e quelli che chiama in un'unica transazione e restituisce i loro nomi, in ordine; se il seeder non esiste o fallisce solleva `SeederError` e non resta nulla |

## 4. Una transazione per tutto

Tutti i seeder di un `db:seed` girano in **un'unica transazione**: alla fine c'è un solo commit,
e se un seeder fallisce non resta nulla, nemmeno quello che hanno scritto i seeder prima.

```text
$ remige db:seed
2026-12-15 10:12:40,551 ERROR    remige: Command db:seed failed: The seeder 'OrdersSeeder' failed: UNIQUE constraint failed: orders.id
```

Quindi non serve `commit()` nei seeder, e un errore non lascia il database a metà.

### Lo schema builder nei seeder

Di solito le tabelle le crea una migrazione. Quando un seeder ne ha bisogno (una tabella di
appoggio, dati di prova con una struttura propria), può chiedere `Schema` nel costruttore: è lo
stesso [schema builder](schema.md) delle migrazioni, sulla connessione del seeder, e le sue
modifiche stanno nella stessa transazione.

```python title="database/seeders/demo_seeder.py"
from remige.modules.database import Connection, Schema, Seeder


class DemoSeeder(Seeder):
    def __init__(self, db: Connection, schema: Schema) -> None:
        self.db = db
        self.schema = schema

    def run(self) -> None:
        with self.schema.create("demo") as table:
            table.if_not_exists()
            table.id()
            table.string("name")
        self.db.execute("INSERT INTO demo (name) VALUES ('Ada')")
```

## 5. Esempi

**Dati di prova generati**, tanti e diversi, con `random` e un seme fisso (ogni esecuzione dà gli
stessi dati, utile per riprodurre un bug):

```python title="database/seeders/fake_users_seeder.py"
import random
from datetime import datetime, timedelta

from remige.modules.database import Connection, Seeder

NAMES = ["Ada", "Alan", "Grace", "Linus", "Margaret", "Dennis", "Barbara", "Ken"]


class FakeUsersSeeder(Seeder):
    def __init__(self, db: Connection) -> None:
        self.db = db

    def run(self) -> None:
        rng = random.Random(42)
        now = datetime(2026, 1, 1)
        self.db.insert(
            "users",
            [
                {
                    "name": f"{rng.choice(NAMES)} {n}",
                    "email": f"user{n}@example.com",
                    "created_at": now - timedelta(days=rng.randint(0, 365)),
                }
                for n in range(1, 201)
            ],
        )
```

**Righe collegate** (ordini di utenti esistenti): si leggono gli id appena inseriti.

```python title="database/seeders/orders_seeder.py"
class OrdersSeeder(Seeder):
    def __init__(self, db: Connection) -> None:
        self.db = db

    def run(self) -> None:
        users = [row["id"] for row in self.db.fetch_all("SELECT id FROM users ORDER BY id")]
        for number, user in enumerate(users[:50], start=1):
            self.db.insert(
                "orders",
                [
                    {"user_id": user, "code": f"ORD-{number:05d}-{line}", "total": 10 * line}
                    for line in range(1, 4)
                ],
            )
```

**Dati presi da un file** (CSV, JSON) accanto ai seeder:

```python title="database/seeders/products_seeder.py"
import csv
from pathlib import Path


class ProductsSeeder(Seeder):
    def __init__(self, db: Connection) -> None:
        self.db = db

    def run(self) -> None:
        with open(Path(__file__).parent / "data" / "products.csv", encoding="utf-8") as file:
            self.db.insert("products", [dict(row) for row in csv.DictReader(file)])
```

**Un file SQL, o una cartella di file**, per tanti dati che hai già in SQL: `run_sql_file` li
esegue nella transazione dei seeder. Un percorso relativo si cerca nella cartella dei seeder e
poi in quella degli import, `database/imports`. Con una cartella esegue tutti i suoi `.sql` in
ordine di nome: cinque file, una riga.

```python title="database/seeders/cities_seeder.py"
class CitiesSeeder(Seeder):
    def run(self) -> None:
        self.run_sql_file("cities.sql")                             # database/imports/cities.sql
        self.run_sql_file("sql/regions.sql")                        # database/seeders/sql/regions.sql
        self.run_sql_file("postcodes.sql", dialect="postgresql")    # un file senza intestazione
        self.run_sql_file("catalog")                                # database/imports/catalog/*.sql
```

Se il file è scritto per un altro database (l'intestazione `-- remige: dialect=...` che
mettono `db:export` e `migrate --pretend --output`), il seeder si ferma prima di eseguirlo.

**Le righe di una tabella che hai già**: `make:seeder --from-table` scrive il seeder per te.

```text
$ remige make:seeder CategoriesSeeder --from-table categories
$ remige make:seeder CatalogSeeder --from-table categories --from-table products
```

```python title="database/seeders/categories_seeder.py"
class CategoriesSeeder(Seeder):
    def __init__(self, db: Connection, schema: Schema) -> None:
        self.db = db
        self.schema = schema

    def run(self) -> None:
        self.db.insert(
            "categories",
            [
                {"id": 1, "name": "Books", "parent_id": None},
                {"id": 2, "name": "Novels", "parent_id": 1},
            ],
        )
        self.schema.sync_auto_increment("categories")
```

Gli id sono scritti a mano: `sync_auto_increment` fa ripartire il contatore dopo il più alto (su
PostgreSQL serve, su SQLite non fa nulla). Altri dettagli in [Import ed export in SQL](import-export.md#6-seeder-e-sql).

**Un seeder diverso per ambiente**: il `DatabaseSeeder` chiede la configurazione e sceglie.

```python title="database/seeders/database_seeder.py"
from remige import Config


class DatabaseSeeder(Seeder):
    def __init__(self, config: Config) -> None:
        self.config = config

    def run(self) -> None:
        self.call(RolesSeeder)
        if self.config.get_str("APP_ENV", "local") != "production":
            self.call(FakeUsersSeeder, OrdersSeeder)
```

## 6. Insieme alle migrazioni

| Comando | Cosa fa |
|---|---|
| `remige migrate --seed` | esegue le migrazioni in sospeso, poi `DatabaseSeeder` |
| `remige migrate:fresh --seed` | elimina tutte le tabelle, riesegue le migrazioni e riempie il database |
| `remige migrate:refresh --seed` | annulla e riesegue le migrazioni, poi i seeder |

`migrate:fresh --seed` è il modo più rapido, in sviluppo, per tornare a un database pulito e
pieno di dati di prova.

## 7. Nei test

Un seeder si può eseguire anche dal codice, dentro uno scope:

```python
from remige.modules.database import SeederRunner

def test_users_report(app: Application) -> None:
    with app.scope():
        app.resolve(SeederRunner).seed("UsersSeeder")
        assert app.resolve(UsersReport).total() == 2
```

## 8. In produzione

Con `APP_ENV=production`, `db:seed` chiede conferma; senza un terminale (un deploy automatico)
serve `--force`. Attenzione: i seeder di prova **non vanno eseguiti in produzione**. Se servono
dati iniziali anche lì (ruoli, categorie), mettili in un seeder a parte, scritto in modo da
poter essere rieseguito senza duplicare nulla:

```python title="database/seeders/roles_seeder.py"
class RolesSeeder(Seeder):
    def __init__(self, db: Connection) -> None:
        self.db = db

    def run(self) -> None:
        for role in ("admin", "editor", "reader"):
            if not self.db.fetch_value("SELECT count(*) FROM roles WHERE name = ?", (role,)):
                self.db.execute("INSERT INTO roles (name) VALUES (?)", (role,))
```

```text
$ remige db:seed --class RolesSeeder --force
```

## 9. Seeder o migrazione di dati?

| | Seeder | [Migrazione di dati](migrations.md#3-dati-nelle-migrazioni-la-configurazione-al-primo-avvio) |
|---|---|---|
| Quante volte | ogni volta che lanci `db:seed` | una volta per database, garantito |
| Per | dati di prova, demo, sviluppo | dati che servono all'applicazione |
| In produzione | di solito no | sì, con `remige migrate` |
| Si annulla | no | con `migrate:rollback` |

La regola: se senza quei dati l'applicazione **non funziona** (le impostazioni, i ruoli, gli
stati), vanno in una migrazione; se servono per **provare**, in un seeder.

## Impostazioni

| Impostazione | Default | |
|---|---|---|
| `SEEDERS_PATH` | `database/seeders` | la cartella dei seeder |
| `STUBS_PATH` | `stubs` | i modelli propri per `make:migration`/`make:seeder` ([dettagli](../under-the-hood/database-internals.md#9-gli-stub-i-modelli-dei-file-generati)) |
| `APP_ENV` | `local` | con `production`, `db:seed` chiede conferma |
