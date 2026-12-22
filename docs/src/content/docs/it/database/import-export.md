---
title: "Import ed export in SQL"
---

Remige sa scrivere in SQL quello che descrivi in Python, e rileggere in Python quello che
esiste già in SQL. Tutto passa per lo [schema builder](schema.md), quindi l'SQL si può scrivere
**per il database che vuoi**: sviluppi su SQLite e prepari i file per PostgreSQL, o viceversa.

| Vuoi... | Comando |
|---|---|
| copiare schema e dati in un file SQL (backup, trasloco) | `remige db:export FILE [--dialect ...]` |
| eseguire un file SQL nel database | `remige db:import FILE [--dialect ...]` |
| l'SQL delle migrazioni, da eseguire altrove | `remige migrate --pretend --output FILE [--dialect ...]` |
| una migrazione dalle tabelle che hai già | `remige schema:import [--table ...] [--file FILE]` |
| un seeder con le righe di una tabella | `remige make:seeder Name --from-table table` |
| caricare un file SQL (o una cartella) da un seeder | `self.run_sql_file("file.sql")`, `self.run_sql_file("folder")` |

`--dialect` dice **per quale database** è l'SQL: `sqlite` o `postgresql` (anche `postgres`), e
ogni database che [aggiungi tu](../under-the-hood/new-database.md). Senza `--dialect` vale il database della
connessione (`DATABASE_URL`).

### Le cartelle: `database/imports` e `storage/exports`

I file SQL hanno due cartelle, così quelli che carichi e quelli che generi non si mischiano.
I file da caricare fanno parte del progetto, accanto a migrazioni e seeder; quelli generati sono
dati, e stanno con gli altri file che scrive l'applicazione, in [`storage`](../modules/storage.md):

<!-- test: translated -->
```
my_project/
├── database/
│   ├── migrations/
│   ├── seeders/
│   └── imports/                       IMPORTS_PATH: i file da caricare
│       ├── 001_roles.sql                  remige db:import          (tutti, in ordine di nome)
│       ├── 002_customers.sql              remige db:import 002_customers.sql
│       └── catalog/                       remige db:import catalog   (solo questa cartella)
│           ├── 001_categories.sql
│           └── 002_products.sql
└── storage/                           STORAGE_ROOT: i file che scrive l'applicazione
    └── exports/                       EXPORTS_PATH: i file generati
        ├── export_2026_12_11_153000.sql   remige db:export
        ├── export_2026_12_11_160000/      remige db:export --per-table
        │   ├── 001_teams.sql
        │   ├── 002_users.sql
        │   └── 003_foreign_keys.sql
        ├── prod.sql                       remige db:export prod.sql --dialect postgresql
        └── deploy.sql                     remige migrate --pretend --output deploy.sql
```

**Dove sono.** Le cartelle stanno nel **tuo progetto**, quello in cui lanci `remige` (la cartella
corrente), non dentro il pacchetto di Remige. All'inizio non ci sono:

- `storage/exports` si crea da sola al primo `db:export` (o `migrate --pretend --output`).
  Segue `STORAGE_ROOT`: con `STORAGE_ROOT=/var/lib/shop`, gli export vanno in
  `/var/lib/shop/exports`;
- `database/imports` la crei tu quando metti il primo file: `mkdir -p database/imports`.
  Finché non c'è, `remige db:import` risponde `Error: The folder 'database/imports' doesn't exist.`

Un file da importare è SQL normale, un'istruzione dopo l'altra:

```sql title="database/imports/001_users.sql"
-- Senza intestazione "-- remige: dialect=...": va bene sia per SQLite sia per PostgreSQL.
INSERT INTO users (name, email) VALUES ('Barbara', 'barbara@example.com');
INSERT INTO users (name, email) VALUES ('Edsger', 'edsger@example.com');
```

```text
$ remige migrate
$ remige db:import
Imported: database/imports (1 file, 2 statements)
```

| Comando | Cartella |
|---|---|
| `db:import`, `schema:import --file`, `run_sql_file()` | **legge** da `database/imports` |
| `db:export`, `migrate --pretend --output` | **scrive** in `storage/exports` |

Un percorso relativo vale dentro la cartella del comando; uno che inizia con `./` o `../`, o
assoluto, vale così com'è.

| Scrivi | File |
|---|---|
| `remige db:import` | tutti i `.sql` di `database/imports`, in ordine di nome (le sottocartelle no) |
| `remige db:import catalog` | tutti i `.sql` di `database/imports/catalog`, in ordine di nome |
| `remige db:import customers.sql` | `database/imports/customers.sql` (solo file `.sql`) |
| `remige db:import catalog/002_products.sql` | un file di una sottocartella |
| `remige db:import ./dump.sql` | `dump.sql` nella cartella corrente |
| `remige db:export` | `storage/exports/export_<date>_<time>.sql` |
| `remige db:export --per-table` | la cartella `storage/exports/export_<date>_<time>/`, un file per tabella |
| `remige db:export backup.sql` | `storage/exports/backup.sql` |
| `remige db:export customers/2026.sql` | `storage/exports/customers/2026.sql` |
| `remige db:export /tmp/backup.sql` | `/tmp/backup.sql` |
| `remige db:export -` | nessun file: sullo schermo (da passare a `less`, `sqlite3`, `psql`) |
| `remige migrate --pretend --output deploy.sql` | `storage/exports/deploy.sql` |
| `remige schema:import --file legacy.sql` | legge `database/imports/legacy.sql` |
| `self.run_sql_file("municipalities.sql")` | `database/seeders/municipalities.sql`, se no `database/imports/municipalities.sql` |
| `self.run_sql_file("catalog")` | tutti i `.sql` di `database/imports/catalog`, in ordine di nome |

Per caricare un file che ti hanno dato, o un export fatto su un altro computer:

```text
$ mkdir -p database/imports
$ cp ~/Downloads/customers.sql database/imports/
$ remige db:import customers.sql                                  # solo questo
$ cp -r storage/exports/export_2026_12_11_160000 database/imports/copy
$ remige db:import copy                                           # tutta la cartella
$ remige db:import                                                # tutti i .sql di imports/
```

Altre cartelle? `IMPORTS_PATH` ed `EXPORTS_PATH` nel `.env`.

**Git.** `storage/exports` contiene file generati, spesso con dati veri: resta fuori da git con
il resto di `storage/` (già nel `.gitignore` di `remige new`). `database/imports` dipende da cosa
ci metti: i dati di configurazione (ruoli, stati, comuni) si versionano come il resto del
codice; una copia dei dati dei clienti no.

Ogni opzione, con tutte le combinazioni ammesse e quelle rifiutate: [Comandi](../modules/console.md#comandi-inclusi).

## 1. L'intestazione dei file

Ogni file SQL scritto da Remige inizia con una riga che dice per quale database è:

```sql
-- remige: dialect=postgresql
```

`db:import` e `run_sql_file` la leggono: se il file è per un altro database si fermano
**prima di eseguire qualcosa**, con un messaggio che dice come rigenerarlo. Un file scritto a
mano (o da `pg_dump`, `sqlite3 .dump`) di solito non ha l'intestazione: si esegue così com'è, o
dichiari tu il database con `--dialect`.

```text
$ DATABASE_URL=sqlite:///app.sqlite3 remige db:import backup-pg.sql
2026-12-15 10:12:40,551 ERROR    remige: Command db:import failed: backup-pg.sql is SQL for postgresql, but the database is sqlite: generate it again with
`remige db:export FILE --dialect sqlite` (or `remige migrate --pretend --output FILE --dialect sqlite`).
```

## 2. `db:export`: schema e dati in un file

```text
$ remige db:export backup.sql                          # tutto, per questo database
$ remige db:export prod.sql --dialect postgresql       # tutto, per PostgreSQL
$ remige db:export schema.sql --schema-only            # solo le tabelle
$ remige db:export data.sql --data-only                # solo le righe
$ remige db:export statuses.sql --table statuses --table roles   # solo alcune tabelle
$ remige db:export                                     # storage/exports/export_<date>_<time>.sql
$ remige db:export --per-table                         # una cartella, un file per tabella
$ remige db:export - | less                            # sullo schermo
```

Come funziona:

1. ogni tabella è **letta dal database** (colonne, tipi, default, chiavi, indici, `CHECK`);
2. diventa la stessa `Table` che scriveresti in una migrazione;
3. il **dialetto di destinazione** ne scrive la `CREATE TABLE`;
4. le righe diventano `INSERT` con i valori scritti come li vuole quel database (booleani,
   binari, date, apici).

Un esempio: questo database SQLite...

```python
with self.schema.create("users") as table:
    table.id()
    table.string("email", 120).unique()
    table.enum("status", ["active", "suspended"]).default("active")
    table.boolean("admin").default(False)
    table.binary("avatar").nullable()

with self.schema.create("posts") as table:
    table.id()
    table.foreign_id("user_id").references("users").cascade_on_delete()
    table.string("title")
    table.integer("votes").default(0)
    table.index("title", "posts_popular", where="votes > 10")
```

...esportato con `remige db:export prod.sql --dialect postgresql` diventa:

```sql
-- remige: dialect=postgresql
-- remige db:export from sqlite: schema and data, 2 tables.

BEGIN;

CREATE TABLE "users" (
    "id" BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    "email" VARCHAR(120) NOT NULL,
    "status" VARCHAR(255) NOT NULL DEFAULT 'active' CONSTRAINT "users_status_check" CHECK ("status" IN ('active', 'suspended')),
    "admin" BOOLEAN NOT NULL DEFAULT FALSE,
    "avatar" BYTEA
);
CREATE UNIQUE INDEX "users_email_unique" ON "users" ("email");

CREATE TABLE "posts" (
    "id" BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    "user_id" BIGINT NOT NULL,
    "title" VARCHAR(255) NOT NULL,
    "votes" INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX "posts_popular" ON "posts" ("title") WHERE votes > 10;

-- users
INSERT INTO "users" ("id", "email", "status", "admin", "avatar") VALUES
    (1, 'ada@example.com', 'active', TRUE, E'\\x00ff'::bytea),
    (2, 'bob@example.com', 'suspended', FALSE, NULL);
SELECT setval(pg_get_serial_sequence('"users"', 'id'), coalesce(max("id"), 0) + 1, false) FROM "users";

-- posts
INSERT INTO "posts" ("id", "user_id", "title", "votes") VALUES
    (1, 1, 'Hello; world', 12);
SELECT setval(pg_get_serial_sequence('"posts"', 'id'), coalesce(max("id"), 0) + 1, false) FROM "posts";

ALTER TABLE "posts" ADD CONSTRAINT "posts_user_id_foreign" FOREIGN KEY ("user_id") REFERENCES "users" ("id") ON DELETE CASCADE;

COMMIT;
```

Da notare:

- i booleani di SQLite (`1`/`0`) diventano `TRUE`/`FALSE`, i `BLOB` diventano `bytea`;
- su PostgreSQL le **chiavi esterne arrivano dopo i dati**: le righe entrano in qualsiasi
  ordine, anche con tabelle che si riferiscono a vicenda;
- dopo le righe di una tabella con `id()` c'è un `setval`: il contatore riparte dall'id più alto,
  così il prossimo `INSERT` senza id non va in conflitto;
- su SQLite il file inizia con `PRAGMA foreign_keys = OFF;` e le chiavi stanno nella
  `CREATE TABLE` (SQLite non sa aggiungerle dopo);
- l'ordine delle tabelle segue le chiavi esterne: prima quelle riferite;
- le colonne calcolate (`stored_as`) non sono negli `INSERT`: il database le ricalcola;
- un testo con una barra rovesciata è scritto `E'a\\b'` su PostgreSQL: si legge uguale
  qualunque sia l'impostazione `standard_conforming_strings` del server;
- un testo con il carattere NUL (`\0`) è scritto `CAST(X'...' AS TEXT)` su SQLite, così torna
  intero. PostgreSQL non può salvare NUL in un testo: l'export si ferma e dice tabella e
  colonna, così puoi ripulire il valore prima.

Il file **non viene mai sostituito**: se `backup.sql` esiste già, `db:export` si ferma
(`'backup.sql' already exists: choose another name, or pass --overwrite.`). Con `--overwrite`
lo sostituisce. In tutti e due i casi il file è scritto in un nuovo file temporaneo accanto e
rinominato solo alla fine: un export fallito non lascia mezzo file, e un file o un link che ha
già il nome temporaneo non viene mai toccato. Il file è **leggibile solo da te** (`0600`):
contiene tutti i dati.

**`--data-only`** salta la `CREATE TABLE` e anche la tabella delle migrazioni: è per riempire
un database già creato con `remige migrate`. **Senza** `--data-only` la tabella delle migrazioni
viene esportata, così il database di destinazione sa già quali migrazioni ha.

Con `--data-only` le chiavi esterne sono già nel database di destinazione, quindi le righe entrano
**nell'ordine delle chiavi**: prima le tabelle riferite. Basta quasi sempre. Non basta solo con
tabelle che si riferiscono **a vicenda** (`users.team_id` → `teams` e `teams.owner_id` → `users`)
e righe che si riferiscono davvero in tutte e due le direzioni:

- su SQLite va bene lo stesso: `db:import` sospende le chiavi e le controlla alla fine;
- su PostgreSQL usa l'export completo (senza `--data-only`) su un database vuoto: lì le chiavi
  arrivano dopo i dati.

Il file si può eseguire con `remige db:import`, ma anche con gli strumenti del database:

```text
$ psql "$DATABASE_URL" -f storage/exports/prod.sql
$ sqlite3 copy.sqlite3 < storage/exports/backup.sql
$ remige db:export - --dialect sqlite | sqlite3 copy.sqlite3
```

### Un file per tabella: `--per-table`

Con `--per-table` l'export è una **cartella** con un file per tabella. Comodo per guardare o
versionare una tabella alla volta, per passare a qualcuno solo i dati che gli servono, o per
ricaricare una tabella sola.

```text
$ remige db:export --per-table
Exported: storage/exports/export_2026_12_11_160000 (4 files)
$ remige db:export catalog --per-table --table categories --table products   # storage/exports/catalog/
$ remige db:export pg --per-table --dialect postgresql                       # per PostgreSQL
$ remige db:export statuses --per-table --data-only                          # solo le righe
```

<!-- test: translated -->
```
storage/exports/export_2026_12_11_160000/
├── 001_migrations.sql
├── 002_teams.sql            CREATE TABLE teams, poi le sue righe
├── 003_users.sql            CREATE TABLE users, poi le sue righe
└── 004_foreign_keys.sql     solo su PostgreSQL: le chiavi esterne, dopo tutti i dati
```

- **Il numero è l'ordine**: prima le tabelle riferite dalle chiavi esterne, poi quelle che le
  riferiscono. Eseguiti in ordine di nome, i file ricreano il database.
- Ogni file è **completo da solo**: intestazione, transazione, `CREATE TABLE`, righe e contatore.
  Si può eseguire anche con `psql -f` o `sqlite3`, uno alla volta e in ordine.
- Su PostgreSQL le chiavi esterne stanno nell'**ultimo file**, così le righe entrano in qualsiasi
  ordine anche con tabelle che si riferiscono a vicenda. Su SQLite stanno nella `CREATE TABLE`
  di ogni file (SQLite non sa aggiungerle dopo).
- Con `--data-only` non c'è il file delle chiavi esterne né la tabella delle migrazioni.
- Una cartella che esiste già non viene mai sostituita, e `--overwrite` qui non vale: scegli
  un altro nome.

Per importarla, copiala tra gli import; poi si carica la cartella intera, in un'unica
transazione, o un file solo:

```text
$ cp -r storage/exports/export_2026_12_11_160000 database/imports/copy
$ remige db:import copy                                         # tutti i file, tutto o niente
Imported: database/imports/copy (4 files, 31 statements)
$ remige db:import copy/003_users.sql                           # solo users
```

## 3. `db:import`: eseguire un file

```text
$ remige db:import                                      # tutti i .sql di database/imports
Imported: database/imports (3 files, 42 statements)
$ remige db:import backup.sql                           # database/imports/backup.sql
Imported: database/imports/backup.sql (14 statements)
$ remige db:import catalog                              # una sottocartella: i suoi .sql in ordine di nome
$ remige db:import legacy.sql --dialect postgresql      # file senza intestazione
$ remige db:import backup.sql --force                   # in produzione, senza conferma
```

- Il file è eseguito **in un'unica transazione**: se un'istruzione fallisce, non resta nulla e
  l'errore dice quale (`statement 7`). Con una cartella la transazione è una per tutti i file, e
  l'errore dice anche il file (`Import of 003_users.sql failed (statement 2)`).
- I `BEGIN`/`COMMIT` e i `PRAGMA foreign_keys` del file sono saltati, e `ROLLBACK` e
  `SAVEPOINT` sono rifiutati: vedi [Una sola transazione per tutto il file](#una-sola-transazione-per-tutto-il-file).
- Su SQLite le chiavi esterne sono sospese durante l'import e **controllate alla fine**: un
  riferimento rotto annulla tutto.
- Il file è diviso in istruzioni senza farsi ingannare dai `;` dentro stringhe, commenti,
  blocchi `$$ ... $$` di PostgreSQL e trigger `BEGIN ... END` di SQLite.
- In produzione (`APP_ENV=production`) chiede conferma, come `migrate`.

Per importare su un database già creato, usa un file con i soli dati (`--data-only`); un file
completo ha le `CREATE TABLE` e va importato in un database **vuoto**.

### Una sola transazione per tutto il file

Una **transazione** è un gruppo di istruzioni che il database salva tutte insieme, o nessuna.
`db:import` ne apre una prima della prima istruzione del file e la chiude dopo l'ultima: se
qualcosa fallisce a metà strada, il database torna com'era prima dell'import. Non ti ritrovi mai
con mezzo file importato.

Per questo il file non può aprire o chiudere transazioni sue. Prendi questo file, scritto a mano
in due pezzi:

```sql
BEGIN;
INSERT INTO cities (name) VALUES ('Rome');
COMMIT;

BEGIN;
INSERT INTO cities (name) VALUES ('Milan');
INSERT INTO towns (name) VALUES ('Como');   -- la tabella si chiama cities: questa fallisce
COMMIT;
```

Eseguito così com'è (con `sqlite3` o `psql`), il primo `COMMIT` salva Rome per sempre, e quando
il secondo pezzo fallisce Rome resta nel database. `db:import` **salta** i `BEGIN` e i `COMMIT`
del file (scritti in qualunque modo: `BEGIN TRANSACTION`, `START TRANSACTION`, `COMMIT WORK`,
`END`...), così i tre `INSERT` girano nella sua unica transazione:

```text
$ remige db:import cities.sql
Error: Import of cities.sql failed (statement 3): no such table: towns
```

Né Rome né Milan sono salvate: correggi il file e lo esegui di nuovo, senza ripulire niente.

`ROLLBACK`, `SAVEPOINT`, `RELEASE` e le altre istruzioni che chiudono o spezzano una transazione
non si possono saltare senza cambiare il senso del file, quindi il file è **rifiutato prima di
eseguire qualunque cosa**:

```text
$ remige db:import cities.sql
Error: cities.sql: 'ROLLBACK' can't be in a file to import: the file runs in a single transaction, which Remige opens and closes. Remove it (BEGIN and COMMIT are skipped).
```

Lo stesso vale per una cartella (una transazione per tutti i suoi file), per
`schema:import --file` e per `run_sql_file` nei seeder, che gira nella transazione dei seeder.

## 4. `migrate --pretend --output`: le migrazioni in SQL

`--pretend` mostra l'SQL delle migrazioni senza eseguirlo; con `--output` lo scrive in un file
**pronto da eseguire**: con i parametri al loro posto, nella transazione, con le righe che
registrano le migrazioni nella tabella `migrations`.

```text
$ remige migrate --pretend --output deploy.sql
SQL written: storage/exports/deploy.sql
```

```sql
-- remige: dialect=postgresql
-- remige migrate --pretend --output: 1 migration.

BEGIN;
CREATE TABLE IF NOT EXISTS migrations (migration VARCHAR(255) PRIMARY KEY, batch INTEGER NOT NULL);

-- 2026_12_12_090000_add_phone_to_users_table
ALTER TABLE "users" ADD COLUMN "phone" VARCHAR(30);
INSERT INTO migrations (migration, batch) VALUES ('2026_12_12_090000_add_phone_to_users_table', 3);

COMMIT;
```

Serve quando le modifiche al database di produzione le esegue un'altra persona (un DBA), o
passano da una revisione: consegni il file, lui lo esegue con `psql`.

### Per un altro database: `--dialect`

Con `--dialect` l'SQL è per un altro database, e contiene **tutte** le migrazioni, come su un
database vuoto: è lo script d'installazione.

```text
$ remige migrate --pretend --output install-postgresql.sql --dialect postgresql   # da SQLite
$ remige migrate --pretend --output install-sqlite.sql --dialect sqlite           # da PostgreSQL
$ remige migrate --pretend --dialect postgresql                                    # solo sullo schermo
```

Dopo averlo eseguito (`remige db:import install-postgresql.sql` o `psql -f`), `migrate:status`
vede tutte le migrazioni come eseguite, e i deploy successivi proseguono con `remige migrate`.

Anche le migrazioni di dati finiscono nel file, con i valori scritti per quel database:

```python
db.insert("statuses", [{"name": "draft"}, {"name": "published", "final": True}])
```

```sql
INSERT INTO "statuses" ("name") VALUES ('draft');
INSERT INTO "statuses" ("name", "final") VALUES ('published', TRUE);
```

### Il rollback in SQL

```text
$ remige migrate:rollback --pretend --output rollback.sql
$ remige migrate:rollback --step 2 --pretend --output rollback.sql
```

Il file contiene i `down()` dall'ultimo al primo e cancella le righe dalla tabella `migrations`.
Va eseguito sullo stesso database: `--dialect` qui non c'è.

Quello che `--pretend` non vede: le letture di dati in una migrazione (`fetch_all`, ...) danno
risultati vuoti. Una migrazione che decide cosa fare in base ai dati può scrivere un SQL diverso
da quello reale (vedi [Migrazioni](migrations.md#provare-prima---pretend)).

## 5. `schema:import`: dall'SQL alle migrazioni

Hai un database che esiste già (un progetto vecchio, uno schema scritto a mano, un gestionale)
e vuoi passare alle migrazioni? `schema:import` legge le tabelle e scrive la migrazione che le
crea, con lo schema builder.

```text
$ remige schema:import
Created: database/migrations/2026_12_10_164333_import_schema.py (tables: teams, users, posts, tags)
Recorded as already run: the tables are already there.

$ remige schema:import --table users --table posts --name create_blog_tables
$ remige schema:import --file legacy.sql --name create_legacy_tables
$ remige schema:import --file dump-mysql-converted.sql --dialect sqlite
```

La migrazione generata è codice normale, da leggere e sistemare:

```python title="database/migrations/2026_12_11_090000_import_schema.py"
"""The tables teams, users, posts, tags: generated by `remige schema:import`."""

from decimal import Decimal

from remige.modules.database import Connection, Expression, Migration


class ImportSchema(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("teams") as table:
            table.id()
            table.string("name", 80).unique()
            table.big_integer("leader_id").nullable()

        with self.schema.create("users") as table:
            table.id()
            table.string("email", 120).unique()
            table.enum("status", ["active", "suspended"]).default("active")
            table.decimal("credit", 10, 3).default(Decimal("0"))
            table.boolean("admin").default(False)
            table.big_integer("team_id").nullable().references("teams").null_on_delete()
            table.datetime("last_seen").use_current()
            table.timestamps()

        with self.schema.create("posts") as table:
            table.id()
            table.big_integer("user_id").references("users").cascade_on_delete()
            table.string("title")
            table.integer("votes").default(0)
            table.string("slug").stored_as("lower(title)")
            table.index("title", name="posts_popular", where="votes > 10")
            table.index(Expression("lower(title)"), name="posts_title_lower")
            table.index(["title", "votes"])
            table.check("votes >= 0", "votes_positive")

        with self.schema.create("tags") as table:
            table.string("name", 40)
            table.big_integer("post_id").references("posts")
            table.primary(["name", "post_id"])

        with self.schema.table("teams") as table:
            table.foreign("leader_id").references("users")

    def down(self, db: Connection) -> None:
        with self.schema.table("teams") as table:
            table.drop_foreign("teams_leader_id_foreign")

        with self.schema.table("tags") as table:
            table.drop_if_exists()

        with self.schema.table("posts") as table:
            table.drop_if_exists()

        with self.schema.table("users") as table:
            table.drop_if_exists()

        with self.schema.table("teams") as table:
            table.drop_if_exists()
```

Cosa riconosce:

- i tipi (`VARCHAR(120)` → `string("email", 120)`, `NUMERIC(10, 3)` → `decimal(...)`,
  `timestamp with time zone` → `datetime_tz(...)`, ...); quello che non conosce diventa
  `table.custom("column", "TYPE")`;
- `id()` per una chiave primaria intera che si incrementa (identità o `serial` su PostgreSQL,
  `INTEGER PRIMARY KEY` su SQLite), `timestamps()` per `created_at`/`updated_at`;
- le colonne `enum` (il vincolo `<table>_<column>_check` con l'elenco dei valori);
- i default: valori (`.default(0)`, `.default("active")`), "adesso" (`.use_current()`) ed
  espressioni (`.default(Expression("..."))`);
- indici (anche parziali, su espressioni, con un metodo come `hash` o `gin`), chiavi esterne con
  le azioni, chiavi primarie su più colonne, `CHECK`, colonne calcolate, collation, commenti;
- l'ordine: ogni tabella dopo quelle che riferisce. Con riferimenti circolari (`teams` ↔ `users`)
  la chiave che chiude il cerchio si aggiunge alla fine, e `down()` la toglie per prima.

**Dal database** (senza `--file`): le tabelle ci sono già, quindi la migrazione è registrata
come **già eseguita** e `migrate` non prova a ricrearle. Su un database nuovo, invece, `migrate`
la esegue e crea le tabelle. La tabella delle migrazioni non viene importata.

**Da un file** (`--file`): il database non viene toccato.

- SQL per SQLite (o senza intestazione, con un database SQLite): il file è eseguito in un
  database **in memoria**, letto e buttato.
- SQL per PostgreSQL, con il database PostgreSQL: il file è eseguito in uno **schema
  temporaneo**, dentro una transazione annullata alla fine. I nomi nel file non devono avere lo
  schema davanti (`users`, non `public.users`).
- La migrazione **non** è registrata come eseguita: `migrate` creerà le tabelle.
- Come in `db:import`, i `BEGIN`/`COMMIT` del file sono saltati e `ROLLBACK`, `SAVEPOINT` e
  simili sono rifiutati: un `COMMIT` nel file non può far restare lo schema temporaneo.
- Su SQLite `ATTACH`, `DETACH` e `VACUUM INTO` sono rifiutati: il file non può aprire o scrivere
  altri file di database.

Leggi comunque un file prima di importarlo: su PostgreSQL gira con **i permessi della tua
connessione**, e quello che il database fa fuori dalla transazione (per esempio `COPY ... TO` un
file del server) non viene annullato.

Il file può venire da qualcun altro, e così i suoi nomi. Qualunque cosa contenga il nome di una
tabella o di una colonna (apici, `"""`, a capo), finisce nella migrazione come stringa Python
con l'escape (`"a\"b"`), mai come codice: la migrazione crea una tabella con esattamente quel
nome, e aprirla o eseguirla non esegue nient'altro. Lo stesso vale per
`make:seeder --from-table` e per i commenti `-- nome` di `db:export`, dove un a capo
chiuderebbe il commento.

## 6. Seeder e SQL

### Un seeder con le righe di una tabella: `--from-table`

Hai riempito a mano una tabella (stati, categorie, impostazioni) e vuoi che ogni database la
abbia uguale? `make:seeder --from-table` scrive un seeder con le sue righe:

```text
$ remige make:seeder StatusesSeeder --from-table statuses
Created: database/seeders/statuses_seeder.py

$ remige make:seeder CatalogSeeder --from-table categories --from-table products
```

```python title="database/seeders/statuses_seeder.py"
"""StatusesSeeder: the rows of statuses (`remige make:seeder --from-table`)."""

from remige.modules.database import Connection, Schema, Seeder


class StatusesSeeder(Seeder):
    def __init__(self, db: Connection, schema: Schema) -> None:
        self.db = db
        self.schema = schema

    def run(self) -> None:
        self.db.insert(
            "statuses",
            [
                {"id": 1, "name": "draft", "final": False},
                {"id": 2, "name": "published", "final": True},
            ],
        )
        self.schema.sync_auto_increment("statuses")
```

- Il seeder è **Python**, non SQL: funziona su ogni database e si modifica come gli altri.
- I valori sono quelli letti: date (`datetime.datetime(...)`), decimali (`Decimal("9.90")`),
  binari, JSON. Gli `import` che servono sono già scritti.
- Con più tabelle, l'ordine segue le chiavi esterne.
- `sync_auto_increment` serve perché gli id sono scritti a mano: su PostgreSQL riallinea il
  contatore, su SQLite non fa nulla.

### Caricare file SQL: `run_sql_file`

Per tanti dati che hai già in SQL (comuni, CAP, un catalogo esportato), un seeder può eseguire un
file, o **tutti i file di una cartella** con una riga sola:

```python title="database/seeders/seeders.py"
class MunicipalitiesSeeder(Seeder):
    def run(self) -> None:
        self.run_sql_file("municipalities.sql")          # database/imports/municipalities.sql
        self.run_sql_file("sql/postcodes.sql")           # database/seeders/sql/postcodes.sql


class CatalogSeeder(Seeder):
    def run(self) -> None:
        self.run_sql_file("catalog")                     # tutti i .sql di database/imports/catalog
```

Con una cartella i file si eseguono **in ordine di nome**: numerali (`001_categorie.sql`,
`002_prodotti.sql`, ...) per decidere l'ordine, come fa `db:export --per-table`. Le sottocartelle
non si leggono.

<!-- test: translated -->
```
database/imports/catalog/
├── 001_categories.sql
├── 002_brands.sql
├── 003_products.sql        riferisce categories e brands: dopo di loro
├── 004_prices.sql
└── 005_images.sql
```

- Un percorso relativo si cerca prima nella cartella dei seeder (`SEEDERS_PATH`), poi in
  quella degli import (`database/imports`).
- I file girano **nella transazione dei seeder**: se poi un altro seeder fallisce, anche le
  loro righe spariscono.
- Se un file ha l'intestazione di un altro database, il seeder si ferma prima di eseguire
  qualcosa, anche degli altri file della cartella. Per un file senza
  intestazione puoi dichiararlo: `self.run_sql_file("municipalities.sql", dialect="postgresql")`.

Un file così si prepara con `db:export --data-only`, una cartella con `--per-table`:

```text
$ remige db:export municipalities.sql --data-only --table municipalities   # storage/exports/municipalities.sql
$ cp storage/exports/municipalities.sql database/imports/                 # dove lo cerca run_sql_file
$ remige db:export catalog --per-table --data-only --table categories --table products
$ cp -r storage/exports/catalog database/imports/                         # self.run_sql_file("catalog")
```

## 7. Ricette

**Da SQLite (sviluppo) a PostgreSQL (produzione), con i dati.**

```text
$ remige db:export move.sql --dialect postgresql
$ DATABASE_URL=postgresql://app:secret@db/app remige db:import move.sql
$ DATABASE_URL=postgresql://app:secret@db/app remige migrate:status    # tutte eseguite
```

**Lo script d'installazione per un cliente che usa PostgreSQL**, senza un PostgreSQL sotto mano:

```text
$ remige migrate --pretend --output install.sql --dialect postgresql
```

**Una copia dei dati di produzione in locale** (su SQLite):

```text
$ DATABASE_URL=postgresql://... remige db:export prod-local.sql --dialect sqlite
$ rm -f database.sqlite3 && remige db:import prod-local.sql
```

**Solo i dati, su un database già migrato** (es. tra due PostgreSQL con le stesse migrazioni):

```text
$ remige migrate
$ remige db:import data.sql             # data.sql scritto con db:export --data-only
```

**Un backup prima di una migrazione rischiosa:**

```text
$ remige db:export backup-$(date +%F).sql && remige migrate --force
```

**Passare alle migrazioni** su un progetto che non le aveva:

```text
$ remige schema:import --name create_initial_tables
$ git add database/migrations && git commit -m "feat: migrations"
```

**La configurazione iniziale come seeder**, partendo da quella che hai preparato a mano:

```text
$ remige make:seeder SettingsSeeder --from-table settings
```

(Per dati che devono essere caricati **una volta sola** in ogni database, meglio una
[migrazione di dati](migrations.md#3-dati-nelle-migrazioni-la-configurazione-al-primo-avvio).)

## 8. Cosa si porta da un database all'altro, e cosa no

Si porta tutto quello che lo schema builder sa scrivere: i tipi astratti (`string`, `decimal`,
`datetime`, `json`, `uuid`, ...), default, `NULL`, chiavi primarie e esterne con le azioni,
indici (anche parziali e su espressioni), `CHECK`, colonne calcolate, `enum`.

Alcune cose cambiano forma, e vanno guardate:

| Da | A | Cosa succede |
|---|---|---|
| PostgreSQL | SQLite | `JSONB` → `TEXT`, `UUID` → `CHAR(36)`, `INET` → `VARCHAR(45)`: SQLite non ha quei tipi |
| SQLite | PostgreSQL | `TEXT` resta `TEXT`: SQLite non distingue un JSON da un testo, quindi su PostgreSQL arriva `TEXT`, non `JSONB` |
| PostgreSQL | altro | i cast (`::text`, `::numeric`) sono tolti dalle espressioni di `CHECK`, indici e colonne calcolate |
| qualsiasi | altro | le **collation** non si portano: hanno nomi diversi su ogni database (`NOCASE` su SQLite, `C` su PostgreSQL) |
| qualsiasi | altro | i tipi `custom` e le espressioni scritte a mano (funzioni di un solo database) restano come sono: se l'altro database non le capisce, l'import fallisce e lo dice |
| PostgreSQL | SQLite | gli indici full-text (`to_tsvector`) e quelli con un metodo (`gin`, `hash`) non esistono su SQLite |

Non si portano: viste, trigger, funzioni, sequenze libere, tipi e schemi di PostgreSQL, tabelle
virtuali FTS5 di SQLite. Per quelle c'è `schema:dump` (stesso database) o l'SQL scritto a mano.

## 9. Dal codice

Tutto quello che fanno i comandi si fa anche dal codice: i comandi sono un sottile strato sopra
queste classi.

| Funzione | Async | Cosa fa |
|---|---|---|
| `DataExporter(db, scheme, migrations_table="migrations")` | — | scrive come SQL lo schema e i dati della connessione `db`; `scheme` è il suo database (`Database.scheme`); con i soli dati `migrations_table` viene saltata |
| `DataExporter.export(dialect=None, tables=None, schema=True, data=True)` | — | le righe del file SQL, una alla volta (anche con tabelle grandi), come `db:export`: `dialect` è il database per cui scrivere, `tables` limita le tabelle, `schema=False` dà solo i dati, `data=False` solo lo schema |
| `DataExporter.export_files(dialect=None, tables=None, schema=True, data=True)` | — | un file per tabella, come `db:export --per-table`: coppie `(nome del file, righe)` numerate nell'ordine delle chiavi esterne, più un ultimo `<n>_foreign_keys.sql` dove serve |
| `DataImporter(db, scheme)` | — | esegue file SQL sulla connessione `db`, il cui database è `scheme` |
| `DataImporter.run(sql, dialect=None, source="SQL")` | — | esegue `sql` in un'unica transazione, come `db:import`, e restituisce quante istruzioni ha eseguito; se il file è per un altro database o un'istruzione fallisce solleva `DataTransferError` e il database resta com'era; `source` è il nome nei messaggi di errore |
| `DataImporter.run_scripts(scripts, dialect=None, name="SQL")` | — | esegue più file `(name, sql)`, in ordine, in un'unica transazione, come `db:import` di una cartella; controlla il database di ogni file prima di eseguire qualsiasi cosa |
| `SqlFiles(config)` | — | le cartelle dei file SQL, `IMPORTS_PATH` ed `EXPORTS_PATH` |
| `SqlFiles.import_path_of(name)` | — | `name` dentro `database/imports`, a meno che sia assoluto o inizi con `./` o `../` |
| `SqlFiles.export_path_of(name)` | — | `name` dentro `storage/exports`, con la stessa regola |
| `SqlFiles.to_import(name)` | — | i file che esegue `db:import [name]`, in ordine: con `None` i file `.sql` della cartella degli import, con una cartella i suoi file `.sql`, con un file quel file (deve finire in `.sql`); `DataTransferError` se non c'è niente da importare |
| `SqlFiles.export_file(now=None, folder=False)` | — | il percorso di un export senza nome, `storage/exports/export_<data>_<ora>.sql`, o con `folder=True` la cartella |
| `SqlFiles.write(file, lines, overwrite=False)` | — | scrive le righe in `file` passando da un file temporaneo leggibile solo da te, e crea la cartella: se qualcosa fallisce, nessun file scritto a metà; un file che esiste già è un errore, se non passi `overwrite=True` |
| `SqlFiles.write_folder(folder, files)` | — | scrive le coppie `(name, lines)` in una cartella nuova e restituisce i percorsi; `DataTransferError` se la cartella esiste già, e se qualcosa fallisce la cartella non c'è |
| `split_statements(sql)` | — | le istruzioni di un file SQL, senza il `;` finale e senza quelle vuote; gestisce stringhe, commenti, blocchi `$$` e trigger |
| `Migrator.pretend_migrate(dialect=None)` | — | l'SQL che eseguirebbe `migrate`, senza eseguirlo: `[(migration, [sql])]`, come `migrate --pretend`; con `dialect` tutte le migrazioni, per un altro database |
| `Migrator.pretend_rollback(steps=None)` | — | l'SQL che eseguirebbe `migrate:rollback`, senza eseguirlo |
| `Migrator.migrate_script(dialect=None)` | — | un file SQL che fa quello che farebbe `migrate`, con le righe della tabella delle migrazioni, come `migrate --pretend --output`; con `dialect` crea tutto da zero per un altro database |
| `Migrator.rollback_script(steps=None)` | — | un file SQL che fa quello che farebbe `migrate:rollback` |
| `Migrator.generate(name="import_schema", tables=None, file=None, dialect=None, now=None)` | — | scrive una migrazione che crea tabelle che esistono già, come `schema:import`, e restituisce `(file della migrazione, tabelle, registrata come eseguita)`; con `file` le tabelle si leggono da un file SQL invece che dal database |

Un servizio di backup, con le dipendenze nel costruttore:

```python title="app/services/backup.py"
from pathlib import Path

from remige import Config
from remige.modules.database import Connection, DataExporter, DataImporter, Database
from remige.modules.database import SqlFiles


class Backup:
    def __init__(self, db: Connection, database: Database, config: Config) -> None:
        self.db = db
        self.scheme = database.scheme
        self.files = SqlFiles(config)

    def save(self, target: str | None = None) -> Path:
        """Like `remige db:export [--dialect target]`: a new file in storage/exports."""
        file = self.files.export_file()
        self.files.write(file, DataExporter(self.db, self.scheme).export(dialect=target))
        return file

    def load(self, name: str | None = None) -> int:
        """Like `remige db:import [name]`: all or nothing (run_scripts commits or rolls back)."""
        scripts = [(f.name, f.read_text(encoding="utf-8")) for f in self.files.to_import(name)]
        return DataImporter(self.db, self.scheme).run_scripts(scripts)


with app.scope():
    backup = app.resolve(Backup)
    backup.save()                               # storage/exports/export_2026_12_11_153000.sql
    backup.save(target="postgresql")            # lo stesso, per PostgreSQL
    backup.load()                               # tutti i .sql di database/imports
    backup.load("customers.sql")                # solo database/imports/customers.sql
```

Un file per tabella, come `db:export --per-table`, e il ritorno:

```python
with app.scope():
    db, scheme = app.resolve(Connection), app.resolve(Database).scheme
    files = SqlFiles(app.resolve(Config))
    folder = files.export_file(folder=True)              # storage/exports/export_<date>_<time>
    written = files.write_folder(folder, DataExporter(db, scheme).export_files(dialect="postgresql"))

    scripts = [(f.name, f.read_text(encoding="utf-8")) for f in written]
    DataImporter(db, scheme).run_scripts(scripts, name=folder.name)   # tutto o niente
```

Solo le righe di due tabelle, in memoria, senza file:

```python
with app.scope():
    exporter = DataExporter(app.resolve(Connection), app.resolve(Database).scheme)
    sql = "\n".join(exporter.export(tables=["statuses", "roles"], schema=False))
```

Le migrazioni in SQL, e una migrazione dalle tabelle che esistono già:

```python
from remige.modules.database import Migrator

with app.scope():
    migrator = app.resolve(Migrator)
    for name, statements in migrator.pretend_migrate():      # come migrate --pretend
        print(name, *statements, sep="\n  ")
    sql = migrator.migrate_script(dialect="postgresql")      # come --pretend --output --dialect
    file, tables, recorded = migrator.generate("create_initial_tables", tables=["users"])
```

Per leggere la struttura di una tabella c'è `schema.inspect("users")`, che restituisce un
`TableInfo` (colonne, chiavi, indici, vincoli); `reflect(info, schema.dialect)` ne fa la `Table`
dello schema builder. Com'è fatto dentro: [Com'è fatto il modulo database](../under-the-hood/database-internals.md).
