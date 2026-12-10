# Migrazioni

Le migrazioni sono le modifiche allo schema del database (nuove tabelle, colonne, indici)
scritte in file **versionati insieme al codice**. Ogni ambiente (il tuo computer, quello di un
collega, la produzione) arriva allo stesso schema con un solo comando: `remige migrate`.

Per riempire il database di dati iniziali o di prova ci sono i [seeder](seeder.md).

## In breve

```text
$ remige make:migration create_users_table     # crea il file
$ remige migrate                               # esegue le migrazioni nuove
$ remige migrate:status                        # cosa è stato eseguito
$ remige migrate:rollback                      # annulla l'ultimo gruppo
$ remige migrate --pretend                     # mostra l'SQL senza eseguirlo
```

## 1. Dove stanno

Nella cartella `database/migrations/` del tuo progetto:

```text
mio_progetto/
├── database/
│   ├── migrations/       # le modifiche allo schema
│   │   ├── 2026_12_10_090000_create_users_table.py
│   │   └── 2026_12_11_090000_add_email_to_users_table.py
│   ├── seeders/          # i dati iniziali (vedi seeder.md)
│   └── schema/           # il file di `schema:dump` (facoltativo)
├── .env                  # DATABASE_URL=...
└── bootstrap/app.py      # la tua Application (facoltativa, vedi "Il comando remige")
```

Il nome del file inizia con **data e ora**: l'ordine alfabetico è l'ordine di esecuzione. La
cartella si cambia con l'impostazione `MIGRATIONS_PATH` o, per un solo comando, con `--path`.

Un esempio pronto da provare è in [`examples/database/`](../examples/database/), con migrazioni e
seeder:

```text
$ cd examples
$ remige migrate --seed
```

## 2. Creare una migrazione

```text
$ remige make:migration create_users_table
Creata: database/migrations/2026_12_10_153000_create_users_table.py
```

Dal nome capisce la tabella e precompila il file:

| Nome | Il file contiene |
|---|---|
| `create_users_table` (o `crea_tabella_users`) | `CREATE TABLE users` e `DROP TABLE users` |
| `add_email_to_users_table`, `remove_x_from_users_table` | `ALTER TABLE users ...` |
| qualsiasi altro nome | un modello vuoto |

Il file è una classe con due metodi: `up()` applica la modifica, `down()` la annulla.

```python
from remige.modules.database import Connection, Migration


class CreateUsersTable(Migration):
    def up(self, db: Connection) -> None:
        db.execute("""
            CREATE TABLE users (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL
            )
        """)

    def down(self, db: Connection) -> None:
        db.execute("DROP TABLE users")
```

`db` è la stessa `Connection` dei servizi: `execute`, `fetch_all`, ... Le migrazioni si scrivono
in SQL, quindi con la sintassi del tuo database (ad esempio `SERIAL` in PostgreSQL al posto di
`INTEGER PRIMARY KEY`).

## 3. Eseguirle e annullarle

| Comando | Cosa fa |
|---|---|
| `remige migrate` | esegue le migrazioni in sospeso, tutte in un nuovo **batch** |
| `remige migrate --step` | come sopra, ma ogni migrazione nel suo batch |
| `remige migrate --pretend` | mostra l'SQL che eseguirebbe, senza eseguirlo |
| `remige migrate --seed` | dopo le migrazioni esegue i [seeder](seeder.md) |
| `remige migrate:status` | elenca le migrazioni: eseguite (con il batch) o in sospeso |
| `remige migrate:rollback` | annulla l'ultimo batch, dalla migrazione più recente |
| `remige migrate:rollback --step 3` | annulla le ultime 3 migrazioni, di qualunque batch |
| `remige migrate:rollback --pretend` | mostra l'SQL dei `down()`, senza eseguirlo |
| `remige migrate:reset` | annulla tutte le migrazioni |
| `remige migrate:refresh [--step N] [--seed]` | annulla (tutte o le ultime N) e riesegue |
| `remige migrate:fresh [--seed]` | **elimina tutte le tabelle** e riesegue tutto, senza usare i `down()` |
| `remige schema:dump [--prune]` | salva lo schema in un file SQL (vedi [sotto](#6-lo-schema-in-un-file-schemadump)) |
| `remige make:migration nome` | crea il file di una nuova migrazione |

Opzioni comuni:

- `--path cartella`: usa un'altra cartella al posto di `MIGRATIONS_PATH`;
- `--force`: in produzione non chiede conferma (vedi sotto).

### Cos'è un batch

Tutte le migrazioni eseguite da uno stesso `migrate` formano un **batch**. `migrate:rollback`
annulla l'ultimo batch intero: se l'ultimo deploy ha portato tre migrazioni, un rollback le
annulla tutte e tre. Le migrazioni eseguite sono registrate nella tabella `migrations`
(impostazione `MIGRATIONS_TABLE`), con il nome e il batch.

```text
$ remige migrate:status
batch 1      2026_12_10_090000_create_users_table
batch 2      2026_12_11_090000_add_email_to_users_table
in sospeso   2026_12_12_090000_create_orders_table
```

### Se una migrazione fallisce

Ogni migrazione gira in una **transazione**: se `up()` va in errore, le sue modifiche sono
annullate, la migrazione resta in sospeso e quelle successive non partono. Le migrazioni già
eseguite prima restano. Su SQLite e PostgreSQL vale anche per `CREATE`/`ALTER TABLE`; su MySQL
no, perché lì le modifiche allo schema non sono transazionali.

### Provare prima: `--pretend`

`--pretend` mostra l'SQL che `migrate` (o `migrate:rollback`) eseguirebbe, senza toccare il
database. Utile prima di un deploy, o per far rivedere a un collega le query:

```text
$ remige migrate --pretend
2026_12_11_090000_add_email_to_users_table
  ALTER TABLE users ADD COLUMN email TEXT
```

Le migrazioni ricevono una connessione finta che registra le query: quelle che **leggono**
dati (`fetch_all`, `fetch_one`, ...) ricevono risultati vuoti, quindi una migrazione che decide
cosa fare in base ai dati può mostrare query diverse da quelle reali.

### In produzione

Con `APP_ENV=production`, i comandi che modificano il database (`migrate`, `rollback`, `reset`,
`refresh`, `fresh`, e `db:seed`) chiedono conferma. Senza un terminale (un deploy automatico)
rifiutano: serve `--force`. `--pretend`, `migrate:status` e `schema:dump` non modificano il
database e non chiedono nulla.

```text
$ remige migrate --force
```

## 4. Il comando `remige`

`remige` è il comando da terminale del framework. Si installa con il pacchetto e cerca la tua
applicazione, in ordine:

1. quella indicata con `remige --app modulo:variabile ...`;
2. quella nella variabile d'ambiente `REMIGE_APP` (stesso formato);
3. una variabile `app` in `bootstrap/app.py`, `app.py` o `main.py`, nella cartella corrente;
4. altrimenti un'applicazione con i moduli inclusi e le impostazioni di `.env`.

Il caso 4 basta per le migrazioni: in un progetto con solo `.env` e `database/migrations/`,
`remige migrate` funziona già. Con un'applicazione tua, `remige` mostra anche i tuoi comandi.

```text
$ remige --help
$ remige --app bootstrap.app:app migrate
$ python -m remige migrate          # equivalente, se `remige` non è nel PATH
```

Le stesse cose si fanno dal codice, chiedendo un `Migrator` (utile nei test o in uno script di
deploy):

```python
from remige.modules.database import Migrator

with app.scope():
    migrator = app.resolve(Migrator)
    migrator.migrate()
    migrator.rollback(steps=1)
```

## 5. Scrivere l'SQL

Le migrazioni si scrivono in SQL, nella sintassi del tuo database. È trasparente (vedi
esattamente cosa viene eseguito) ma una migrazione scritta per PostgreSQL può non funzionare
su SQLite, e viceversa: alcune differenze comuni.

| | SQLite | PostgreSQL |
|---|---|---|
| chiave autoincrementale | `id INTEGER PRIMARY KEY` | `id SERIAL PRIMARY KEY` (o `BIGSERIAL`) |
| testo | `TEXT` | `TEXT` o `VARCHAR(n)` |
| booleano | `INTEGER` (0/1) | `BOOLEAN` |
| data e ora | `TEXT` (ISO 8601) | `TIMESTAMP` / `TIMESTAMPTZ` |
| segnaposto dei parametri | `?` | `%s` |

Consiglio: usa in sviluppo e nei test lo stesso database della produzione, così le migrazioni
che provi sono quelle che andranno in produzione.

## 6. Lo schema in un file: `schema:dump`

Dopo mesi di sviluppo le migrazioni possono essere centinaia, e un database nuovo (un collega,
la CI, i test) deve rieseguirle tutte. `schema:dump` salva lo **schema attuale** in un file SQL,
con l'elenco delle migrazioni già eseguite:

```text
$ remige schema:dump
Schema salvato: database/schema/sqlite-schema.sql
$ remige schema:dump --prune          # e cancella le migrazioni ora contenute nel file
```

Su un database **vuoto** (nessuna tabella `migrations`), `remige migrate` carica prima quel file
e poi esegue solo le migrazioni successive. Su un database che ha già le migrazioni, il file
viene ignorato. Committa il file insieme al codice.

- **SQLite**: lo schema si legge dal database stesso, non serve nulla.
- **PostgreSQL**: servono `pg_dump` e `psql`, il client ufficiale (es.
  `apt install postgresql-client`), con una versione **almeno pari a quella del server**. La
  password non compare sulla riga di comando: passa nella variabile `PGPASSWORD`.
- Il file si chiama `<database>-schema.sql` (`sqlite-schema.sql`, `postgresql-schema.sql`)
  nella cartella `SCHEMA_PATH` (default `database/schema`).
- `--prune` cancella solo le migrazioni già eseguite: quelle in sospeso restano.

## 7. Regole d'oro

- **Non modificare una migrazione già eseguita** altrove: scrivine una nuova che corregga.
  `migrate` non la rieseguirebbe, e i database dei colleghi resterebbero diversi dal tuo.
- Scrivi sempre il `down()`: è quello che permette `rollback` e `refresh`.
- Una migrazione, una modifica: è più facile annullarla.
- `migrate:fresh` cancella **tutti i dati**: è pensato per lo sviluppo.

## Impostazioni

| Impostazione | Default | |
|---|---|---|
| `DATABASE_URL` | `sqlite:///database.sqlite3` | il database su cui lavorano |
| `MIGRATIONS_PATH` | `database/migrations` | la cartella dei file |
| `MIGRATIONS_TABLE` | `migrations` | la tabella che registra le migrazioni eseguite |
| `SCHEMA_PATH` | `database/schema` | la cartella del file di `schema:dump` |
| `SEEDERS_PATH` | `database/seeders` | la cartella dei [seeder](seeder.md), per `--seed` |
| `APP_ENV` | `local` | con `production`, i comandi chiedono conferma |
