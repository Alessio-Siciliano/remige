---
title: La tabella degli iscritti
---

# La tabella degli iscritti

**Alla fine di questo capitolo** il database ha la tabella degli iscritti, creata da una
migrazione, e un test dimostra che l'applicazione ci scrive e ci legge.

## Cos'è un iscritto

Per la newsletter un iscritto è un indirizzo email, un nome che può anche non lasciare, e il
momento in cui ha confermato. Finché il link di conferma non viene aperto, quel momento è vuoto:
l'iscrizione è in attesa. Basta una colonna per distinguere i due stati, e dice anche *quando*.

## La migrazione

Una migrazione è un file Python che cambia il database un passo alla volta: gli stessi passi
girano sul tuo computer, nei test e in produzione. Si crea con:

```text
$ remige make:migration create_subscribers_table
Creata: database/migrations/2026_12_14_090000_create_subscribers_table.py
```

Il nome del tuo file inizia con la data e l'ora in cui lanci il comando: tiene le migrazioni in
ordine.

Il file è già pronto per creare la tabella `subscribers`. Aggiungi le tre colonne evidenziate:

<!-- test: file database/migrations/2026_12_14_090000_create_subscribers_table.py -->
```python title="database/migrations/2026_12_14_090000_create_subscribers_table.py" hl_lines="10-12"
"""Migrazione: create_subscribers_table."""

from remige.modules.database import Connection, Migration


class CreateSubscribersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("subscribers") as table:
            table.id()
            table.string("email").unique()
            table.string("name").nullable()
            table.datetime("confirmed_at").nullable()  # vuota finché il link non viene aperto
            table.timestamps()

    def down(self, db: Connection) -> None:
        with self.schema.table("subscribers") as table:
            table.drop_if_exists()
```

- `email` è **unica**: è il database stesso a rifiutare un secondo iscritto con lo stesso
  indirizzo, anche quando due richieste arrivano nello stesso momento.
- `name` e `confirmed_at` sono **nullable**: possono restare vuote.
- `id`, `created_at` e `updated_at` c'erano già: `remige make:migration` le aggiunge a ogni
  tabella nuova.

`up` crea la tabella, `down` la toglie: `down` è quello che gira quando una migrazione viene
annullata.

## Eseguirla

```text
$ remige migrate
Eseguita: 2026_12_14_090000_create_subscribers_table
```

La tabella ora è in `database.sqlite3`. Per vederla con i tuoi occhi puoi usare qualsiasi
visualizzatore SQLite, come [DB Browser for SQLite](https://sqlitebrowser.org/), o il comando
`sqlite3` se ce l'hai:

```bash
sqlite3 database.sqlite3 ".schema subscribers"
```

`remige migrate` esegue solo le migrazioni che non hanno ancora girato: puoi rilanciarlo e non
succede niente. `remige migrate:status` le elenca, e `remige migrate:rollback` annulla le
ultime. Tutto sulle migrazioni è in [Migrazioni](../database/migrations.md), ogni tipo di
colonna in [Schema builder](../database/schema.md).

## Un test per la tabella

I test non usano `database.sqlite3`: ogni test ha un database nuovo e vuoto, in una cartella
temporanea (è scritto in `tests/conftest.py`). Il test ci esegue le migrazioni, scrive un
iscritto e lo rilegge:

<!-- test: file tests/test_subscribers_table.py -->
```python title="tests/test_subscribers_table.py"
from remige import Application
from remige.modules.database import Connection, Migrator


def test_a_new_subscriber_is_waiting_for_confirmation(app: Application) -> None:
    with app.scope():
        app.resolve(Migrator).migrate()  # le tabelle del progetto, dalle migrazioni
        db = app.resolve(Connection)

        db.insert("subscribers", {"email": "ada@example.com", "name": "Ada"})

        subscriber = db.table("subscribers").where("email", "ada@example.com").first()
        assert subscriber is not None
        assert subscriber["name"] == "Ada"
        assert subscriber["confirmed_at"] is None  # non ancora confermato
```

- `app.scope()` apre uno scope, come fa una richiesta web o un comando: la `Connection` gli
  appartiene e viene chiusa alla fine.
- `db.table("subscribers").where(...).first()` è il [query builder](../database/query-builder.md):
  la query senza scrivere SQL, con i valori passati al database in modo sicuro.

Le stesse migrazioni valgono per PostgreSQL e SQLite: Remige scrive l'SQL giusto per ognuno.

```bash
pytest
```

## Cosa hai

| File | Cosa fa |
|---|---|
| `database/migrations/..._create_subscribers_table.py` | crea la tabella `subscribers` |
| `tests/test_subscribers_table.py` | dimostra che un iscritto si salva e si rilegge |

Prossimo passo: [iscriversi](subscribe.md), con un servizio e l'API.
