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
```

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

## 5. Insieme alle migrazioni

| Comando | Cosa fa |
|---|---|
| `remige migrate --seed` | esegue le migrazioni in sospeso, poi `DatabaseSeeder` |
| `remige migrate:fresh --seed` | elimina tutte le tabelle, riesegue le migrazioni e riempie il database |
| `remige migrate:refresh --seed` | annulla e riesegue le migrazioni, poi i seeder |

`migrate:fresh --seed` è il modo più rapido, in sviluppo, per tornare a un database pulito e
pieno di dati di prova.

## 6. Nei test

Un seeder si può eseguire anche dal codice, dentro uno scope:

```python
from remige.modules.database import SeederRunner

def test_report_utenti(app: Application) -> None:
    with app.scope():
        app.resolve(SeederRunner).seed("UtentiSeeder")
        assert app.resolve(ReportUtenti).totale() == 2
```

## 7. In produzione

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

## Impostazioni

| Impostazione | Default | |
|---|---|---|
| `SEEDERS_PATH` | `database/seeders` | la cartella dei seeder |
| `APP_ENV` | `local` | con `production`, `db:seed` chiede conferma |
