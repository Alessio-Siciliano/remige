# Seeder

I **seeder** riempiono il database di dati: quelli iniziali che servono sempre (ruoli,
categorie, un utente amministratore) o quelli di prova per lo sviluppo. Sono classi Python in
`database/seeders/`, eseguite con `remige db:seed`.

Le [migrazioni](migrazioni.md) creano le tabelle; i seeder le riempiono.

## In breve

```text
$ remige make:seeder DatabaseSeeder        # il seeder principale
$ remige make:seeder UtentiSeeder          # un seeder per area
$ remige db:seed                           # esegue DatabaseSeeder
$ remige db:seed --class UtentiSeeder      # esegue un seeder solo
$ remige migrate:fresh --seed              # ricrea il database e lo riempie
$ remige make:seeder StatiSeeder --from-table stati   # un seeder con le righe di una tabella
$ remige make:seeder DemoSeeder --path tests/seeders   # in un'altra cartella (anche db:seed --path)
```

Ogni opzione, con tutte le combinazioni ammesse e quelle rifiutate: [cli.md](cli.md#comandi-inclusi).

I dati che l'applicazione deve avere **sempre**, caricati una volta sola (configurazione, ruoli,
stati), stanno meglio in una [migrazione di dati](migrazioni.md#3-dati-nelle-migrazioni-la-configurazione-al-primo-avvio):
la differenza è spiegata [sotto](#9-seeder-o-migrazione-di-dati).

## 1. Dove stanno

```text
mio_progetto/
└── database/
    ├── migrations/
    └── seeders/
        ├── __init__.py              # creato da make:seeder
        ├── database_seeder.py       # DatabaseSeeder: quello che esegue `remige db:seed`
        ├── utenti_seeder.py         # UtentiSeeder
        └── prodotti_seeder.py       # ProdottiSeeder
```

Ogni file contiene una (o più) sottoclassi di `Seeder`. La cartella si cambia con
l'impostazione `SEEDERS_PATH` o, per un solo comando, con `--path`. I file che iniziano con `_`
sono ignorati: vanno bene per funzioni di aiuto condivise.

Un esempio pronto è in [`examples/database/seeders/`](../examples/database/seeders/):

```text
$ cd examples
$ remige migrate --seed
```

## 2. Scrivere un seeder

```text
$ remige make:seeder UtentiSeeder
Creato: database/seeders/utenti_seeder.py
```

```python
from remige.modules.database import Connection, Seeder


class UtentiSeeder(Seeder):
    def __init__(self, db: Connection) -> None:
        self.db = db

    def run(self) -> None:
        for nome, email in [("Ada", "ada@example.com"), ("Alan", "alan@example.com")]:
            self.db.execute("INSERT INTO users (name, email) VALUES (?, ?)", (nome, email))
```

Per inserire righe senza scrivere l'SQL ci sono `insert`, `update` e `delete` della connessione:
scrivono i segnaposto giusti per il database (`?` su SQLite, `%s` su PostgreSQL), quindi il
seeder funziona ovunque.

```python
class UtentiSeeder(Seeder):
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
        self.db.update("users", {"verificato": True}, {"email": ["ada@example.com"]})
```

Un seeder è un servizio come gli altri: **le dipendenze si chiedono nel costruttore**, e Remige
le costruisce. Puoi quindi usare i tuoi repository e servizi invece dell'SQL, con le stesse
regole (es. le password cifrate dal servizio di registrazione):

```python
class AdminSeeder(Seeder):
    def __init__(self, registrazione: Registrazione) -> None:
        self.registrazione = registrazione

    def run(self) -> None:
        self.registrazione.registra("admin@example.com", password="cambiami")
```

## 3. Il seeder principale

`remige db:seed` esegue `DatabaseSeeder`, che chiama gli altri **nell'ordine giusto** (prima gli
utenti, poi gli ordini che li usano) con `call()`:

```python
# database/seeders/database_seeder.py
from remige.modules.database import Seeder

from .ordini_seeder import OrdiniSeeder
from .utenti_seeder import UtentiSeeder


class DatabaseSeeder(Seeder):
    def run(self) -> None:
        self.call(UtentiSeeder, OrdiniSeeder)
```

I seeder si importano tra loro con `from .nome_file import Classe`: Remige carica la cartella
come un pacchetto. Il file `__init__.py` creato da `make:seeder` serve a mypy e agli editor per
seguire questi import.

```text
$ remige db:seed
Seeder eseguito: DatabaseSeeder
Seeder eseguito: UtentiSeeder
Seeder eseguito: OrdiniSeeder
```

## 4. Una transazione per tutto

Tutti i seeder di un `db:seed` girano in **un'unica transazione**: alla fine c'è un solo commit,
e se un seeder fallisce non resta nulla, nemmeno quello che hanno scritto i seeder prima.

```text
$ remige db:seed
Errore: Il seeder 'OrdiniSeeder' è fallito: UNIQUE constraint failed: orders.id
```

Quindi non serve `commit()` nei seeder, e un errore non lascia il database a metà.

### Lo schema builder nei seeder

Di solito le tabelle le crea una migrazione. Quando un seeder ne ha bisogno (una tabella di
appoggio, dati di prova con una struttura propria), può chiedere `Schema` nel costruttore: è lo
stesso [schema builder](schema.md) delle migrazioni, sulla connessione del seeder, e le sue
modifiche stanno nella stessa transazione.

```python
from remige.modules.database import Connection, Schema, Seeder


class DemoSeeder(Seeder):
    def __init__(self, db: Connection, schema: Schema) -> None:
        self.db = db
        self.schema = schema

    def run(self) -> None:
        with self.schema.create("demo") as table:
            table.if_not_exists()
            table.id()
            table.string("nome")
        self.db.execute("INSERT INTO demo (nome) VALUES ('Ada')")
```

## 5. Esempi

**Dati di prova generati**, tanti e diversi, con `random` e un seme fisso (ogni esecuzione dà gli
stessi dati, utile per riprodurre un bug):

```python
import random
from datetime import datetime, timedelta

from remige.modules.database import Connection, Seeder

NOMI = ["Ada", "Alan", "Grace", "Linus", "Margaret", "Dennis", "Barbara", "Ken"]


class UtentiDiProvaSeeder(Seeder):
    def __init__(self, db: Connection) -> None:
        self.db = db

    def run(self) -> None:
        caso = random.Random(42)
        adesso = datetime(2026, 1, 1)
        self.db.insert(
            "users",
            [
                {
                    "name": f"{caso.choice(NOMI)} {n}",
                    "email": f"utente{n}@example.com",
                    "created_at": adesso - timedelta(days=caso.randint(0, 365)),
                }
                for n in range(1, 201)
            ],
        )
```

**Righe collegate** (ordini di utenti esistenti): si leggono gli id appena inseriti.

```python
class OrdiniSeeder(Seeder):
    def __init__(self, db: Connection) -> None:
        self.db = db

    def run(self) -> None:
        utenti = [riga["id"] for riga in self.db.fetch_all("SELECT id FROM users ORDER BY id")]
        for numero, utente in enumerate(utenti[:50], start=1):
            self.db.insert(
                "orders",
                [
                    {"user_id": utente, "codice": f"ORD-{numero:05d}-{riga}", "totale": 10 * riga}
                    for riga in range(1, 4)
                ],
            )
```

**Dati presi da un file** (CSV, JSON) accanto ai seeder:

```python
import csv
from pathlib import Path


class ProdottiSeeder(Seeder):
    def __init__(self, db: Connection) -> None:
        self.db = db

    def run(self) -> None:
        with open(Path(__file__).parent / "dati" / "prodotti.csv", encoding="utf-8") as file:
            self.db.insert("prodotti", [dict(riga) for riga in csv.DictReader(file)])
```

**Un file SQL, o una cartella di file**, per tanti dati che hai già in SQL: `run_sql_file` li
esegue nella transazione dei seeder. Un percorso relativo si cerca nella cartella dei seeder e
poi in quella degli import, `database/imports`. Con una cartella esegue tutti i suoi `.sql` in
ordine di nome: cinque file, una riga.

```python
class ComuniSeeder(Seeder):
    def run(self) -> None:
        self.run_sql_file("comuni.sql")                             # database/imports/comuni.sql
        self.run_sql_file("sql/province.sql")                       # database/seeders/sql/province.sql
        self.run_sql_file("cap.sql", dialect="postgresql")          # un file senza intestazione
        self.run_sql_file("catalogo")                               # database/imports/catalogo/*.sql
```

Se il file è scritto per un altro database (l'intestazione `-- remige: dialect=...` che
mettono `db:export` e `migrate --pretend --output`), il seeder si ferma prima di eseguirlo.

**Le righe di una tabella che hai già**: `make:seeder --from-table` scrive il seeder per te.

```text
$ remige make:seeder CategorieSeeder --from-table categorie
$ remige make:seeder CatalogoSeeder --from-table categorie --from-table prodotti
```

```python
class CategorieSeeder(Seeder):
    def __init__(self, db: Connection, schema: Schema) -> None:
        self.db = db
        self.schema = schema

    def run(self) -> None:
        self.db.insert(
            "categorie",
            [
                {"id": 1, "nome": "Libri", "padre_id": None},
                {"id": 2, "nome": "Romanzi", "padre_id": 1},
            ],
        )
        self.schema.sync_auto_increment("categorie")
```

Gli id sono scritti a mano: `sync_auto_increment` fa ripartire il contatore dopo il più alto (su
PostgreSQL serve, su SQLite non fa nulla). Altri dettagli in [Import ed export in SQL](dati.md#6-seeder-e-sql).

**Un seeder diverso per ambiente**: il `DatabaseSeeder` chiede la configurazione e sceglie.

```python
from remige import Config


class DatabaseSeeder(Seeder):
    def __init__(self, config: Config) -> None:
        self.config = config

    def run(self) -> None:
        self.call(RuoliSeeder)
        if self.config.get_str("APP_ENV", "local") != "production":
            self.call(UtentiDiProvaSeeder, OrdiniSeeder)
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

def test_report_utenti(app: Application) -> None:
    with app.scope():
        app.resolve(SeederRunner).seed("UtentiSeeder")
        assert app.resolve(ReportUtenti).totale() == 2
```

## 8. In produzione

Con `APP_ENV=production`, `db:seed` chiede conferma; senza un terminale (un deploy automatico)
serve `--force`. Attenzione: i seeder di prova **non vanno eseguiti in produzione**. Se servono
dati iniziali anche lì (ruoli, categorie), mettili in un seeder a parte, scritto in modo da
poter essere rieseguito senza duplicare nulla:

```python
class RuoliSeeder(Seeder):
    def __init__(self, db: Connection) -> None:
        self.db = db

    def run(self) -> None:
        for ruolo in ("admin", "editor", "lettore"):
            if not self.db.fetch_value("SELECT count(*) FROM roles WHERE name = ?", (ruolo,)):
                self.db.execute("INSERT INTO roles (name) VALUES (?)", (ruolo,))
```

```text
$ remige db:seed --class RuoliSeeder --force
```

## 9. Seeder o migrazione di dati?

| | Seeder | [Migrazione di dati](migrazioni.md#3-dati-nelle-migrazioni-la-configurazione-al-primo-avvio) |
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
| `STUBS_PATH` | `stubs` | i modelli propri per `make:migration`/`make:seeder` ([dettagli](database.md#9-gli-stub-i-modelli-dei-file-generati)) |
| `APP_ENV` | `local` | con `production`, `db:seed` chiede conferma |
