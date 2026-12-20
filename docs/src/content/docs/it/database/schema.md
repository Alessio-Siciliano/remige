---
title: "Schema builder"
---

Lo schema builder descrive tabelle, colonne, indici e vincoli in Python e scrive l'SQL del
database configurato. La **stessa migrazione** funziona su SQLite (in sviluppo e nei test) e su
PostgreSQL (in produzione).

```python title="database/migrations/2026_12_11_090000_create_orders_table.py"
from remige.modules.database import Connection, Migration


class CreateOrdersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("orders") as table:
            table.id()
            table.foreign_id("user_id").references("users").cascade_on_delete()
            table.string("code", 20).unique()
            table.enum("status", ["draft", "paid", "shipped"]).default("draft")
            table.decimal("total", 10, 2).default(0)
            table.json("details").nullable()
            table.timestamps()
            table.check("total >= 0")

    def down(self, db: Connection) -> None:
        with self.schema.table("orders") as table:
            table.drop_if_exists()
```

## In breve

- `with self.schema.create("t") as table:` crea una tabella; `with self.schema.table("t") as table:`
  la modifica, la rinomina o la elimina. **Ogni modifica sta dentro un `with`.**
- L'SQL parte **alla chiusura del blocco**: se dentro il blocco c'è un errore Python, non viene
  eseguito nulla. Le modifiche avvengono nell'ordine in cui le scrivi.
- Nelle migrazioni lo schema builder è `self.schema`, e tutto avviene nella transazione della
  migrazione: se qualcosa fallisce, il database torna com'era.
- Per vedere l'SQL senza eseguirlo: `remige migrate --pretend`.
- Versioni minime: **SQLite 3.35** e **PostgreSQL 17**.

## Le funzioni

| Funzione | Async | Cosa fa |
|---|---|---|
| `Schema(db, scheme, reader=None)` | — | lo schema builder su una connessione; `scheme` è lo schema dell'URL (`"sqlite"`, `"postgresql"`), `reader` la connessione da cui legge la struttura (di default `db`). Nelle migrazioni è `self.schema`, altrove lo chiedi nel costruttore ([11](#11-fuori-dalle-migrazioni-seeder-e-codice)) |
| `Schema.register_dialect(scheme, dialect)` | — | registra il `Dialect` di un altro database ([16](#16-un-altro-database)) |
| `schema.create(table)` | — | il blocco `with` che crea una tabella; l'SQL parte alla chiusura del blocco |
| `schema.table(table)` | — | il blocco `with` che modifica, rinomina o elimina una tabella esistente |
| `schema.has_table(table)` | — | `True` se la tabella esiste |
| `schema.has_column(table, column)` | — | `True` se la colonna esiste |
| `schema.columns(table)` | — | i nomi delle colonne, in ordine; una lista vuota se la tabella non esiste |
| `schema.tables()` | — | i nomi delle tabelle, in ordine alfabetico (su PostgreSQL quelle dello schema corrente) |
| `schema.inspect(table)` | — | la struttura completa: un `TableInfo` con colonne (tipo, `NULL`, default, ...), chiave primaria, indici, chiavi esterne, `CHECK` |
| `TableInfo.column(name)` | — | una colonna del `TableInfo`: `name`, `sql_type`, `nullable`, `default`, ... |
| `schema.sync_auto_increment(*tables, column="id")` | — | dopo righe inserite con il loro id, fa ripartire il contatore dopo il più alto (PostgreSQL; su SQLite non fa nulla). Non legge il database, quindi funziona anche con `--pretend` |
| `schema.drop_all_tables()` | — | elimina tutte le tabelle (su SQLite anche le viste, su PostgreSQL con `CASCADE`) e ne restituisce i nomi; lo usa `migrate:fresh` |
| `table.if_not_exists()`, `table.temporary()`, `table.strict()`, `table.without_rowid()`, `table.unlogged()` | — | le opzioni della tabella, solo in `schema.create` ([1](#1-creare-una-tabella)) |
| `table.comment(text)` | — | un commento sulla tabella (PostgreSQL; SQLite lo ignora) |
| `table.id(name="id")`, `table.increments(name)`, `table.big_increments(name)` | — | una chiave primaria autoincrementale: `BIGINT` per `id` e `big_increments`, `INTEGER` per `increments` |
| `table.integer(name)`, `table.big_integer(name)`, `table.small_integer(name)`, `table.tiny_integer(name)` | — | una colonna intera, delle quattro dimensioni ([2](#2-i-tipi-di-colonna)) |
| `table.foreign_id(name)` | — | una colonna `BIGINT` per una chiave esterna verso un `id`: aggiungi `.references("tabella")` |
| `table.boolean(name)` | — | vero/falso |
| `table.string(name, length=255)`, `table.char(name, length=255)` | — | testo di al massimo (`VARCHAR`) o esattamente (`CHAR`) `length` caratteri |
| `table.text(name)`, `table.medium_text(name)`, `table.long_text(name)` | — | testo di qualsiasi lunghezza |
| `table.enum(name, values)` | — | uno dei `values`: una stringa con un vincolo `CHECK` chiamato `<table>_<column>_check` |
| `table.decimal(name, precision=8, scale=2)` | — | un numero decimale esatto: `precision` cifre in tutto, `scale` dopo la virgola |
| `table.float(name)` | — | un numero in virgola mobile a doppia precisione |
| `table.date(name)`, `table.time(name, precision=None)`, `table.datetime(name, precision=None)`, `table.datetime_tz(name, precision=None)`, `table.year(name)` | — | date e orari; `datetime_tz` ha il fuso orario; `precision` sono le cifre delle frazioni di secondo, da 0 a 6 |
| `table.json(name)`, `table.uuid(name)`, `table.binary(name)`, `table.ip_address(name)`, `table.mac_address(name)` | — | un documento JSON, un UUID, dati binari, un indirizzo IP, un indirizzo MAC |
| `table.custom(name, sql_type)` | — | una colonna di qualsiasi tipo del database, scritto così com'è |
| `table.timestamps()`, `table.timestamps_tz()` | — | `created_at` e `updated_at`, `nullable`; `timestamps_tz` con il fuso orario |
| `table.soft_deletes(name="deleted_at")` | — | la data di eliminazione "morbida": un `datetime` `nullable` |
| `Column.nullable(value=True)` | — | la colonna accetta `NULL` (di default le colonne sono `NOT NULL`) |
| `Column.default(value)` | — | il default: un valore Python (`0`, `"draft"`, `True`, `None`, una data, un dict per JSON, dei `bytes`, un `Enum`) o un'espressione del database con `Expression("...")` |
| `Column.use_current()` | — | default all'istante corrente (`CURRENT_TIMESTAMP`) |
| `Column.unique(name=None)` | — | un indice `UNIQUE` sulla colonna (nome: `<table>_<column>_unique`) |
| `Column.index(name=None)` | — | un indice sulla colonna (nome: `<table>_<column>_index`) |
| `Column.primary()` | — | la colonna è la chiave primaria |
| `Column.collation(name)` | — | la collation, es. `"NOCASE"` (SQLite) o `"C"` (PostgreSQL) |
| `Column.comment(text)` | — | un commento sulla colonna (PostgreSQL; SQLite lo ignora) |
| `Column.stored_as(expression)` | — | una colonna calcolata e salvata su disco, es. `stored_as("price * quantity")` |
| `Column.virtual_as(expression)` | — | una colonna calcolata a ogni lettura (SQLite; PostgreSQL dalla 18) |
| `Column.starting_value(value)` | — | per `id()`/`increments()`: il primo valore del contatore; sulle altre colonne `MigrationError` |
| `Column.change()` | — | modifica una colonna esistente invece di aggiungerla, solo in `schema.table` ([8](#8-cambiare-una-colonna-change)) |
| `Column.using(expression)` | — | con `change()`: come convertire i valori esistenti |
| `Column.references(table, column="id", name=None)` | — | una chiave esterna verso `table.column`, chiamata `name`; restituisce la `ForeignKey`, perciò va scritta **per ultima** ([5](#5-chiavi-primarie-ed-esterne)) |
| `table.index(columns, name=None, where=None, algorithm=None)` | — | un indice su colonne o `Expression`; `where` per un indice parziale, `algorithm` il metodo (PostgreSQL) ([4](#4-indici)) |
| `table.unique(columns, name=None, where=None, algorithm=None)` | — | come `index`, un indice `UNIQUE` |
| `table.fulltext(columns, name=None, language="simple")` | — | un indice per la ricerca full-text (PostgreSQL; su SQLite dà errore) |
| `table.spatial_index(columns, name=None)` | — | un indice spaziale (PostgreSQL `USING gist`) |
| `table.drop_index(index)`, `table.drop_unique(index)` | — | elimina un indice: per nome, o per colonne (una lista) se ha il nome automatico |
| `table.rename_index(old, new)` | — | rinomina un indice |
| `table.primary(columns, name=None)` | — | la chiave primaria, anche su più colonne (nome di default `<table>_pkey`) |
| `table.drop_primary(name=None)` | — | elimina la chiave primaria |
| `table.foreign(columns, name=None)` | — | una chiave esterna, anche su più colonne (nome di default `<table>_<columns>_foreign`); restituisce la `ForeignKey` |
| `table.drop_foreign(key)` | — | elimina una chiave esterna: per nome (una stringa) o per colonne (una lista) |
| `ForeignKey.references(table, columns="id")` | — | la tabella e le colonne a cui punta |
| `ForeignKey.on_delete(action)`, `ForeignKey.on_update(action)` | — | cosa succede quando la riga a cui punta viene eliminata o la sua chiave cambia: `"cascade"`, `"set null"`, `"set default"`, `"restrict"`, `"no action"` |
| `ForeignKey.cascade_on_delete()`, `ForeignKey.null_on_delete()`, `ForeignKey.restrict_on_delete()` | — | scorciatoie per `on_delete("cascade")`, `"set null"` e `"restrict"` |
| `table.check(expression, name=None)` | — | un vincolo `CHECK` (nome di default `<table>_check_<n>`) ([6](#6-vincoli-check)) |
| `table.drop_check(name)` | — | elimina un vincolo `CHECK` per nome |
| `table.rename_column(old, new)` | — | rinomina una colonna |
| `table.drop_column(*names)` | — | elimina colonne, con gli indici e i vincoli che le usano |
| `table.drop_timestamps()` | — | elimina `created_at` e `updated_at` |
| `table.rename(new)` | — | rinomina la tabella; le modifiche scritte dopo valgono per il nuovo nome ([9](#9-rinominare-ed-eliminare-tabelle)) |
| `table.drop()`, `table.drop_if_exists()` | — | elimina la tabella (`drop_if_exists`: solo se esiste); va scritto per ultimo nel blocco |
| `Expression(sql)` | — | SQL scritto così com'è, per default e colonne degli indici. **Mai** costruirlo con dati che arrivano dagli utenti |
| `foreign_keys_suspended(db)` | — | da `remige.modules.database.schema.dialects.sqlite`: su SQLite sospende le chiavi esterne in un `with`; chiama la funzione che ti dà prima del commit, per fallire se ci sono riferimenti rotti ([11](#11-fuori-dalle-migrazioni-seeder-e-codice)) |

`table` è quello che ricevi nel `with`; `Column` è quello che restituisce un metodo di tipo,
`ForeignKey` quello che restituiscono `references` e `foreign`.

## 1. Creare una tabella

```python
with self.schema.create("sessions") as table:
    table.string("id", 64).primary()
    table.foreign_id("user_id").nullable().references("users").null_on_delete()
    table.text("data")
    table.datetime_tz("expires_at").index()
```

Le **opzioni della tabella** si scrivono nel blocco, in qualsiasi punto:

| Metodo | Cosa fa | SQLite | PostgreSQL |
|---|---|---|---|
| `if_not_exists()` | crea la tabella solo se non c'è; se c'è già, non fa nulla (nemmeno indici e commenti) | sì | sì |
| `temporary()` | tabella temporanea, sparisce alla chiusura della connessione | sì | sì |
| `strict()` | tabella `STRICT`: rifiuta i valori del tipo sbagliato | sì | ignorata |
| `without_rowid()` | tabella `WITHOUT ROWID` (serve una chiave primaria) | sì | ignorata |
| `unlogged()` | tabella `UNLOGGED`: più veloce, ma si svuota dopo un crash | ignorata | sì |
| `comment(text)` | commento sulla tabella | ignorato | sì |

Le opzioni che un database non ha sono ignorate: così la stessa migrazione gira su entrambi.

Su una tabella `STRICT` SQLite accetta solo i tipi `INTEGER`, `REAL`, `TEXT`, `BLOB` e `ANY`:
lo schema builder usa il tipo equivalente (`string` diventa `TEXT`, `boolean` `INTEGER`,
`decimal` e le date `ANY`), anche quando in seguito aggiungi o cambi colonne.

## 2. I tipi di colonna

| Metodo | SQLite | PostgreSQL |
|---|---|---|
| `id(name="id")` | `INTEGER PRIMARY KEY AUTOINCREMENT` | `BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY` |
| `increments(name)` | `INTEGER PRIMARY KEY AUTOINCREMENT` | `INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY` |
| `big_increments(name)` | come `id` | come `id` |
| `integer(name)` | `INTEGER` | `INTEGER` |
| `big_integer(name)` | `BIGINT` | `BIGINT` |
| `small_integer(name)` | `SMALLINT` | `SMALLINT` |
| `tiny_integer(name)` | `TINYINT` | `SMALLINT` |
| `foreign_id(name)` | `BIGINT` | `BIGINT` |
| `boolean(name)` | `BOOLEAN` (0/1) | `BOOLEAN` |
| `string(name, length=255)` | `VARCHAR(length)` | `VARCHAR(length)` |
| `char(name, length=255)` | `CHAR(length)` | `CHAR(length)` |
| `text(name)`, `medium_text(name)`, `long_text(name)` | `TEXT` | `TEXT` |
| `enum(name, values)` | `VARCHAR(255)` + `CHECK (... IN (...))` | `VARCHAR(255)` + `CHECK (... IN (...))` |
| `decimal(name, precision=8, scale=2)` | `NUMERIC(precision, scale)` | `NUMERIC(precision, scale)` |
| `float(name)` | `REAL` | `DOUBLE PRECISION` |
| `date(name)` | `DATE` | `DATE` |
| `time(name, precision=None)` | `TIME` | `TIME(precision)` |
| `datetime(name, precision=None)` | `DATETIME` | `TIMESTAMP(precision)` |
| `datetime_tz(name, precision=None)` | `DATETIME` | `TIMESTAMPTZ(precision)` |
| `year(name)` | `INTEGER` | `INTEGER` |
| `json(name)` | `TEXT` | `JSONB` |
| `uuid(name)` | `CHAR(36)` | `UUID` |
| `binary(name)` | `BLOB` | `BYTEA` |
| `ip_address(name)` | `VARCHAR(45)` | `INET` |
| `mac_address(name)` | `VARCHAR(17)` | `MACADDR` |
| `custom(name, sql_type)` | `sql_type`, così com'è | `sql_type`, così com'è |
| `timestamps()` | `created_at` e `updated_at`, `datetime`, `nullable` | |
| `timestamps_tz()` | come sopra, con `datetime_tz` | |
| `soft_deletes(name="deleted_at")` | `datetime`, `nullable` | |

`precision` è il numero di cifre dei secondi, da 0 a 6; senza, il default del database.
SQLite salva date e orari come testo e la ignora.

Un **enum** è una stringa con un vincolo `CHECK` di nome `<table>_<column>_check`: funziona
uguale ovunque e si cambia con `change()` senza toccare tipi del database.

Per **qualsiasi altro tipo** del database c'è `custom`: il tipo finisce nell'SQL così com'è.

```python
table.custom("tags", "TEXT[]")                          # PostgreSQL: un array
table.custom("search", "TSVECTOR").nullable()
table.custom("location", "GEOGRAPHY(POINT, 4326)")      # con l'estensione PostGIS
```

## 3. Le opzioni di una colonna

Si scrivono a catena: `table.string("email").nullable().unique()`. Le colonne sono `NOT NULL`
se non dici `nullable()`. Tutte le opzioni sono nella [tabella sopra](#le-funzioni).

`Expression`, `stored_as`, `virtual_as`, `custom`, `check` e le condizioni degli indici finiscono
nell'SQL così come sono: **non costruirli mai con dati che arrivano dagli utenti**.

## 4. Indici

```python
with self.schema.table("users") as table:
    table.index("last_name")                                    # un indice
    table.unique(["team_id", "email"])                          # UNIQUE su più colonne
    table.unique("email", where="deleted_at IS NULL")           # parziale: solo le righe attive
    table.index(Expression("lower(email)"), "users_email_lower")   # su un'espressione
    table.index(["team_id", Expression("created DESC")], "users_recent")
    table.index("data", algorithm="gin")                        # PostgreSQL: il metodo
    table.fulltext(["name", "bio"], language="english")         # ricerca testuale
    table.spatial_index("location")                             # PostgreSQL: GiST
```

| Metodo | Cosa fa | SQLite | PostgreSQL |
|---|---|---|---|
| `index(columns, name=None, where=None, algorithm=None)` | un indice | sì, senza `algorithm` | sì |
| `unique(columns, name=None, where=None, algorithm=None)` | un indice `UNIQUE` | sì, senza `algorithm` | sì |
| `fulltext(columns, name=None, language="simple")` | indice di ricerca testuale | no (vedi sotto) | `GIN` su `to_tsvector` |
| `spatial_index(columns, name=None)` | indice spaziale | no | `USING gist` |
| `drop_index(name o columns)`, `drop_unique(name o columns)` | elimina un indice | sì | sì |
| `rename_index(old, new)` | rinomina un indice | sì | sì |

- **Colonne**: un nome, una lista di nomi, o espressioni con `Expression(...)`. Un indice su
  espressioni vuole un nome. Su PostgreSQL un'espressione che non è una chiamata di funzione va
  tra parentesi: `Expression("(price * quantity)")`.
- **`where`**: un indice parziale, che contiene solo le righe che rispettano la condizione.
- **`algorithm`** (PostgreSQL): `btree`, `hash`, `gist`, `spgist`, `gin`, `brin`. SQLite ha un
  solo tipo di indice e rifiuta l'opzione.
- **`fulltext`** su PostgreSQL crea un indice `GIN` su
  `to_tsvector(language, coalesce(a, '') || ' ' || coalesce(b, ''))`. Le ricerche lo usano se
  scritte con la stessa espressione:

  ```sql
  WHERE to_tsvector('english', coalesce(name, '') || ' ' || coalesce(bio, ''))
        @@ to_tsquery('english', 'python')
  ```

  Su SQLite la ricerca testuale è una tabella virtuale FTS5, che si crea con `db.execute`:
  `fulltext()` lì dà un errore che lo spiega.

I **nomi** automatici sono `<table>_<columns>_<type>`: `users_email_unique`,
`users_last_name_index`, `users_name_bio_fulltext`. Con i nomi automatici puoi eliminare un
indice indicando le colonne: `table.drop_unique(["email"])`. I nomi oltre 63 caratteri (il
limite di PostgreSQL) finiscono con un hash, così restano unici.

## 5. Chiavi primarie ed esterne

```python
with self.schema.create("order_items") as table:
    table.integer("order_id")
    table.integer("line_number")
    table.primary(["order_id", "line_number"])          # chiave primaria su più colonne
    table.foreign("order_id").references("orders").cascade_on_delete()
```

Su una colonna, la chiave esterna si aggiunge con `references`, che restituisce la chiave per
`on_delete`/`on_update`: per questo va **per ultima**, dopo le opzioni della colonna.

```python
table.foreign_id("team_id").nullable().references("teams").null_on_delete()
table.foreign(["country", "code"]).references("cities", ["country", "code"]).on_update("cascade")
```

Le azioni ammesse sono `"cascade"`, `"set null"`, `"set default"`, `"restrict"` e `"no action"`,
con le scorciatoie `cascade_on_delete()`, `null_on_delete()` e `restrict_on_delete()`.

## 6. Vincoli `CHECK`

```python
with self.schema.create("products") as table:
    table.decimal("price")
    table.integer("discount").default(0)
    table.check("price >= 0", "products_price_positive")
    table.check("discount BETWEEN 0 AND 100")           # nome: products_check_2

with self.schema.table("products") as table:
    table.drop_check("products_price_positive")
```

Senza nome, il vincolo si chiama `<table>_check_<n>`, con `n` la sua posizione fra i
`check()` del blocco. Per poterlo eliminare in seguito, dagli un nome.

## 7. Modificare una tabella

`self.schema.table(...)` modifica una tabella esistente, nell'ordine in cui scrivi le modifiche:

```python title="database/migrations/2026_12_11_090000_update_users_table.py"
class UpdateUsersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.table("users") as table:
            table.string("phone", 30).nullable()              # aggiunge una colonna
            table.rename_column("name", "full_name")
            table.text("bio").nullable().change()             # cambia una colonna esistente
            table.drop_column("old_field", "other_field")
            table.drop_unique(["email"])                      # l'indice users_email_unique
            table.foreign("team_id").references("teams")

    def down(self, db: Connection) -> None:
        with self.schema.table("users") as table:
            table.drop_foreign(["team_id"])
            table.unique("email")
            table.string("old_field").nullable()
            table.string("other_field").nullable()
            table.string("bio").nullable().change()
            table.rename_column("full_name", "name")
            table.drop_column("phone")
```

Una colonna usata da una colonna calcolata o da una vista non si può eliminare finché la
colonna calcolata o la vista ci sono: il database lo impedisce, e la migrazione fallisce.

## 8. Cambiare una colonna: `change()`

Con `change()` la nuova definizione **sostituisce** la vecchia: tipo, `NULL`, default,
collation e commento diventano quelli che scrivi. Se la colonna era `nullable` e deve restarlo,
va ripetuto:

```python
table.string("name", 100).nullable().change()       # prima era string("name", 50).nullable()
```

Restano invece gli **indici**, la **chiave primaria** e le **chiavi esterne** della colonna, e
su SQLite i suoi vincoli `UNIQUE` e `CHECK`. Con `.unique()` o `.index()` dopo `change()` ne
aggiungi uno nuovo. Il vincolo di un `enum` fa parte del tipo: cambiare i valori lo sostituisce,
passare a un altro tipo lo toglie.

I valori esistenti sono convertiti al nuovo tipo dal database. Quando serve una conversione
diversa, scrivila con `using()`, nella sintassi del tuo database:

```python
table.integer("price").change().using("trim(price)")                  # SQLite
table.integer("price").change().using("trim(price)::integer")         # PostgreSQL
```

Se un valore non si può convertire (es. `'abc'` in un intero su PostgreSQL), la migrazione
fallisce e viene annullata tutta.

Passare a `id()`/`increments()` con `change()` rende la colonna autoincrementale e chiave
primaria (se non lo è già); il contatore riparte dopo il valore più alto, o da
`starting_value(n)` se è più alto. Al contrario, `integer("id").change()` toglie
l'autoincremento e lascia la chiave primaria.

## 9. Rinominare ed eliminare tabelle

Anche rinominare ed eliminare una tabella si fa nel blocco `with`:

```python
with self.schema.table("clients") as table:
    table.rename("customers")
    table.string("country", 2).nullable()     # dopo rename(), vale per "customers"

with self.schema.table("legacy") as table:
    table.drop_if_exists()                    # o drop(), se deve esistere
```

Le modifiche scritte prima di `rename()` valgono per il vecchio nome, quelle dopo per il nuovo.
`drop()` e `drop_if_exists()` devono essere l'ultima cosa del blocco.

## 10. Leggere la struttura

`has_table`, `has_column`, `columns`, `tables` e `inspect` leggono la struttura senza
cambiarla (vedi [la tabella](#le-funzioni)):

```python
def up(self, db: Connection) -> None:
    if not self.schema.has_column("users", "phone"):
        with self.schema.table("users") as table:
            table.string("phone").nullable()

    info = self.schema.inspect("users")
    info.column("email").nullable          # False
    info.primary                           # ["id"]
    [key.on_table for key in info.foreign_keys]   # ["teams"]
```

`inspect` è anche alla base dell'[import ed export in SQL](import-export.md): `schema:import` trasforma
la struttura letta in una migrazione, `db:export --dialect` nella `CREATE TABLE` di un altro
database.

## 11. Fuori dalle migrazioni: seeder e codice

Lo schema builder non dipende dalle migrazioni: è in `remige.modules.database.schema` e il
`DatabaseProvider` lo registra nel container, sulla connessione della richiesta. Un seeder (o
qualsiasi servizio) lo chiede nel costruttore:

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

Su una connessione qualsiasi: `Schema(db, "sqlite")`, con lo schema dell'URL (`"sqlite"`,
`"postgresql"`).

Fuori da una migrazione le transazioni sono tue (i seeder di `remige db:seed` fanno il commit
alla fine). Su SQLite le chiavi esterne sono attive: se lo schema builder ricostruisce una
tabella, usa `foreign_keys_suspended(db)` di `remige.modules.database.schema.dialects.sqlite`,
come fa il `Migrator` (vedi [12](#12-come-funziona-su-sqlite)).

## 12. Come funziona su SQLite

SQLite (dalla 3.35) sa aggiungere, rinominare ed eliminare colonne e creare ed eliminare indici:
lì lo schema builder usa direttamente `ALTER TABLE`. Per il resto (cambiare una colonna,
eliminare una colonna con indici, chiavi o vincoli, aggiungere o togliere chiavi primarie, chiavi
esterne e vincoli `CHECK`, aggiungere una colonna `NOT NULL` senza default o con un default
calcolato) SQLite non ha un comando: la tabella si **ricostruisce**, come indica la
documentazione di SQLite.

1. Si crea una tabella nuova con un nome provvisorio, partendo dal **testo originale** della
   `CREATE TABLE`: si cambia solo la colonna o il vincolo interessato, così vincoli, collation,
   colonne calcolate e opzioni (`WITHOUT ROWID`, `STRICT`) restano come sono.
2. Si copiano i dati, si elimina la vecchia tabella e si rinomina la nuova.
3. Si ricreano gli indici e i trigger della tabella (tranne gli indici sulle colonne eliminate)
   e si rimette il contatore di `AUTOINCREMENT`, così gli id non ripartono. Le viste che la
   usano continuano a funzionare.

Più modifiche consecutive che richiedono la ricostruzione diventano una ricostruzione sola.
Tutto avviene nella transazione della migrazione: se un passo fallisce, il database torna
com'era. Su tabelle molto grandi la ricostruzione copia tutti i dati: richiede tempo e spazio su
disco pari a quello della tabella.

**Chiavi esterne.** SQLite le controlla solo se lo si chiede a ogni connessione: Remige lo fa
(`PRAGMA foreign_keys = ON` all'apertura), quindi valgono come su PostgreSQL. Durante una
migrazione vengono **sospese** e controllate alla fine, prima del commit: eliminare la vecchia tabella
non deve far scattare gli `ON DELETE CASCADE` delle tabelle che la riferiscono. Se alla fine c'è
un riferimento rotto, la migrazione fallisce e viene annullata.

## 13. Su PostgreSQL

Ogni modifica è un `ALTER TABLE`, con la sintassi delle versioni recenti: colonne `IDENTITY`
invece di `SERIAL`, `JSONB`, `SET EXPRESSION` per le colonne calcolate (PostgreSQL 17).
PostgreSQL esegue tutto nella transazione della migrazione, anche la `CREATE TABLE`.

Cambiare il tipo di una colonna spesso **riscrive la tabella** e la **blocca** finché non ha
finito, e così la creazione di un indice: su tabelle grandi in produzione, pianificalo. Per
creare un indice senza bloccare le scritture serve `CREATE INDEX CONCURRENTLY`, che non può
stare in una transazione: va eseguito fuori dalle migrazioni.

## 14. Cosa non fa, e l'SQL a mano

Lo schema builder copre tabelle, colonne di qualsiasi tipo (con `custom`), indici, chiavi e
vincoli. Non gestisce **viste, trigger, funzioni, sequenze, estensioni, tipi `ENUM` nativi di
PostgreSQL, partizioni e permessi**: per questi usa `db.execute(...)`, anche nella stessa
migrazione. L'SQL è quello del tuo database; alcune differenze comuni:

| | SQLite | PostgreSQL |
|---|---|---|
| chiave autoincrementale | `id INTEGER PRIMARY KEY` | `id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY` |
| booleano | `INTEGER` (0/1) | `BOOLEAN` |
| data e ora | `TEXT` (ISO 8601) | `TIMESTAMP` / `TIMESTAMPTZ` |
| segnaposto dei parametri | `?` | `%s` |

```python
def up(self, db: Connection) -> None:
    db.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    db.execute("CREATE VIEW active_users AS SELECT * FROM users WHERE deleted_at IS NULL")
```

Consiglio: usa in sviluppo e nei test lo stesso database della produzione, così le migrazioni
che provi sono quelle che andranno in produzione.

## 15. Come è fatto: Table e Dialect

Lo schema builder separa il **cosa** dal **come**:

- la **`Table`** (`schema/table.py`) è quello che ricevi nel `with`: raccoglie *cosa* vuoi fare
  (una colonna `email`, stringa, unica). È **una sola per tutti i database** e non contiene SQL;
- il **`Dialect`** (`schema/dialects/base.py`) è la classe base che traduce la `Table` in SQL;
  ogni database ha la sua sottoclasse nella sua cartella, `PostgresDialect`
  (`dialects/postgres/dialect.py`) e `SQLiteDialect` (`dialects/sqlite/dialect.py`), che
  scrive *come* si fa su quel database.

```python
table.id()
# Table:            colonna "id", tipo astratto "big_increments", auto_increment
# PostgresDialect:  "id" BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY
# SQLiteDialect:    "id" INTEGER PRIMARY KEY AUTOINCREMENT
```

La struttura delle cartelle, la convenzione dei nomi, il percorso completo di una migrazione,
gli stub e il passo passo per **aggiungere un database** sono in
**[Com'è fatto il modulo database](../under-the-hood/database-internals.md)**.

## 16. Un altro database

Lo schema builder ha i dialetti di SQLite e PostgreSQL. Per un altro database SQL servono un
driver (`Database.register_driver`) e una cartella `schema/dialects/<database>/` con una
sottoclasse di `Dialect`, registrata con `Schema.register_dialect("mydb", MyDbDialect)`: la
guida, con un dialetto d'esempio completo, è in [Aggiungere un database](../under-the-hood/new-database.md).

Senza un dialetto, le migrazioni di quel database funzionano con l'SQL a mano; `self.schema`
spiega cosa manca.
