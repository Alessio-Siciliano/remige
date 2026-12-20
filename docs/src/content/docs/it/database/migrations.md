---
title: "Migrazioni"
---

Le migrazioni sono le modifiche allo schema del database (nuove tabelle, colonne, indici)
scritte in file **versionati insieme al codice**. Ogni ambiente (il tuo computer, quello di un
collega, la produzione) arriva allo stesso schema con un solo comando: `remige migrate`.

Per riempire il database di dati iniziali o di prova ci sono i [seeder](seeding.md).

## In breve

```text
$ remige make:migration create_users_table     # crea il file
$ remige migrate                               # esegue le migrazioni nuove
$ remige migrate:status                        # cosa è stato eseguito
$ remige migrate:rollback                      # annulla l'ultimo gruppo
$ remige migrate --pretend                     # mostra l'SQL senza eseguirlo
$ remige migrate --pretend --output deploy.sql # ...o lo scrive in database/exports/deploy.sql
$ remige schema:import                         # una migrazione dalle tabelle che hai già
```

## 1. Dove stanno

Nella cartella `database/migrations/` del tuo progetto:

```text
my_project/
├── database/
│   ├── migrations/       # le modifiche allo schema
│   │   ├── 2026_12_10_090000_create_users_table.py
│   │   └── 2026_12_11_090000_add_email_to_users_table.py
│   ├── seeders/          # i dati iniziali (vedi Seeder)
│   └── schema/           # il file di `schema:dump` (facoltativo)
├── .env                  # DATABASE_URL=...
└── bootstrap/app.py      # la tua Application (facoltativa, vedi "Il comando remige")
```

Il nome del file inizia con **data e ora**: l'ordine alfabetico è l'ordine di esecuzione. La
cartella si cambia con l'impostazione `MIGRATIONS_PATH` o, per un solo comando, con `--path`.

Un progetto completo, dalla prima migrazione a un comando che usa la tabella, è in
[Il primo progetto](../getting-started/first-project.md).

## 2. Creare una migrazione

```text
$ remige make:migration create_users_table
Created: database/migrations/2026_12_10_153000_create_users_table.py
```

Dal nome capisce la tabella e precompila il file:

| Nome | Il file contiene |
|---|---|
| `create_users_table` | `schema.create("users")` in `up()`, `drop_if_exists()` in `down()` |
| `add_email_to_users_table`, `remove_x_from_users_table` | `schema.table("users")` in `up()` e `down()` |
| qualsiasi altro nome | un modello vuoto |

Il file è una classe con due metodi: `up()` applica la modifica, `down()` la annulla.

```python title="database/migrations/2026_12_11_090000_create_users_table.py"
from remige.modules.database import Connection, Migration


class CreateUsersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("users") as table:
            table.id()
            table.string("email").unique()
            table.string("name").nullable()
            table.timestamps()

    def down(self, db: Connection) -> None:
        with self.schema.table("users") as table:
            table.drop_if_exists()
```

`self.schema` è lo **schema builder** (vedi [sotto](#6-lo-schema-builder) e la
[guida completa](schema.md)): descrivi tabelle e
colonne in Python e lui scrive l'SQL giusto per il tuo database, SQLite o PostgreSQL. `db` è la
stessa `Connection` dei servizi (`execute`, `fetch_all`, ...): puoi sempre scrivere l'SQL a mano,
anche nella stessa migrazione.

### `up()` e `down()`: avanti e indietro

Una migrazione descrive **un passo** nella storia del database, in tutte e due le direzioni:

- **`up()`** porta il database **avanti** di un passo: crea la tabella, aggiunge la colonna,
  cambia il tipo. La esegue `remige migrate`, una volta sola per database: dopo, la migrazione
  è registrata nella tabella `migrations` e non viene più rieseguita.
- **`down()`** riporta il database **indietro** allo stato di prima di `up()`: è il suo
  contrario esatto. La esegue `remige migrate:rollback` (e `reset`, `refresh`), per annullare
  un deploy andato male o per rifare una migrazione mentre la stai scrivendo.

La regola è: **`up()` seguito da `down()` deve lasciare il database come l'ha trovato.** Per
questo `down()` fa le stesse cose di `up()`, al contrario e **in ordine inverso**:

| In `up()` | In `down()` |
|---|---|
| `schema.create("orders")` | `table.drop_if_exists()` su `orders` |
| `table.string("phone")` (aggiunge) | `table.drop_column("phone")` |
| `table.drop_column("fax")` | `table.string("fax").nullable()` (la rimette) |
| `table.rename_column("name", "full_name")` | `table.rename_column("full_name", "name")` |
| `table.string("bio", 500).change()` | `table.string("bio", 200).change()` (la definizione di prima) |
| `table.unique("email")` | `table.drop_unique(["email"])` |
| `table.foreign("team_id").references("teams")` | `table.drop_foreign(["team_id"])` |
| `table.rename("clients")` | `table.rename("customers")`, nel blocco della tabella col nuovo nome |

Un esempio con più passi: `down()` li annulla partendo dall'ultimo.

```python title="database/migrations/2026_12_11_090000_add_team_to_users_table.py"
class AddTeamToUsersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("teams") as table:               # 1. crea teams
            table.id()
            table.string("name")
        with self.schema.table("users") as table:                # 2. collega users a teams
            table.foreign_id("team_id").nullable().references("teams")

    def down(self, db: Connection) -> None:
        with self.schema.table("users") as table:                # annulla 2: prima il collegamento
            table.drop_foreign(["team_id"])
            table.drop_column("team_id")
        with self.schema.table("teams") as table:                # annulla 1: poi la tabella
            table.drop()
```

L'ordine conta: `teams` non si può eliminare finché `users.team_id` la riferisce.

Due cose da sapere:

- **`down()` non recupera i dati.** Se `up()` elimina una colonna, `down()` la ricrea vuota (per
  questo, di solito, nullable): i valori che conteneva sono persi. Prima di eliminare dati in
  produzione, fai un backup.
- **Una migrazione si può rendere irreversibile** quando tornare indietro non ha senso (per
  esempio una conversione di dati): in `down()` solleva un errore, e il rollback si fermerà lì
  con un messaggio chiaro.

  ```python
  from remige import MigrationError

  def down(self, db: Connection) -> None:
      raise MigrationError("This migration cannot be undone: restore from the backup.")
  ```

`db` è la connessione della migrazione: `up()` e `down()` la ricevono per scrivere SQL a mano
o modificare dati (`db.execute("UPDATE ...")`), nella stessa transazione delle modifiche allo
schema.

### Esempi

Le situazioni più comuni, una migrazione per ognuna. Il `down()` è sempre il contrario dell'`up()`.

**Una tabella con chiavi esterne, indici e vincoli.**

```python title="database/migrations/2026_12_11_090000_create_orders_table.py"
class CreateOrdersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("orders") as table:
            table.id()
            table.foreign_id("user_id").references("users").cascade_on_delete()
            table.string("code", 20).unique()
            table.enum("status", ["new", "paid", "shipped"]).default("new")
            table.decimal("total", 10, 2).default(0)
            table.text("notes").nullable()
            table.timestamps()
            table.index(["user_id", "status"])
            table.check("total >= 0", "orders_total_positive")

    def down(self, db: Connection) -> None:
        with self.schema.table("orders") as table:
            table.drop_if_exists()
```

**Una tabella "molti a molti"**, con la chiave primaria su due colonne.

```python title="database/migrations/2026_12_11_090000_create_role_user_table.py"
class CreateRoleUserTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("role_user") as table:
            table.foreign_id("role_id").references("roles").cascade_on_delete()
            table.foreign_id("user_id").references("users").cascade_on_delete()
            table.datetime("assigned_at").use_current()
            table.primary(["role_id", "user_id"])

    def down(self, db: Connection) -> None:
        with self.schema.table("role_user") as table:
            table.drop_if_exists()
```

**Aggiungere colonne a una tabella che ha già righe.** Una colonna nuova `NOT NULL` vuole un
default (le righe esistenti devono avere un valore), oppure `nullable()`.

```python title="database/migrations/2026_12_11_090000_add_phone_to_users_table.py"
class AddPhoneToUsersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.table("users") as table:
            table.string("phone", 30).nullable()
            table.boolean("newsletter").default(False)
            table.index("phone")

    def down(self, db: Connection) -> None:
        with self.schema.table("users") as table:
            table.drop_index(["phone"])
            table.drop_column("phone", "newsletter")
```

Senza il default, `table.boolean("newsletter")` ferma la migrazione, e non ne resta niente.
L'errore è lo stesso su SQLite e su PostgreSQL: nomina la colonna, e dice la causa tipica:

```text
$ remige migrate
2026-12-15 10:12:40,551 ERROR    remige: Command migrate failed: The migration '2026_03_01_000000_add_phone_to_users_table' (up) failed: Missing required value in users.newsletter. The rows already in the table need a value: give a new column a default(...) or nullable(); before making a column required with change(), fill in the rows where it's empty.
```

Un vincolo `UNIQUE` o una chiave primaria su valori ripetuti, e un `CHECK` che le righe
esistenti non rispettano, fermano la migrazione allo stesso modo, con il loro consiglio.

**Rinominare colonne e tabelle.**

```python title="database/migrations/2026_12_11_090000_rename_customers_to_clients.py"
class RenameCustomersToClients(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.table("customers") as table:
            table.rename_column("name", "full_name")
            table.rename("clients")

    def down(self, db: Connection) -> None:
        with self.schema.table("clients") as table:
            table.rename_column("full_name", "name")
            table.rename("customers")
```

**Cambiare il tipo di una colonna**, con `change()`: la nuova definizione sostituisce la
vecchia. `using()` dice come convertire i valori che ci sono.

```python title="database/migrations/2026_12_11_090000_change_price_on_products_table.py"
class ChangePriceOnProductsTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.table("products") as table:
            table.decimal("price", 10, 2).default(0).change().using("CAST(price AS NUMERIC)")

    def down(self, db: Connection) -> None:
        with self.schema.table("products") as table:
            table.string("price", 20).change()
```

**Aggiungere un valore a un `enum`**: si riscrive la colonna con tutti i valori.

```python title="database/migrations/2026_12_11_090000_add_archived_to_posts_status.py"
class AddArchivedToPostsStatus(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.table("posts") as table:
            table.enum("status", ["draft", "published", "archived"]).default("draft").change()

    def down(self, db: Connection) -> None:
        db.update("posts", {"status": "draft"}, {"status": "archived"})  # il valore sta per sparire
        with self.schema.table("posts") as table:
            table.enum("status", ["draft", "published"]).default("draft").change()
```

**Indici parziali e su espressioni**, per le ricerche più frequenti.

```python title="database/migrations/2026_12_11_090000_add_indexes_to_users_table.py"
from remige.modules.database import Connection, Expression, Migration


class AddIndexesToUsersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.table("users") as table:
            table.unique("email", where="deleted_at IS NULL")          # unica tra gli utenti attivi
            table.index(Expression("lower(name)"), "users_name_lower")  # WHERE lower(name) = ?

    def down(self, db: Connection) -> None:
        with self.schema.table("users") as table:
            table.drop_unique("users_email_unique")
            table.drop_index("users_name_lower")
```

**Spostare dati mentre cambia lo schema** (una colonna diventa due): schema e dati nella stessa
transazione, quindi o va tutto o non cambia nulla.

```python title="database/migrations/2026_12_11_090000_split_name_on_users_table.py"
class SplitNameOnUsersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.table("users") as table:
            table.string("last_name").nullable()
        for user in db.fetch_all("SELECT id, name FROM users"):
            name, _, last_name = user["name"].partition(" ")
            db.update("users", {"name": name, "last_name": last_name or None}, {"id": user["id"]})

    def down(self, db: Connection) -> None:
        db.execute("UPDATE users SET name = name || ' ' || last_name WHERE last_name IS NOT NULL")
        with self.schema.table("users") as table:
            table.drop_column("last_name")
```

**SQL scritto a mano**, per quello che lo schema builder non fa (viste, trigger, estensioni). Qui
l'SQL è di un database preciso: se l'applicazione gira su più database, si sceglie con
`self.schema.scheme`.

```python title="database/migrations/2026_12_11_090000_create_open_orders.py"
class CreateOpenOrders(Migration):
    def up(self, db: Connection) -> None:
        db.execute(
            "CREATE VIEW open_orders AS "
            "SELECT id, user_id, total FROM orders WHERE status <> 'shipped'"
        )
        if self.schema.scheme.startswith("postgres"):
            db.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    def down(self, db: Connection) -> None:
        db.execute("DROP VIEW open_orders")
```

## 3. Dati nelle migrazioni: la configurazione al primo avvio

Una domanda frequente: *l'applicazione appena installata deve avere già dei dati nel database
(impostazioni, ruoli, stati, un amministratore), caricati **una volta sola**. Dove li metto?*

In una **migrazione di dati**: una migrazione normale che, invece di (o oltre a) creare tabelle,
inserisce righe. È la scelta giusta perché:

- `remige migrate` la esegue **una volta sola per database**: dopo è registrata nella tabella
  `migrations` e non riparte più, nemmeno al deploy successivo;
- la esegui tu, quando vuoi (`remige migrate`, a mano o nello script di deploy): non c'è nulla
  che parta da solo all'avvio dell'applicazione;
- gira nella stessa transazione delle tabelle che riempie: non esiste un database con la tabella
  ma senza i dati;
- ogni ambiente (tu, i colleghi, la CI, la produzione) ha gli stessi dati, nello stesso ordine
  delle modifiche allo schema;
- ha il suo `down()`: `migrate:rollback` toglie i dati insieme alla tabella.

Per scrivere le righe ci sono `db.insert`, `db.update` e `db.delete`, che scrivono l'SQL con i
segnaposto giusti per il database (`?` su SQLite, `%s` su PostgreSQL), quindi la stessa
migrazione va bene ovunque:

```python
db.insert("table", {"column": "value"})                        # una riga
db.insert("table", [{"a": 1}, {"a": 2, "b": "x"}])             # più righe
db.update("table", {"column": "new"}, {"id": 3})               # SET ... WHERE id = 3
db.delete("table", {"key": ["a", "b"]})                        # WHERE key IN ('a', 'b')
db.delete("table", {"expires_at": None})                       # WHERE expires_at IS NULL
```

Restituiscono il numero di righe toccate. `update` e `delete` vogliono sempre una condizione:
un `where` vuoto è un errore, così non si svuota una tabella per sbaglio.

### Esempio: le impostazioni dell'applicazione

La tabella e i suoi valori iniziali nella stessa migrazione:

```python title="database/migrations/2026_12_11_090000_create_settings_table.py"
"""database/migrations/2026_12_10_090000_create_settings_table.py"""

from remige.modules.database import Connection, Migration


class CreateSettingsTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("settings") as table:
            table.string("name", 100).primary()
            table.text("value").nullable()
            table.string("description").nullable()
        db.insert(
            "settings",
            [
                {"name": "site.name", "value": "My shop"},
                {"name": "site.language", "value": "en"},
                {"name": "orders.vat", "value": "22", "description": "percentage"},
                {"name": "email.sender", "value": "noreply@example.com"},
            ],
        )

    def down(self, db: Connection) -> None:
        with self.schema.table("settings") as table:
            table.drop_if_exists()
```

```text
$ remige migrate
Migrated: 2026_12_10_090000_create_settings_table
$ remige migrate
Nothing to migrate.                      # la seconda volta non carica più nulla
```

### Esempio: cambiare la configurazione dopo

Mesi dopo l'IVA cambia, e serve un'impostazione nuova. Non si modifica la migrazione di prima
(è già stata eseguita ovunque): se ne scrive **un'altra**.

```python title="database/migrations/2026_12_11_090000_update_vat_setting.py"
class UpdateVatSetting(Migration):
    def up(self, db: Connection) -> None:
        db.update("settings", {"value": "24"}, {"name": "orders.vat"})
        db.insert("settings", {"name": "orders.free_shipping", "value": "50"})

    def down(self, db: Connection) -> None:
        db.delete("settings", {"name": "orders.free_shipping"})
        db.update("settings", {"value": "22"}, {"name": "orders.vat"})
```

### Esempio: dati con id fissi

Ruoli o stati che il codice riferisce per id: li scrivi con il loro id, poi riallinei il
contatore con `self.schema.sync_auto_increment(...)`. Su PostgreSQL il contatore non sa degli id
scritti a mano, e il prossimo `INSERT` senza id ripartirebbe da 1; su SQLite non serve e non fa
nulla.

```python title="database/migrations/2026_12_11_090000_create_roles_table.py"
class CreateRolesTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("roles") as table:
            table.id()
            table.string("name", 50).unique()
            table.json("permissions")
        db.insert(
            "roles",
            [
                {"id": 1, "name": "admin", "permissions": '["*"]'},
                {"id": 2, "name": "editor", "permissions": '["articles.*"]'},
                {"id": 3, "name": "reader", "permissions": '["articles.read"]'},
            ],
        )
        self.schema.sync_auto_increment("roles")

    def down(self, db: Connection) -> None:
        with self.schema.table("roles") as table:
            table.drop_if_exists()
```

### Esempio: dati presi dalla configurazione

Valori diversi per ogni installazione (l'email dell'amministratore) si leggono dalle impostazioni
nel momento in cui la migrazione gira. `resolve` dà i servizi dell'applicazione, come altrove:

```python title="database/migrations/2026_12_11_090000_create_admin.py"
from remige import Config, resolve


class CreateAdmin(Migration):
    def up(self, db: Connection) -> None:
        config = resolve(Config)
        db.insert(
            "users",
            {
                "email": config.get_str("ADMIN_EMAIL", "admin@example.com"),
                "name": "Administrator",
                "role_id": 1,
            },
        )

    def down(self, db: Connection) -> None:
        db.delete("users", {"role_id": 1, "name": "Administrator"})
```

### Esempio: tanti dati da un file SQL

Per dati che hai già in SQL (i comuni italiani, un listino), il file sta accanto alle migrazioni e
la migrazione lo esegue, istruzione per istruzione:

```python title="database/migrations/2026_12_11_090000_load_municipalities.py"
from pathlib import Path

from remige.modules.database.data import split_statements


class LoadMunicipalities(Migration):
    def up(self, db: Connection) -> None:
        sql = (Path(__file__).parent / "data" / "municipalities.sql").read_text(encoding="utf-8")
        for statement in split_statements(sql):
            db.execute(statement)

    def down(self, db: Connection) -> None:
        db.execute("DELETE FROM municipalities")
```

Il file si prepara da un database che ha già quei dati:
`remige db:export ./database/migrations/data/municipalities.sql --data-only --table municipalities` (vedi
[Import ed export in SQL](import-export.md)).

### Migrazione di dati o seeder?

| | Migrazione di dati | [Seeder](seeding.md) |
|---|---|---|
| Quante volte | una volta per database, garantito | ogni volta che lanci `db:seed` |
| Chi la esegue | `remige migrate`, in ogni ambiente | tu, quando vuoi |
| Per | dati **che servono** all'applicazione (configurazione, ruoli, stati) | dati di **prova** o di sviluppo, demo |
| In produzione | sì | di solito no |
| Si annulla | con `migrate:rollback` | no (si rifà con `migrate:fresh --seed`) |

## 4. Eseguirle e annullarle

| Comando | Cosa fa |
|---|---|
| `remige migrate` | esegue le migrazioni in sospeso, tutte in un nuovo **batch** |
| `remige migrate --step` | come sopra, ma ogni migrazione nel suo batch |
| `remige migrate --pretend` | mostra l'SQL che eseguirebbe, senza eseguirlo |
| `remige migrate --pretend --output FILE` | scrive quell'SQL in un file, pronto da eseguire |
| `remige migrate --pretend [--output FILE] --dialect postgresql` | l'SQL di **tutte** le migrazioni per un altro database, sullo schermo o in un file |
| `remige migrate --seed` | dopo le migrazioni esegue i [seeder](seeding.md) |
| `remige migrate:status` | elenca le migrazioni: eseguite (con il batch) o in sospeso |
| `remige migrate:rollback` | annulla l'ultimo batch, dalla migrazione più recente |
| `remige migrate:rollback --step 3` | annulla le ultime 3 migrazioni, di qualunque batch |
| `remige migrate:rollback --pretend [--output FILE]` | mostra (o scrive in un file) l'SQL dei `down()` |
| `remige migrate:reset` | annulla tutte le migrazioni |
| `remige migrate:refresh [--step N] [--seed]` | annulla (tutte o le ultime N) e riesegue |
| `remige migrate:fresh [--seed]` | **elimina tutte le tabelle** e riesegue tutto, senza usare i `down()` |
| `remige schema:dump [--prune]` | salva lo schema in un file SQL (vedi [sotto](#7-lo-schema-in-un-file-schemadump)) |
| `remige schema:import [--table T] [--file F]` | scrive una migrazione dalle tabelle che esistono già (vedi [sotto](#8-da-un-database-esistente-schemaimport)) |
| `remige make:migration name` | crea il file di una nuova migrazione |

Opzioni comuni:

- `--path folder`: usa un'altra cartella al posto di `MIGRATIONS_PATH`;
- `--force`: in produzione non chiede conferma (vedi sotto).

Ogni opzione, con tutte le combinazioni ammesse e quelle rifiutate: [Comandi](../modules/console.md#comandi-inclusi).

### Cos'è un batch

Tutte le migrazioni eseguite da uno stesso `migrate` formano un **batch**. `migrate:rollback`
annulla l'ultimo batch intero: se l'ultimo deploy ha portato tre migrazioni, un rollback le
annulla tutte e tre. Le migrazioni eseguite sono registrate nella tabella `migrations`
(impostazione `MIGRATIONS_TABLE`), con il nome e il batch.

```text
$ remige migrate:status
batch 1      2026_12_10_090000_create_users_table
batch 2      2026_12_11_090000_add_email_to_users_table
pending      2026_12_12_090000_create_orders_table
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
  ALTER TABLE "users" ADD COLUMN "email" VARCHAR(255)
```

- **SQLite**: le migrazioni girano davvero, ma su una **copia in memoria dello schema**, senza
  i dati. L'SQL mostrato è esattamente quello che verrebbe eseguito, anche quando lo schema
  builder ricostruisce una tabella, e le migrazioni in sospeso si vedono l'una con l'altra (la
  seconda trova la tabella creata dalla prima). Il database vero non viene toccato.
- **Gli altri database**: le migrazioni ricevono una connessione finta che registra le query.
  Lo schema builder legge la struttura attuale dal database vero (senza modificarlo).

In entrambi i casi le letture di dati (`fetch_all`, `fetch_one`, ...) danno risultati vuoti,
quindi una migrazione che decide cosa fare in base ai dati può mostrare query diverse da quelle
reali.

### L'SQL in un file: `--output`

Con `--output` l'SQL finisce in un file **pronto da eseguire** (con `psql`, `sqlite3` o
`remige db:import`): i parametri al loro posto, una transazione, e le righe che registrano le
migrazioni nella tabella `migrations`. Con `--dialect` è l'SQL di un altro database, con tutte le
migrazioni: lo script d'installazione per PostgreSQL scritto mentre sviluppi su SQLite.

```text
$ remige migrate --pretend --output deploy.sql
$ remige migrate --pretend --output install.sql --dialect postgresql
$ remige migrate:rollback --pretend --output rollback.sql
```

Esempi e dettagli in [Import ed export in SQL](import-export.md#4-migrate---pretend---output-le-migrazioni-in-sql).

### In produzione

Con `APP_ENV=production`, i comandi che modificano il database (`migrate`, `rollback`, `reset`,
`refresh`, `fresh`, e `db:seed`) chiedono conferma. Senza un terminale (un deploy automatico)
rifiutano: serve `--force`. `--pretend`, `migrate:status` e `schema:dump` non modificano il
database e non chiedono nulla.

```text
$ remige migrate --force
```

## 5. Il comando `remige`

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

### Le funzioni

| Funzione | Async | Cosa fa |
|---|---|---|
| `Migration.up(db)` | — | la scrivi tu: applica la modifica, sulla connessione `db` ([dettagli](#up-e-down-avanti-e-indietro)) |
| `Migration.down(db)` | — | la scrivi tu: annulla quello che ha fatto `up()`; senza, il rollback si ferma con un errore |
| `Migration.schema` | — | lo [schema builder](schema.md#le-funzioni) sulla stessa connessione di `db`; solo mentre il `Migrator` esegue la migrazione, altrimenti `MigrationError` |
| `Migrator(db, config, database)` | — | esegue, annulla ed elenca le migrazioni; lo chiedi al container, come sopra |
| `Migrator.migrate(step=False)` | — | esegue le migrazioni in sospeso in un nuovo batch e ne restituisce i nomi, come `remige migrate`; `step=True`: un batch per migrazione. Su un database vuoto carica prima il file di `schema:dump` |
| `Migrator.rollback(steps=None)` | — | annulla l'ultimo batch, o le ultime `steps` migrazioni, dalla più recente, e ne restituisce i nomi |
| `Migrator.reset()` | — | annulla tutte le migrazioni eseguite |
| `Migrator.refresh(steps=None)` | — | le annulla (tutte, o le ultime `steps`) e le riesegue; restituisce `(annullate, eseguite)` |
| `Migrator.fresh()` | — | elimina **tutte le tabelle** e riesegue le migrazioni, senza `down()`; restituisce `(tabelle eliminate, migrazioni eseguite)` |
| `Migrator.status()` | — | tutte le migrazioni, come `MigrationStatus` (`name`, `batch`, `ran`), come `migrate:status` |
| `Migrator.pending()` | — | i nomi delle migrazioni non ancora eseguite, in ordine |
| `Migrator.ran()` | — | le migrazioni eseguite: `{nome: batch}`; non scrive nulla sul database |
| `Migrator.files()` | — | i file delle migrazioni nella cartella, nell'ordine in cui girano: `{nome: percorso}` |
| `Migrator.dump(prune=False)` | — | salva lo schema in `Migrator.schema_file`, come `schema:dump`; `prune=True` cancella le migrazioni eseguite. Restituisce `(file, migrazioni cancellate)` |
| `Migrator.make(name, now=None)` | — | crea il file di una nuova migrazione, come `make:migration`, e ne restituisce il percorso |

Le funzioni di `--pretend`, `--output` e `schema:import` (`pretend_migrate`, `migrate_script`,
`generate`, ...) sono in [Import ed export in SQL](import-export.md).

## 6. Lo schema builder

Ogni migrazione ha `self.schema`: con lui descrivi tabelle, colonne, indici e vincoli in Python,
e lo schema builder scrive l'SQL del database configurato. La **stessa migrazione** funziona su
SQLite (in sviluppo, nei test) e su PostgreSQL (in produzione).

```python title="database/migrations/2026_12_11_090000_create_orders_table.py"
class CreateOrdersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("orders") as table:
            table.id()
            table.foreign_id("user_id").references("users").cascade_on_delete()
            table.string("code", 20).unique()
            table.decimal("total", 10, 2).default(0)
            table.timestamps()

    def down(self, db: Connection) -> None:
        with self.schema.table("orders") as table:
            table.drop_if_exists()
```

Ogni modifica sta in un blocco `with`: `schema.create(...)` crea una tabella, `schema.table(...)`
la modifica (`change()`, `drop_column`, indici, chiavi, `rename()`, `drop()`). L'SQL parte alla
chiusura del blocco, nella transazione della migrazione.

La guida completa (tutti i tipi e le opzioni, indici parziali e full-text, vincoli `CHECK`,
`change()`, come funziona su SQLite e PostgreSQL, cosa scrivere a mano) è in
**[Schema builder](schema.md)**.

## 7. Lo schema in un file: `schema:dump`

Dopo mesi di sviluppo le migrazioni possono essere centinaia, e un database nuovo (un collega,
la CI, i test) deve rieseguirle tutte. `schema:dump` salva lo **schema attuale** in un file SQL,
con l'elenco delle migrazioni già eseguite:

```text
$ remige schema:dump
Schema saved: database/schema/sqlite-schema.sql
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

## 8. Da un database esistente: `schema:import`

Su un progetto che non aveva le migrazioni, `schema:import` legge le tabelle e scrive la
migrazione che le crea, con lo schema builder. Le tabelle ci sono già, quindi la registra come
eseguita: da lì in avanti si prosegue con migrazioni normali.

```text
$ remige schema:import --name create_initial_tables
Created: database/migrations/2026_12_10_164333_create_initial_tables.py (tables: teams, users, posts)
Recorded as already run: the tables are already there.
$ remige schema:import --table users --name create_users_table      # solo alcune tabelle
$ remige schema:import --file legacy.sql                            # da un file SQL
```

Esempio del file generato e di cosa riconosce in [Import ed export in SQL](import-export.md#5-schemaimport-dallsql-alle-migrazioni).

## 9. Regole d'oro

- **Non modificare una migrazione già eseguita** altrove: scrivine una nuova che corregga.
  `migrate` non la rieseguirebbe, e i database dei colleghi resterebbero diversi dal tuo.
- Scrivi sempre il `down()`: è quello che permette `rollback` e `refresh`.
- Una migrazione, una modifica: è più facile annullarla.
- I dati che servono all'applicazione vanno in una migrazione di dati; quelli di prova nei seeder.
- `migrate:fresh` cancella **tutti i dati**: è pensato per lo sviluppo.

## Impostazioni

| Impostazione | Default | |
|---|---|---|
| `DATABASE_URL` | `sqlite:///database.sqlite3` | il database su cui lavorano |
| `MIGRATIONS_PATH` | `database/migrations` | la cartella dei file |
| `MIGRATIONS_TABLE` | `migrations` | la tabella che registra le migrazioni eseguite |
| `SCHEMA_PATH` | `database/schema` | la cartella del file di `schema:dump` |
| `SEEDERS_PATH` | `database/seeders` | la cartella dei [seeder](seeding.md), per `--seed` |
| `EXPORTS_PATH` | `database/exports` | dove scrive `--output` ([dettagli](import-export.md#le-cartelle-databaseimports-e-databaseexports)) |
| `IMPORTS_PATH` | `database/imports` | da dove legge `schema:import --file` |
| `STUBS_PATH` | `stubs` | i modelli propri per `make:migration`/`make:seeder` ([dettagli](../under-the-hood/database-internals.md#9-gli-stub-i-modelli-dei-file-generati)) |
| `APP_ENV` | `local` | con `production`, i comandi chiedono conferma |
