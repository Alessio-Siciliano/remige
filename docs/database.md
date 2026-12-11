# Com'è fatto il modulo database

Questa guida spiega **come è organizzato** `remige.modules.database`:
- le cartelle e i file, e come sono scelti i loro nomi;
- come un blocco `with self.schema.create(...)` diventa SQL;
- come si aggiunge un database ([guida dedicata](nuovo-database.md));
- come funzionano import ed export in SQL;
- a cosa servono gli *stub*.

Per **usare** il modulo: [moduli.md](moduli.md#database--remigemodulesdatabase) (connessioni),
[migrazioni.md](migrazioni.md), [schema.md](schema.md) (lo schema builder), [seeder.md](seeder.md),
[dati.md](dati.md) (import ed export in SQL).

## Indice

1. [La convenzione dei nomi](#1-la-convenzione-dei-nomi)
2. [La struttura delle cartelle](#2-la-struttura-delle-cartelle)
3. [Lo schema builder: il cosa e il come](#3-lo-schema-builder-il-cosa-e-il-come)
4. [Cosa fa la Table](#4-cosa-fa-la-table)
5. [Cosa fa il Dialect](#5-cosa-fa-il-dialect)
6. [Un esempio dall'inizio alla fine](#6-un-esempio-dallinizio-alla-fine)
7. [La cartella di SQLite](#7-la-cartella-di-sqlite)
8. [Aggiungere un database SQL](#8-aggiungere-un-database-sql)
9. [Gli stub: i modelli dei file generati](#9-gli-stub-i-modelli-dei-file-generati)
10. [Dalla migrazione al database: il percorso completo](#10-dalla-migrazione-al-database-il-percorso-completo)
11. [Il percorso inverso: dal database alla Table (import ed export)](#11-il-percorso-inverso-dal-database-alla-table-import-ed-export)

## 1. La convenzione dei nomi

**La cartella dice il ruolo, il file dice di chi o di cosa si tratta. Niente suffissi.** Il ruolo
è già scritto nel percorso, quindi il nome del file non lo ripete:

| Percorso | Si legge | Non serve |
|---|---|---|
| `schema/dialects/postgres/dialect.py` | il dialetto di PostgreSQL | `postgres_dialect.py` |
| `schema/dialects/postgres/inspection.py` | la lettura delle tabelle di PostgreSQL | `postgres_inspection.py` |
| `migrations/generator.py` | chi scrive i file delle migrazioni | `migration_generator.py` |
| `migrations/migration.py` | la classe base e la tabella delle migrazioni | `migration_base.py` |
| `seeders/runner.py` | chi esegue i seeder | `seeder_runner.py` |
| `commands/migrations.py` | i comandi delle migrazioni | `migration_commands.py` |

**Le classi invece hanno il nome completo**, perché si importano e si leggono fuori dalla loro
cartella: `PostgresDialect`, `MigrationCreator`, `SeederRunner`. Nel codice
`from ...postgres.dialect import PostgresDialect` è chiaro; un `Dialect` qualsiasi non lo sarebbe.

**Ogni database ha la sua cartella** in `schema/dialects/`, con dentro **tutto** quello che lo
riguarda: l'SQL e lo `schema:dump` (`dialect.py`), la lettura delle tabelle (`inspection.py`)
e gli strumenti che servono solo a lui (SQLite ha `rebuild.py` e `parser.py`). Aggiungere un
database significa
aggiungere una cartella; toglierlo, toglierla.

**Niente file piccoli per una classe sola**: le parti che vanno sempre insieme stanno nello
stesso file (`column.py` ha `Column`, `ForeignKey` ed `Expression`; `migration.py` ha
`Migration` e `MigrationRepository`). Un file nuovo nasce quando ha un ruolo suo.

**Le cartelle che contengono "uno per tipo" sono al plurale**: `dialects/` (un dialetto per
database), `migrations/`, `seeders/`, `commands/`, `stubs/`.

**Un nome che inizia con `_` è interno** al suo file: non va importato da fuori, e può cambiare.

**I test hanno le stesse cartelle del codice**, e il test di `x.py` si chiama `test_x.py`:

| Codice | Test |
|---|---|
| `schema/table.py` | `tests/modules/database/schema/test_table.py` |
| `schema/dialects/postgres/dialect.py` | `tests/modules/database/schema/dialects/postgres/test_dialect.py` |
| `schema/dialects/sqlite/parser.py` | `tests/modules/database/schema/dialects/sqlite/test_parser.py` |
| `migrations/generator.py` | `tests/modules/database/migrations/test_generator.py` |
| `seeders/runner.py` | `tests/modules/database/seeders/test_runner.py` |

Le funzionalità che usano più file hanno un test col nome della funzionalità, nella cartella
dove si usano: `migrations/test_pretend.py`, `migrations/test_schema_dump.py`,
`migrations/test_commands.py`.

## 2. La struttura delle cartelle

```
src/remige/modules/database/
├── __init__.py              le classi pubbliche: from remige.modules.database import ...
├── provider.py              DatabaseProvider: registra Database, Connection, Schema e i comandi
├── database.py              Database: sa come connettersi (URL, driver, pool)
├── connection.py            Connection, AsyncConnection: la connessione di una richiesta
├── pool.py                  il pool di connessioni di PostgreSQL (DB_POOL=true)
│
├── schema/                  LO SCHEMA BUILDER
│   ├── __init__.py
│   ├── schema.py            Schema: il punto d'ingresso (create, table, has_table, ...) e schema:dump
│   ├── table.py             Table e Operation: COSA si vuole, uguale per ogni database
│   ├── column.py            Column, ForeignKey, Expression (SQL così com'è) e i controlli sui valori
│   ├── inspection.py        TableInfo: una tabella COM'È nel database (colonne, chiavi, indici)
│   ├── reflect.py           reflect(): da una TableInfo alla Table che la crea
│   │
│   └── dialects/            COME si scrive in SQL: una cartella per database
│       ├── __init__.py
│       ├── base.py          Dialect: la classe base, la parte comune a tutti
│       ├── postgres/
│       │   ├── __init__.py
│       │   ├── dialect.py   PostgresDialect(Dialect), anche schema:dump con pg_dump e psql
│       │   └── inspection.py  legge una tabella dal catalogo (pg_attribute, pg_constraint, ...)
│       └── sqlite/
│           ├── __init__.py
│           ├── dialect.py   SQLiteDialect(Dialect), schema:dump e foreign_keys_suspended()
│           ├── inspection.py  legge una tabella dai PRAGMA e dal testo della CREATE TABLE
│           ├── rebuild.py   TableRebuilder: ricostruisce una tabella (e TableText)
│           └── parser.py    legge il testo di una CREATE TABLE
│
├── migrations/              LE MIGRAZIONI
│   ├── __init__.py
│   ├── migration.py         Migration (la classe dei tuoi file), MigrationStatus, MigrationRepository
│   ├── migrator.py          Migrator: esegue, annulla, --pretend, fresh, schema:dump
│   ├── generator.py         i file nuovi: MigrationCreator (make:migration), MigrationGenerator (schema:import)
│   └── stubs/               i modelli dei file creati da make:migration
│       ├── migration.create.stub
│       ├── migration.update.stub
│       └── migration.stub
│
├── seeders/                 I SEEDER
│   ├── __init__.py
│   ├── seeder.py            Seeder: la classe dei tuoi seeder
│   ├── runner.py            SeederRunner: trova, crea ed esegue i seeder (anche file SQL)
│   ├── generator.py         SeederGenerator: un seeder con le righe di una tabella (--from-table)
│   └── stubs/               i modelli dei file creati da make:seeder
│       ├── seeder.database.stub
│       └── seeder.stub
│
├── data/                    IMPORT ED EXPORT IN SQL
│   ├── __init__.py
│   ├── script.py            i file SQL: dividerli in istruzioni, i parametri, l'intestazione, SqlRecorder
│   ├── exporter.py          DataExporter: schema e dati in SQL, per un database a scelta (db:export)
│   ├── importer.py          DataImporter: esegue un file SQL in una transazione (db:import)
│   └── files.py             SqlFiles: le cartelle database/imports ed export
│
└── commands/                I COMANDI `remige ...`
    ├── __init__.py          DATABASE_COMMANDS: tutti i comandi, per il provider
    ├── migrations.py        migrate, migrate:status, ..., make:migration, schema:dump, schema:import
    ├── seeders.py           db:seed, make:seeder
    └── data.py              db:export, db:import
```

Le dipendenze vanno in una direzione sola: `commands/` usa `migrations/`, `seeders/` e `data/`,
che usano `schema/`, che usa `connection.py`. `schema/` non sa nulla delle migrazioni: per questo si usa
anche nei seeder e nel tuo codice.

Nel tuo progetto le cartelle corrispondenti sono:

```
mio_progetto/
├── database/
│   ├── migrations/       i file delle migrazioni (MIGRATIONS_PATH)
│   ├── seeders/          i seeder (SEEDERS_PATH)
│   ├── schema/           il file di schema:dump (SCHEMA_PATH)
│   ├── imports/          i file SQL da caricare: db:import, run_sql_file (IMPORTS_PATH)
│   └── exports/          i file SQL generati: db:export, --output (EXPORTS_PATH)
└── stubs/                facoltativa: i tuoi modelli per make:migration e make:seeder (STUBS_PATH)
```

## 3. Lo schema builder: il cosa e il come

| Pezzo | Dove | Che cosa fa | Sa di SQL? |
|---|---|---|---|
| `Schema` | `schema/schema.py` | il punto d'ingresso: apre il blocco `with`, sceglie il dialetto | no |
| `Table` | `schema/table.py` | raccoglie **cosa** vuoi fare alla tabella | no |
| `Column`, `ForeignKey`, `Expression` | `schema/column.py`, ... | le parti della `Table` | no |
| `Dialect` e sottoclassi | `schema/dialects/` | scrive ed esegue **l'SQL** di un database | sì, solo loro |

L'idea è separare il **cosa** dal **come**:

- *cosa*: "aggiungi una colonna `email`, stringa da 255, unica". È uguale per ogni database, e
  lo descrive la **`Table`**;
- *come*: `ALTER TABLE "users" ADD COLUMN "email" VARCHAR(255)` e
  `CREATE UNIQUE INDEX ...`. Cambia da database a database, e lo scrive il **`Dialect`**.

**La `Table` non è una classe base** e non ha sottoclassi: è una sola, per tutti i database. La
classe base è **`Dialect`**: `PostgresDialect` e `SQLiteDialect` sono sue sottoclassi, e
ciascuna traduce la stessa `Table` nel proprio SQL.

```
  with schema.create("users") as table:     ┌──────────────────────┐
      table.string("email").unique()        │        Table          │  una sola, uguale per tutti
                                            │ [operation, ...]      │
                                            └──────────┬───────────┘
                                                       │ alla chiusura del with
                                        ┌──────────────┴──────────────┐
                                        ▼                              ▼
                               ┌─────────────────┐            ┌─────────────────┐
                               │ PostgresDialect │            │  SQLiteDialect  │  sottoclassi di Dialect
                               └────────┬────────┘            └────────┬────────┘
                                        ▼                              ▼
                                 SQL di PostgreSQL               SQL di SQLite
```

## 4. Cosa fa la Table

La `Table` è un **elenco di operazioni**, nell'ordine in cui le scrivi. Ogni metodo aggiunge
un'`Operation` alla lista `table.operations`; i metodi delle colonne restituiscono la `Column`,
così le opzioni si scrivono a catena.

```python
from remige.modules.database import Table

table = Table("users", creating=True)      # quello che ricevi nel `with`
table.id()
table.string("email").unique()
table.boolean("attivo").default(True)
table.check("length(email) > 3", "email_lunga")
```

Dopo queste righe `table.operations` contiene questo, e **non è stato eseguito nulla**:

| `kind` | cosa porta |
|---|---|
| `"column"` | `Column(name="id", type="big_increments", auto_increment=True)` |
| `"column"` | `Column(name="email", type="string", params={"length": 255}, unique_index=True)` |
| `"column"` | `Column(name="attivo", type="boolean", default_value=True)` |
| `"check"` | `name="email_lunga"`, `expression="length(email) > 3"` |

Il tipo è **astratto**: `"string"`, `"boolean"`, `"big_increments"`. Non c'è scritto `VARCHAR`,
`BOOLEAN` o `IDENTITY`: quelle sono parole di un database, e le sceglie il dialetto.

Cosa fa la `Table`:

- **raccoglie** colonne, indici, chiavi, vincoli e modifiche, in ordine;
- **controlla subito** quello che può controllare senza database: una lunghezza 0, un `enum`
  senza valori, `drop()` dentro `create`, un indice su espressioni senza nome. Così l'errore
  arriva sulla riga sbagliata, prima di toccare il database;
- **calcola i nomi automatici** di indici e chiavi (`users_email_unique`), uguali su ogni database.

Cosa **non** fa: non scrive SQL, non legge il database, non sa quale database c'è sotto.

## 5. Cosa fa il Dialect

Il dialetto riceve la `Table` alla chiusura del `with` e fa tre cose:

1. **traduce i tipi**: ogni dialetto ha un dizionario `types`, da tipo astratto a tipo SQL;
2. **scrive l'SQL** di ogni operazione, con la sintassi del suo database;
3. **lo esegue**, nell'ordine giusto, sulla connessione.

### La classe base: `Dialect`

`schema/dialects/base.py` contiene quello che è **uguale per tutti** i database SQL:

| Metodo | Cosa fa |
|---|---|
| `create(table)` | la `CREATE TABLE` con colonne, chiave primaria, chiavi esterne e `CHECK`; poi indici e commenti |
| `alter(table)` | le modifiche di `schema.table(...)` in ordine, con `rename()` e `drop()` della tabella |
| `type_sql(column)` | il tipo SQL dal dizionario `types` (`"VARCHAR({length})"` → `VARCHAR(255)`) |
| `literal(value)` | un valore Python come letterale SQL (`'testo'`, `42`, `NULL`, una data) |
| `quote(name)` | un nome tra virgolette: `"users"` |
| `primary_sql`, `foreign_sql`, `check_sql`, `enum_check_sql` | i vincoli |
| `create_index(...)` | `CREATE [UNIQUE] INDEX ... [USING ...] (...) [WHERE ...]` |
| `drop`, `rename`, `drop_all_tables` | le tabelle intere |

E lascia alle sottoclassi quello che **cambia**:

| Da scrivere nella sottoclasse | Perché |
|---|---|
| `types` | ogni database ha i suoi tipi |
| `has_table`, `columns`, `tables` | ogni database ha il suo catalogo (`pg_tables`, `sqlite_master`, ...) |
| `column_sql(column)` | la definizione di una colonna (l'autoincremento, per esempio, è diverso ovunque) |
| `run_operations(table, operations)` | come si esegue ogni modifica (`ALTER TABLE`, o altro) |
| facoltativi: `comments`, `table_prefix`, `table_suffix`, `index_algorithm`, `boolean`, `binary`, `expression`, `created` | dove il database si comporta diversamente dalla base |

### Le sottoclassi: la stessa operazione, due SQL

Per `table.id()` la `Table` dice sempre `type="big_increments", auto_increment=True`. I due
dialetti scrivono:

```python
# PostgresDialect.types["big_increments"] == "BIGINT", e column_sql aggiunge l'identità:
'"id" BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY'

# SQLiteDialect.types["big_increments"] == "INTEGER" (SQLite vuole INTEGER per l'autoincremento):
'"id" INTEGER PRIMARY KEY AUTOINCREMENT'
```

Per le modifiche, `run_operations` di ogni dialetto chiama un metodo per tipo di operazione,
`_<kind>`: `_add`, `_change`, `_drop_column`, `_unique`, `_check`, ... Così si vede subito come
un database esegue ogni modifica:

```python
class PostgresDialect(Dialect):
    def run_operations(self, table, operations):
        for operation in operations:
            getattr(self, f"_{operation.kind}")(table, operation)   # "add" → self._add(...)

    def _add(self, table, operation):
        self._alter(table, f"ADD COLUMN {self.column_sql(operation.column)}")

    def _check(self, table, operation):
        self._alter(table, f"ADD {self.check_sql(operation)}")
```

`SQLiteDialect.run_operations` fa lo stesso, ma prima guarda se SQLite sa fare la modifica con
`ALTER TABLE`; se non sa, la passa al `TableRebuilder` (vedi [7](#7-la-cartella-di-sqlite)).

I tipi di operazione (`kind`) sono questi; un dialetto nuovo deve saperli eseguire tutti:

| `kind` | da | | `kind` | da |
|---|---|---|---|---|
| `add` | `table.string(...)` | | `drop_index` | `drop_index`, `drop_unique` |
| `change` | `table.string(...).change()` | | `rename_index` | `rename_index` |
| `drop_column` | `drop_column`, `drop_timestamps` | | `primary` / `drop_primary` | `primary`, `drop_primary` |
| `rename_column` | `rename_column` | | `foreign` / `drop_foreign` | `foreign`, `references`, `drop_foreign` |
| `unique` / `index` | `unique`, `index`, `spatial_index` | | `check` / `drop_check` | `check`, `drop_check` |
| `fulltext` | `fulltext` | | `rename_table` / `drop_table` | `rename`, `drop`: li gestisce `Dialect.alter` |

## 6. Un esempio dall'inizio alla fine

La migrazione:

```python
with self.schema.create("users") as table:
    table.id()
    table.string("email").unique()
    table.boolean("attivo").default(True)
```

**1. `Schema.create("users")`** crea una `Table("users", creating=True)` e te la dà nel `with`.

**2. Dentro il `with`** le tre righe aggiungono tre operazioni `"column"` alla `Table`. Nessuna query.

**3. Alla chiusura del `with`** lo `Schema` sceglie il dialetto dallo schema dell'URL
(`DATABASE_URL=postgresql://...` → `PostgresDialect`) e chiama `dialect.create(table)`.

**4. Il dialetto scrive ed esegue.** Su PostgreSQL:

```sql
CREATE TABLE "users" (
    "id" BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    "email" VARCHAR(255) NOT NULL,
    "attivo" BOOLEAN NOT NULL DEFAULT TRUE
)
CREATE UNIQUE INDEX "users_email_unique" ON "users" ("email")
```

Su SQLite, **dalla stessa `Table`**:

```sql
CREATE TABLE "users" (
    "id" INTEGER PRIMARY KEY AUTOINCREMENT,
    "email" VARCHAR(255) NOT NULL,
    "attivo" BOOLEAN NOT NULL DEFAULT 1
)
CREATE UNIQUE INDEX "users_email_unique" ON "users" ("email")
```

Le differenze (`IDENTITY` contro `AUTOINCREMENT`, `TRUE` contro `1`) sono tutte nei dialetti.

Una modifica, poi:

```python
with self.schema.table("users") as table:
    table.string("nome", 100).nullable()     # aggiunge una colonna
    table.string("email", 320).change()       # cambia il tipo di una colonna
```

PostgreSQL ha un comando per ogni modifica:

```sql
ALTER TABLE "users" ADD COLUMN "nome" VARCHAR(100)
ALTER TABLE "users" ALTER COLUMN "email" DROP IDENTITY IF EXISTS
ALTER TABLE "users" ALTER COLUMN "email" DROP DEFAULT
ALTER TABLE "users" ALTER COLUMN "email" TYPE VARCHAR(320) USING "email"::VARCHAR(320)
ALTER TABLE "users" ALTER COLUMN "email" SET NOT NULL
COMMENT ON COLUMN "users"."email" IS NULL
```

SQLite aggiunge la colonna con `ALTER TABLE`, ma non sa cambiarne il tipo: ricostruisce la
tabella, conservando dati e indici:

```sql
ALTER TABLE "users" ADD COLUMN "nome" VARCHAR(100)
CREATE TABLE "__remige_tmp_users" (
    "id" INTEGER PRIMARY KEY AUTOINCREMENT,
    "email" VARCHAR(320) NOT NULL,
    "attivo" BOOLEAN NOT NULL DEFAULT 1,
    "nome" VARCHAR(100)
)
INSERT INTO "__remige_tmp_users" ("id", "email", "attivo", "nome") SELECT "id", "email", "attivo", "nome" FROM "users"
DROP TABLE "users"
ALTER TABLE "__remige_tmp_users" RENAME TO "users"
CREATE UNIQUE INDEX "users_email_unique" ON "users" ("email")
```

Puoi vedere l'SQL di qualsiasi migrazione, senza eseguirla, con `remige migrate --pretend`.

## 7. La cartella di SQLite

Il dialetto deve solo **tradurre**. Ma SQLite non ha `ALTER COLUMN`, né comandi per aggiungere
chiavi o vincoli a una tabella esistente: per quelle modifiche la tabella va ricostruita,
partendo dal testo della sua `CREATE TABLE`. È un lavoro grande, che non è "tradurre", e quindi
sta in file suoi, accanto al dialetto, in `schema/dialects/sqlite/`:

| File | Cosa fa | Chi lo usa |
|---|---|---|
| `dialect.py` | `SQLiteDialect`: tipi, `column_sql`, un metodo per operazione, come gli altri dialetti; `schema:dump` (da `sqlite_master`); `foreign_keys_suspended()`, che sospende le chiavi esterne durante una migrazione e le controlla prima del commit | `Schema`, `Migrator`, `DataImporter` |
| `rebuild.py` | `TableRebuilder`: crea la tabella nuova, copia i dati, scambia le tabelle, ricrea indici e trigger, rimette il contatore. `TableText` è il testo della `CREATE TABLE`, cambiato **un pezzo alla volta** | `SQLiteDialect` |
| `parser.py` | legge il testo di una `CREATE TABLE` (com'è salvato in `sqlite_master`) e lo divide in colonne e vincoli, ricordando dove sta ogni pezzo | `TableText`, `SQLiteDialect` |

Così `sqlite/dialect.py` si legge come `postgres/dialect.py`. Quando un'operazione non si può fare
con `ALTER TABLE`, il dialetto scrive solo `TableRebuilder(self).rebuild(table, operazioni)`.

Si parte dal **testo originale**, e non si riscrive la tabella da capo, per non perdere quello
che non si legge altrove: vincoli `CHECK` scritti a mano, collation, colonne calcolate,
`STRICT`. La documentazione di SQLite indica proprio questo procedimento.

## 8. Aggiungere un database SQL

La guida passo per passo, con un esempio completo, è **[Aggiungere un database SQL](nuovo-database.md)**.
In breve:

| Passo | Dove (in Remige) | Cosa sblocca |
|---|---|---|
| 1. il driver | `database.py`: `Database.register_driver("miodb", connect, placeholder="%s")` | connessioni, transazioni, `db.insert/update/delete`, migrazioni con `db.execute` |
| 2. il dialetto | `schema/dialects/miodb/dialect.py`: `MioDbDialect(Dialect)`, in `Schema.dialects` | `self.schema`, `migrate:fresh`, `--pretend --output --dialect miodb`, `db:export --dialect miodb` |
| 3. la lettura | `schema/dialects/miodb/inspection.py`: `inspect()`, `abstract_type()` | `db:export` da MioDB, `schema:import`, `make:seeder --from-table` |
| 4. il dump | `dump_schema()`, `load_schema()` nel dialetto | `schema:dump` |
| 5. i test | `tests/modules/database/schema/dialects/miodb/`, `tests/integration/` | |

Nel tuo progetto, senza toccare Remige, driver e dialetto si registrano da un provider.

## 9. Gli stub: i modelli dei file generati

Uno **stub** è il **modello di un file che Remige crea per te**. Quando scrivi
`remige make:migration create_flights_table`, Remige non scrive il file riga per riga nel codice
Python: prende un modello, `migration.create.stub`, e ne sostituisce i segnaposto.

Il modello (`migrations/stubs/migration.create.stub`):

```python
"""Migrazione: {{ name }}."""

from remige.modules.database import Connection, Migration


class {{ class }}(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("{{ table }}") as table:
            table.id()
            table.timestamps()

    def down(self, db: Connection) -> None:
        with self.schema.table("{{ table }}") as table:
            table.drop_if_exists()
```

Il file creato, `database/migrations/2026_12_10_153000_create_flights_table.py`:

```python
"""Migrazione: create_flights_table."""

from remige.modules.database import Connection, Migration


class CreateFlightsTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("flights") as table:
            table.id()
            table.timestamps()

    def down(self, db: Connection) -> None:
        with self.schema.table("flights") as table:
            table.drop_if_exists()
```

L'estensione è `.stub` e non `.py` di proposito: non sono moduli Python (`{{ class }}` non è
Python valido), quindi né Python né ruff né mypy provano a leggerli.

### Quali stub ci sono

| Stub | Usato da | Quando |
|---|---|---|
| `migrations/stubs/migration.create.stub` | `make:migration` | il nome è `create_<tabella>_table` o `crea_tabella_<tabella>` |
| `migrations/stubs/migration.update.stub` | `make:migration` | il nome è `..._to_<tabella>_table`, `..._from_...`, `..._in_...` |
| `migrations/stubs/migration.stub` | `make:migration` | qualsiasi altro nome |
| `seeders/stubs/seeder.database.stub` | `make:seeder` | il nome è `DatabaseSeeder` |
| `seeders/stubs/seeder.stub` | `make:seeder` | qualsiasi altro nome |

Il nome segue lo schema `<cosa>.<variante>.stub`: `migration.create.stub` è la migrazione
"create", `migration.stub` quella senza variante.

### I segnaposto

| Segnaposto | Diventa | Esempio |
|---|---|---|
| `{{ name }}` | il nome della migrazione | `create_flights_table` |
| `{{ class }}` | il nome della classe | `CreateFlightsTable`, `UtentiSeeder` |
| `{{ table }}` | la tabella, capita dal nome | `flights` |

Gli spazi dentro le graffe non contano: `{{class}}` e `{{ class }}` sono uguali. I seeder hanno
solo `{{ class }}`.

### Usare i tuoi modelli

Se la tua squadra vuole che ogni nuova tabella abbia sempre `soft_deletes()`, o che ogni seeder
abbia un certo import, non serve cambiare Remige: crea nel progetto una cartella `stubs/` con un
file **dello stesso nome** del modello da sostituire. Quello del progetto ha la precedenza; per
gli altri resta quello incluso.

```
mio_progetto/
└── stubs/
    └── migration.create.stub
```

```python
"""Migrazione: {{ name }}."""

from remige.modules.database import Connection, Migration


class {{ class }}(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("{{ table }}") as table:
            table.id()
            table.timestamps_tz()
            table.soft_deletes()

    def down(self, db: Connection) -> None:
        with self.schema.table("{{ table }}") as table:
            table.drop_if_exists()
```

La cartella si cambia con l'impostazione `STUBS_PATH` (default `stubs`).

## 10. Dalla migrazione al database: il percorso completo

Cosa succede con `remige migrate`, file per file:

1. `commands/migrations.py`: `MigrateCommand` riceve il comando e chiede il `Migrator` al
   container.
2. `migrations/migrator.py`: il `Migrator` chiede al `MigrationRepository`
   (`migrations/migration.py`) quali migrazioni sono già nella tabella `migrations`, e trova
   quelle in sospeso in `database/migrations/`.
3. Per ogni migrazione apre una transazione; su SQLite sospende le chiavi esterne
   (`foreign_keys_suspended()` in `schema/dialects/sqlite/dialect.py`). Carica il file, crea la tua classe `Migration` e
   le dà `self.schema`, uno `Schema` sulla stessa connessione.
4. La tua `up()` apre i blocchi `with self.schema...`: lo `Schema` (`schema/schema.py`) crea la
   `Table` (`schema/table.py`), e tu la riempi.
5. Alla chiusura di ogni blocco lo `Schema` passa la `Table` al dialetto del database
   (`schema/dialects/postgres/dialect.py` o `schema/dialects/sqlite/dialect.py`), che scrive ed
   esegue l'SQL; SQLite, quando serve, ricostruisce la tabella (`schema/dialects/sqlite/rebuild.py`).
6. Finita `up()`, il `Migrator` controlla le chiavi esterne (SQLite), scrive la migrazione nella
   tabella `migrations` e fa il commit. Se qualcosa è fallito, rollback: il database torna
   com'era.

`remige migrate:rollback` fa lo stesso percorso al contrario: chiama `down()` delle migrazioni
dell'ultimo batch, dalla più recente, e le toglie dalla tabella `migrations` (vedi
[`up()` e `down()`](migrazioni.md#up-e-down-avanti-e-indietro)).

## 11. Il percorso inverso: dal database alla Table (import ed export)

Lo schema builder va da Python a SQL. `db:export`, `schema:import` e `make:seeder --from-table`
fanno il contrario: partono da tabelle che esistono già. I pezzi sono tre, e ognuno sta dove
dice la convenzione dei nomi.

```
il database                       schema/dialects/<db>/inspection.py
    │  Dialect.inspect("posts")     legge il catalogo (PRAGMA, pg_catalog)
    ▼
TableInfo                         schema/inspection.py
    │  com'è la tabella: tipi SQL veri, default come SQL, chiavi, indici, CHECK
    │  reflect(info, dialetto)      schema/reflect.py
    │  Dialect.abstract_type        riconosce i tipi: "character varying(80)" → string(80)
    ▼
Table                             schema/table.py (la stessa delle migrazioni)
    ├──► un altro Dialect.create   → CREATE TABLE per un altro database     (data/exporter.py)
    └──► MigrationGenerator        → codice Python di una migrazione       (migrations/generator.py)
```

- **`TableInfo`** descrive la tabella **com'è** (`VARCHAR(120)`, `'bozza'::character varying`);
  la `Table` descrive quello che si **vuole** (`string("email", 120)`, `default("bozza")`). Il
  passaggio da una all'altra è `reflect()`, uguale per tutti i database: le differenze stanno
  nei metodi del dialetto (`inspect`, `abstract_type`, `portable_expression`).
- **`data/exporter.py`** fa scrivere la `Table` a un dialetto qualsiasi su una connessione
  finta (`SqlRecorder`, in `data/script.py`), che registra le query invece di eseguirle: così
  l'SQL per PostgreSQL si scrive anche senza un PostgreSQL. Le righe diventano `INSERT` con
  `Dialect.literal()` del database di destinazione; dopo le righe, `after_data_sql()` riallinea
  i contatori.
- **`migrate --pretend --output`** usa lo stesso `SqlRecorder`: le migrazioni girano su una
  connessione che registra le query con i loro parametri, poi `inline()` scrive i parametri
  come letterali.
- **`data/importer.py`** divide il file in istruzioni (`split_statements`, che conosce
  stringhe, commenti, `$$` e trigger) e le esegue in una transazione.

Un esempio dal codice:

```python
schema = Schema(db, "sqlite")
info = schema.inspect("posts")
info.columns[1]            # ColumnInfo(name='user_id', sql_type='BIGINT', nullable=False, ...)
info.foreign_keys[0]       # ForeignKeyInfo(name='posts_user_id_foreign', columns=['user_id'],
                           #                on_table='users', on_columns=['id'], on_delete='cascade')
table = reflect(info, schema.dialect)
table.columns[1].type      # 'big_integer'

recorder = SqlRecorder()
PostgresDialect(recorder, SqlRecorder()).create(table)
recorder.queries           # ['CREATE TABLE "posts" (\n    "id" BIGINT GENERATED BY DEFAULT ...']
```

