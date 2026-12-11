# Import ed export in SQL

Remige sa scrivere in SQL quello che descrivi in Python, e rileggere in Python quello che
esiste già in SQL. Tutto passa per lo [schema builder](schema.md), quindi l'SQL si può scrivere
**per il database che vuoi**: sviluppi su SQLite e prepari i file per PostgreSQL, o viceversa.

| Vuoi... | Comando |
|---|---|
| copiare schema e dati in un file SQL (backup, trasloco) | `remige db:export FILE [--dialect ...]` |
| eseguire un file SQL nel database | `remige db:import FILE [--dialect ...]` |
| l'SQL delle migrazioni, da eseguire altrove | `remige migrate --pretend --output FILE [--dialect ...]` |
| una migrazione dalle tabelle che hai già | `remige schema:import [--table ...] [--file FILE]` |
| un seeder con le righe di una tabella | `remige make:seeder Nome --from-table tabella` |
| caricare un file SQL (o una cartella) da un seeder | `self.run_sql_file("file.sql")`, `self.run_sql_file("cartella")` |

`--dialect` dice **per quale database** è l'SQL: `sqlite` o `postgresql` (anche `postgres`), e
ogni database che [aggiungi tu](nuovo-database.md). Senza `--dialect` vale il database della
connessione (`DATABASE_URL`).

### Le cartelle: `database/imports` e `database/exports`

I file SQL hanno due cartelle, accanto a quelle delle migrazioni e dei seeder, così quelli che
carichi e quelli che generi non si mischiano:

```
mio_progetto/
└── database/
    ├── migrations/
    ├── seeders/
    ├── imports/                       IMPORTS_PATH: i file da caricare
    │   ├── 001_ruoli.sql                  remige db:import          (tutti, in ordine di nome)
    │   ├── 002_clienti.sql                remige db:import 002_clienti.sql
    │   └── catalogo/                      remige db:import catalogo  (solo questa cartella)
    │       ├── 001_categorie.sql
    │       └── 002_prodotti.sql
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

- `database/exports` si crea da sola al primo `db:export` (o `migrate --pretend --output`);
- `database/imports` la crei tu quando metti il primo file: `mkdir -p database/imports`.
  Finché non c'è, `remige db:import` risponde `La cartella 'database/imports' non esiste.`

Un progetto di esempio con la cartella degli import già pronta è in
[`examples/database/imports/`](../examples/database/imports/).

| Comando | Cartella |
|---|---|
| `db:import`, `schema:import --file`, `run_sql_file()` | **legge** da `database/imports` |
| `db:export`, `migrate --pretend --output` | **scrive** in `database/exports` |

Un percorso relativo vale dentro la cartella del comando; uno che inizia con `./` o `../`, o
assoluto, vale così com'è.

| Scrivi | File |
|---|---|
| `remige db:import` | tutti i `.sql` di `database/imports`, in ordine di nome (le sottocartelle no) |
| `remige db:import catalogo` | tutti i `.sql` di `database/imports/catalogo`, in ordine di nome |
| `remige db:import clienti.sql` | `database/imports/clienti.sql` (solo file `.sql`) |
| `remige db:import catalogo/002_prodotti.sql` | un file di una sottocartella |
| `remige db:import ./dump.sql` | `dump.sql` nella cartella corrente |
| `remige db:export` | `database/exports/export_<data>_<ora>.sql` |
| `remige db:export --per-table` | la cartella `database/exports/export_<data>_<ora>/`, un file per tabella |
| `remige db:export backup.sql` | `database/exports/backup.sql` |
| `remige db:export clienti/2026.sql` | `database/exports/clienti/2026.sql` |
| `remige db:export /tmp/backup.sql` | `/tmp/backup.sql` |
| `remige db:export -` | nessun file: sullo schermo (da passare a `less`, `sqlite3`, `psql`) |
| `remige migrate --pretend --output deploy.sql` | `database/exports/deploy.sql` |
| `remige schema:import --file legacy.sql` | legge `database/imports/legacy.sql` |
| `self.run_sql_file("comuni.sql")` | `database/seeders/comuni.sql`, se no `database/imports/comuni.sql` |
| `self.run_sql_file("catalogo")` | tutti i `.sql` di `database/imports/catalogo`, in ordine di nome |

Per caricare un file che ti hanno dato, o un export fatto su un altro computer:

```text
$ mkdir -p database/imports
$ cp ~/Scaricati/clienti.sql database/imports/
$ remige db:import clienti.sql                                    # solo questo
$ cp -r database/exports/export_2026_12_11_160000 database/imports/copia
$ remige db:import copia                                          # tutta la cartella
$ remige db:import                                                # tutti i .sql di imports/
```

Altre cartelle? `IMPORTS_PATH` ed `EXPORTS_PATH` nel `.env`.

**Git.** `database/exports` contiene file generati, spesso con dati veri: escludila
(`database/exports/` nel `.gitignore`). `database/imports` dipende da cosa ci metti: i dati di
configurazione (ruoli, stati, comuni) si versionano come il resto del codice; una copia dei dati
dei clienti no.

## Indice

1. [L'intestazione dei file](#1-lintestazione-dei-file)
2. [`db:export`: schema e dati in un file](#2-dbexport-schema-e-dati-in-un-file) (o [uno per tabella](#un-file-per-tabella---per-table))
3. [`db:import`: eseguire un file](#3-dbimport-eseguire-un-file)
4. [`migrate --pretend --output`: le migrazioni in SQL](#4-migrate---pretend---output-le-migrazioni-in-sql)
5. [`schema:import`: dall'SQL alle migrazioni](#5-schemaimport-dallsql-alle-migrazioni)
6. [Seeder e SQL](#6-seeder-e-sql)
7. [Ricette](#7-ricette)
8. [Cosa si porta da un database all'altro, e cosa no](#8-cosa-si-porta-da-un-database-allaltro-e-cosa-no)
9. [Dal codice](#9-dal-codice)

Ogni opzione, con tutte le combinazioni ammesse e quelle rifiutate: [cli.md](cli.md#comandi-inclusi).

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
Errore: backup-pg.sql è SQL per postgresql, ma il database è sqlite: rigeneralo con
`remige db:export FILE --dialect sqlite` (o `remige migrate --pretend --output FILE --dialect sqlite`).
```

## 2. `db:export`: schema e dati in un file

```text
$ remige db:export backup.sql                          # tutto, per questo database
$ remige db:export prod.sql --dialect postgresql       # tutto, per PostgreSQL
$ remige db:export schema.sql --schema-only            # solo le tabelle
$ remige db:export dati.sql --data-only                # solo le righe
$ remige db:export stati.sql --table stati --table ruoli   # solo alcune tabelle
$ remige db:export                                     # database/exports/export_<data>_<ora>.sql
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
    table.enum("stato", ["attivo", "sospeso"]).default("attivo")
    table.boolean("admin").default(False)
    table.binary("avatar").nullable()

with self.schema.create("posts") as table:
    table.id()
    table.foreign_id("user_id").references("users").cascade_on_delete()
    table.string("titolo")
    table.integer("voti").default(0)
    table.index("titolo", "posts_popolari", where="voti > 10")
```

...esportato con `remige db:export prod.sql --dialect postgresql` diventa:

```sql
-- remige: dialect=postgresql
-- remige db:export da sqlite: schema e dati, 2 tabelle.

BEGIN;

CREATE TABLE "users" (
    "id" BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    "email" VARCHAR(120) NOT NULL,
    "stato" VARCHAR(255) NOT NULL DEFAULT 'attivo' CONSTRAINT "users_stato_check" CHECK ("stato" IN ('attivo', 'sospeso')),
    "admin" BOOLEAN NOT NULL DEFAULT FALSE,
    "avatar" BYTEA
);
CREATE UNIQUE INDEX "users_email_unique" ON "users" ("email");

CREATE TABLE "posts" (
    "id" BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    "user_id" BIGINT NOT NULL,
    "titolo" VARCHAR(255) NOT NULL,
    "voti" INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX "posts_popolari" ON "posts" ("titolo") WHERE voti > 10;

-- users
INSERT INTO "users" ("id", "email", "stato", "admin", "avatar") VALUES
    (1, 'ada@example.com', 'attivo', TRUE, '\x00ff'::bytea),
    (2, 'bob@example.com', 'sospeso', FALSE, NULL);
SELECT setval(pg_get_serial_sequence('"users"', 'id'), coalesce(max("id"), 0) + 1, false) FROM "users";

-- posts
INSERT INTO "posts" ("id", "user_id", "titolo", "voti") VALUES
    (1, 1, 'Ciao; mondo', 12);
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
- le colonne calcolate (`stored_as`) non sono negli `INSERT`: il database le ricalcola.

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
$ psql "$DATABASE_URL" -f database/exports/prod.sql
$ sqlite3 copia.sqlite3 < database/exports/backup.sql
$ remige db:export - --dialect sqlite | sqlite3 copia.sqlite3
```

### Un file per tabella: `--per-table`

Con `--per-table` l'export è una **cartella** con un file per tabella. Comodo per guardare o
versionare una tabella alla volta, per passare a qualcuno solo i dati che gli servono, o per
ricaricare una tabella sola.

```text
$ remige db:export --per-table
Esportato: database/exports/export_2026_12_11_160000 (4 file)
$ remige db:export catalogo --per-table --table categorie --table prodotti   # database/exports/catalogo/
$ remige db:export pg --per-table --dialect postgresql                       # per PostgreSQL
$ remige db:export stati --per-table --data-only                             # solo le righe
```

```
database/exports/export_2026_12_11_160000/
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
- Una cartella che esiste già non viene sovrascritta: scegli un altro nome.

Per importarla, copiala tra gli import; poi si carica la cartella intera, in un'unica
transazione, o un file solo:

```text
$ cp -r database/exports/export_2026_12_11_160000 database/imports/copia
$ remige db:import copia                                        # tutti i file, tutto o niente
Importato: database/imports/copia (4 file, 31 istruzioni)
$ remige db:import copia/003_users.sql                          # solo users
```

## 3. `db:import`: eseguire un file

```text
$ remige db:import                                      # tutti i .sql di database/imports
Importato: database/imports (3 file, 42 istruzioni)
$ remige db:import backup.sql                           # database/imports/backup.sql
Importato: database/imports/backup.sql (14 istruzioni)
$ remige db:import catalogo                             # una sottocartella: i suoi .sql in ordine di nome
$ remige db:import legacy.sql --dialect postgresql      # file senza intestazione
$ remige db:import backup.sql --force                   # in produzione, senza conferma
```

- Il file è eseguito **in un'unica transazione**: se un'istruzione fallisce, non resta nulla e
  l'errore dice quale (`istruzione 7`). Con una cartella la transazione è una per tutti i file, e
  l'errore dice anche il file (`Import di 003_users.sql fallito (istruzione 2)`).
- I `BEGIN`/`COMMIT` e i `PRAGMA foreign_keys` del file sono saltati: la transazione la gestisce
  `db:import`.
- Su SQLite le chiavi esterne sono sospese durante l'import e **controllate alla fine**: un
  riferimento rotto annulla tutto.
- Il file è diviso in istruzioni senza farsi ingannare dai `;` dentro stringhe, commenti,
  blocchi `$$ ... $$` di PostgreSQL e trigger `BEGIN ... END` di SQLite.
- In produzione (`APP_ENV=production`) chiede conferma, come `migrate`.

Per importare su un database già creato, usa un file con i soli dati (`--data-only`); un file
completo ha le `CREATE TABLE` e va importato in un database **vuoto**.

## 4. `migrate --pretend --output`: le migrazioni in SQL

`--pretend` mostra l'SQL delle migrazioni senza eseguirlo; con `--output` lo scrive in un file
**pronto da eseguire**: con i parametri al loro posto, nella transazione, con le righe che
registrano le migrazioni nella tabella `migrations`.

```text
$ remige migrate --pretend --output deploy.sql
SQL scritto: database/exports/deploy.sql
```

```sql
-- remige: dialect=postgresql
-- remige migrate --pretend --output: 1 migrazione.

BEGIN;
CREATE TABLE IF NOT EXISTS migrations (migration VARCHAR(255) PRIMARY KEY, batch INTEGER NOT NULL);

-- 2026_12_12_090000_add_telefono_to_users_table
ALTER TABLE "users" ADD COLUMN "telefono" VARCHAR(30);
INSERT INTO migrations (migration, batch) VALUES ('2026_12_12_090000_add_telefono_to_users_table', 3);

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
db.insert("stati", [{"nome": "bozza"}, {"nome": "pubblicato", "finale": True}])
```

```sql
INSERT INTO "stati" ("nome") VALUES ('bozza');
INSERT INTO "stati" ("nome", "finale") VALUES ('pubblicato', TRUE);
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
da quello reale (vedi [Migrazioni](migrazioni.md#provare-prima---pretend)).

## 5. `schema:import`: dall'SQL alle migrazioni

Hai un database che esiste già (un progetto vecchio, uno schema scritto a mano, un gestionale)
e vuoi passare alle migrazioni? `schema:import` legge le tabelle e scrive la migrazione che le
crea, con lo schema builder.

```text
$ remige schema:import
Creata: database/migrations/2026_12_10_164333_import_schema.py (tabelle: teams, users, posts, tags)
Registrata come già eseguita: le tabelle ci sono già.

$ remige schema:import --table users --table posts --name create_blog_tables
$ remige schema:import --file legacy.sql --name create_legacy_tables
$ remige schema:import --file dump-mysql-convertito.sql --dialect sqlite
```

La migrazione generata è codice normale, da leggere e sistemare:

```python
"""Le tabelle teams, users, posts, tags: generata da `remige schema:import`."""

from decimal import Decimal

from remige.modules.database import Connection, Expression, Migration


class ImportSchema(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("teams") as table:
            table.id()
            table.string("nome", 80).unique()
            table.big_integer("capo_id").nullable()

        with self.schema.create("users") as table:
            table.id()
            table.string("email", 120).unique()
            table.enum("stato", ["attivo", "sospeso"]).default("attivo")
            table.decimal("credito", 10, 3).default(Decimal("0"))
            table.boolean("admin").default(False)
            table.big_integer("team_id").nullable().references("teams").null_on_delete()
            table.datetime("visto").use_current()
            table.timestamps()

        with self.schema.create("posts") as table:
            table.id()
            table.big_integer("user_id").references("users").cascade_on_delete()
            table.string("titolo")
            table.integer("voti").default(0)
            table.string("slug").stored_as("lower(titolo)")
            table.index("titolo", name="posts_popolari", where="voti > 10")
            table.index(Expression("lower(titolo)"), name="posts_titolo_lower")
            table.index(["titolo", "voti"])
            table.check("voti >= 0", "voti_positivi")

        with self.schema.create("tags") as table:
            table.string("nome", 40)
            table.big_integer("post_id").references("posts")
            table.primary(["nome", "post_id"])

        with self.schema.table("teams") as table:
            table.foreign("capo_id").references("users")

    def down(self, db: Connection) -> None:
        with self.schema.table("teams") as table:
            table.drop_foreign("teams_capo_id_foreign")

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
  `table.custom("colonna", "TIPO")`;
- `id()` per una chiave primaria intera che si incrementa (identità o `serial` su PostgreSQL,
  `INTEGER PRIMARY KEY` su SQLite), `timestamps()` per `created_at`/`updated_at`;
- le colonne `enum` (il vincolo `<tabella>_<colonna>_check` con l'elenco dei valori);
- i default: valori (`.default(0)`, `.default("attivo")`), "adesso" (`.use_current()`) ed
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

## 6. Seeder e SQL

### Un seeder con le righe di una tabella: `--from-table`

Hai riempito a mano una tabella (stati, categorie, impostazioni) e vuoi che ogni database la
abbia uguale? `make:seeder --from-table` scrive un seeder con le sue righe:

```text
$ remige make:seeder StatiSeeder --from-table stati
Creato: database/seeders/stati_seeder.py

$ remige make:seeder CatalogoSeeder --from-table categorie --from-table prodotti
```

```python
"""StatiSeeder: le righe di stati (`remige make:seeder --from-table`)."""

from remige.modules.database import Connection, Schema, Seeder


class StatiSeeder(Seeder):
    def __init__(self, db: Connection, schema: Schema) -> None:
        self.db = db
        self.schema = schema

    def run(self) -> None:
        self.db.insert(
            "stati",
            [
                {"id": 1, "nome": "bozza", "finale": False},
                {"id": 2, "nome": "pubblicato", "finale": True},
            ],
        )
        self.schema.sync_auto_increment("stati")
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

```python
class ComuniSeeder(Seeder):
    def run(self) -> None:
        self.run_sql_file("comuni.sql")                  # database/imports/comuni.sql
        self.run_sql_file("sql/cap.sql")                 # database/seeders/sql/cap.sql


class CatalogoSeeder(Seeder):
    def run(self) -> None:
        self.run_sql_file("catalogo")                    # tutti i .sql di database/imports/catalogo
```

Con una cartella i file si eseguono **in ordine di nome**: numerali (`001_categorie.sql`,
`002_prodotti.sql`, ...) per decidere l'ordine, come fa `db:export --per-table`. Le sottocartelle
non si leggono.

```
database/imports/catalogo/
├── 001_categorie.sql
├── 002_marche.sql
├── 003_prodotti.sql        riferisce categorie e marche: dopo di loro
├── 004_prezzi.sql
└── 005_immagini.sql
```

- Un percorso relativo si cerca prima nella cartella dei seeder (`SEEDERS_PATH`), poi in
  quella degli import (`database/imports`).
- I file girano **nella transazione dei seeder**: se poi un altro seeder fallisce, anche le
  loro righe spariscono.
- Se un file ha l'intestazione di un altro database, il seeder si ferma prima di eseguire
  qualcosa, anche degli altri file della cartella. Per un file senza
  intestazione puoi dichiararlo: `self.run_sql_file("comuni.sql", dialect="postgresql")`.

Un file così si prepara con `db:export --data-only`, una cartella con `--per-table`:

```text
$ remige db:export comuni.sql --data-only --table comuni     # database/exports/comuni.sql
$ cp database/exports/comuni.sql database/imports/            # dove lo cerca run_sql_file
$ remige db:export catalogo --per-table --data-only --table categorie --table prodotti
$ cp -r database/exports/catalogo database/imports/           # self.run_sql_file("catalogo")
```

## 7. Ricette

**Da SQLite (sviluppo) a PostgreSQL (produzione), con i dati.**

```text
$ remige db:export trasloco.sql --dialect postgresql
$ DATABASE_URL=postgresql://app:segreto@db/app remige db:import trasloco.sql
$ DATABASE_URL=postgresql://app:segreto@db/app remige migrate:status    # tutte eseguite
```

**Lo script d'installazione per un cliente che usa PostgreSQL**, senza un PostgreSQL sotto mano:

```text
$ remige migrate --pretend --output install.sql --dialect postgresql
```

**Una copia dei dati di produzione in locale** (su SQLite):

```text
$ DATABASE_URL=postgresql://... remige db:export prod-locale.sql --dialect sqlite
$ rm -f database.sqlite3 && remige db:import prod-locale.sql
```

**Solo i dati, su un database già migrato** (es. tra due PostgreSQL con le stesse migrazioni):

```text
$ remige migrate
$ remige db:import dati.sql             # dati.sql scritto con db:export --data-only
```

**Un backup prima di una migrazione rischiosa:**

```text
$ remige db:export backup-$(date +%F).sql && remige migrate --force
```

**Passare alle migrazioni** su un progetto che non le aveva:

```text
$ remige schema:import --name create_initial_tables
$ git add database/migrations && git commit -m "feat: migrazioni"
```

**La configurazione iniziale come seeder**, partendo da quella che hai preparato a mano:

```text
$ remige make:seeder ImpostazioniSeeder --from-table impostazioni
```

(Per dati che devono essere caricati **una volta sola** in ogni database, meglio una
[migrazione di dati](migrazioni.md#3-dati-nelle-migrazioni-la-configurazione-al-primo-avvio).)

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

| Comando | Dal codice |
|---|---|
| `db:export` | `DataExporter(db, scheme).export(dialect=..., tables=..., schema=..., data=...)` (le righe) |
| `db:export --per-table` | `DataExporter(db, scheme).export_files(...)`: `(nome del file, righe)` per ogni file |
| `db:import` | `DataImporter(db, scheme).run(sql, dialect=...)` (le istruzioni eseguite) |
| `db:import` di una cartella | `DataImporter(db, scheme).run_scripts([(nome, sql), ...])`, in un'unica transazione |
| `migrate --pretend --output` | `Migrator.migrate_script(dialect=...)`, `Migrator.rollback_script(steps)` |
| `migrate --pretend` | `Migrator.pretend_migrate()`, `Migrator.pretend_rollback()` |
| `schema:import` | `Migrator.generate(name, tables=..., file=..., dialect=...)` |
| le cartelle `database/imports` ed `export` | `SqlFiles(config)`: `import_path_of(...)`, `export_path_of(...)`, `to_import(nome)`, `export_file()`, `write(file, righe)`, `write_folder(cartella, file)` |

Un servizio di backup, con le dipendenze nel costruttore:

```python
from pathlib import Path

from remige import Config
from remige.modules.database import Connection, DataExporter, DataImporter, Database
from remige.modules.database.data import SqlFiles


class Backup:
    def __init__(self, db: Connection, database: Database, config: Config) -> None:
        self.db = db
        self.scheme = database.scheme
        self.files = SqlFiles(config)

    def salva(self, per: str | None = None) -> Path:
        """Come `remige db:export [--dialect per]`: un file nuovo in database/exports."""
        file = self.files.export_file()
        self.files.write(file, DataExporter(self.db, self.scheme).export(dialect=per))
        return file

    def carica(self, nome: str | None = None) -> int:
        """Come `remige db:import [nome]`: tutto o niente (commit o rollback li fa run_scripts)."""
        file = [(f.name, f.read_text(encoding="utf-8")) for f in self.files.to_import(nome)]
        return DataImporter(self.db, self.scheme).run_scripts(file)


with app.scope():
    backup = app.resolve(Backup)
    backup.salva()                              # database/exports/export_2026_12_11_153000.sql
    backup.salva(per="postgresql")              # lo stesso, per PostgreSQL
    backup.carica()                             # tutti i .sql di database/imports
    backup.carica("clienti.sql")                # solo database/imports/clienti.sql
```

Un file per tabella, come `db:export --per-table`, e il ritorno:

```python
with app.scope():
    db, scheme = app.resolve(Connection), app.resolve(Database).scheme
    files = SqlFiles(app.resolve(Config))
    cartella = files.export_file(folder=True)            # database/exports/export_<data>_<ora>
    files.write_folder(cartella, DataExporter(db, scheme).export_files(dialect="postgresql"))

    file = [(f.name, f.read_text(encoding="utf-8")) for f in files.sql_files(cartella)]
    DataImporter(db, scheme).run_scripts(file, name=cartella.name)   # tutto o niente
```

Solo le righe di due tabelle, in memoria, senza file:

```python
with app.scope():
    exporter = DataExporter(app.resolve(Connection), app.resolve(Database).scheme)
    sql = "\n".join(exporter.export(tables=["stati", "ruoli"], schema=False))
```

Le migrazioni in SQL, e una migrazione dalle tabelle che esistono già:

```python
from remige.modules.database import Migrator

with app.scope():
    migrator = app.resolve(Migrator)
    for nome, istruzioni in migrator.pretend_migrate():      # come migrate --pretend
        print(nome, *istruzioni, sep="\n  ")
    sql = migrator.migrate_script(dialect="postgresql")      # come --pretend --output --dialect
    file, tabelle, registrata = migrator.generate("create_initial_tables", tables=["users"])
```

Per leggere la struttura di una tabella c'è `schema.inspect("users")`, che restituisce un
`TableInfo` (colonne, chiavi, indici, vincoli); `reflect(info, schema.dialect)` ne fa la `Table`
dello schema builder. Com'è fatto dentro: [Com'è fatto il modulo database](database.md).
