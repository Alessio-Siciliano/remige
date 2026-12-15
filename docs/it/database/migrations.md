# Migrazioni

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
mio_progetto/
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
Creata: database/migrations/2026_12_10_153000_create_users_table.py
```

Dal nome capisce la tabella e precompila il file:

| Nome | Il file contiene |
|---|---|
| `create_users_table` (o `crea_tabella_users`) | `schema.create("users")` in `up()`, `drop_if_exists()` in `down()` |
| `add_email_to_users_table`, `remove_x_from_users_table` | `schema.table("users")` in `up()` e `down()` |
| qualsiasi altro nome | un modello vuoto |

Il file è una classe con due metodi: `up()` applica la modifica, `down()` la annulla.

```python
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
| `table.string("telefono")` (aggiunge) | `table.drop_column("telefono")` |
| `table.drop_column("fax")` | `table.string("fax").nullable()` (la rimette) |
| `table.rename_column("name", "nome")` | `table.rename_column("nome", "name")` |
| `table.string("bio", 500).change()` | `table.string("bio", 200).change()` (la definizione di prima) |
| `table.unique("email")` | `table.drop_unique(["email"])` |
| `table.foreign("team_id").references("teams")` | `table.drop_foreign(["team_id"])` |
| `table.rename("clienti")` | `table.rename("customers")`, nel blocco della tabella col nuovo nome |

Un esempio con più passi: `down()` li annulla partendo dall'ultimo.

```python
class AddTeamToUsersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("teams") as table:               # 1. crea teams
            table.id()
            table.string("nome")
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
      raise MigrationError("Questa migrazione non si può annullare: ripristina dal backup.")
  ```

`db` è la connessione della migrazione: `up()` e `down()` la ricevono per scrivere SQL a mano
o modificare dati (`db.execute("UPDATE ...")`), nella stessa transazione delle modifiche allo
schema.

### Esempi

Le situazioni più comuni, una migrazione per ognuna. Il `down()` è sempre il contrario dell'`up()`.

**Una tabella con chiavi esterne, indici e vincoli.**

```python
class CreateOrdersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("orders") as table:
            table.id()
            table.foreign_id("user_id").references("users").cascade_on_delete()
            table.string("codice", 20).unique()
            table.enum("stato", ["nuovo", "pagato", "spedito"]).default("nuovo")
            table.decimal("totale", 10, 2).default(0)
            table.text("note").nullable()
            table.timestamps()
            table.index(["user_id", "stato"])
            table.check("totale >= 0", "orders_totale_positivo")

    def down(self, db: Connection) -> None:
        with self.schema.table("orders") as table:
            table.drop_if_exists()
```

**Una tabella "molti a molti"**, con la chiave primaria su due colonne.

```python
class CreateRoleUserTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("role_user") as table:
            table.foreign_id("role_id").references("roles").cascade_on_delete()
            table.foreign_id("user_id").references("users").cascade_on_delete()
            table.datetime("assegnato").use_current()
            table.primary(["role_id", "user_id"])

    def down(self, db: Connection) -> None:
        with self.schema.table("role_user") as table:
            table.drop_if_exists()
```

**Aggiungere colonne a una tabella che ha già righe.** Una colonna nuova `NOT NULL` vuole un
default (le righe esistenti devono avere un valore), oppure `nullable()`.

```python
class AddTelefonoToUsersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.table("users") as table:
            table.string("telefono", 30).nullable()
            table.boolean("newsletter").default(False)
            table.index("telefono")

    def down(self, db: Connection) -> None:
        with self.schema.table("users") as table:
            table.drop_index(["telefono"])
            table.drop_column("telefono", "newsletter")
```

Senza il default, `table.boolean("newsletter")` ferma la migrazione, e non ne resta niente.
L'errore è lo stesso su SQLite e su PostgreSQL: nomina la colonna, e dice la causa tipica:

```text
$ remige migrate
2026-12-15 10:12:40,551 ERROR    remige: Comando migrate fallito: La migrazione '2026_03_01_000000_add_phone_to_users_table' (up) è fallita: Valore obbligatorio mancante in users.newsletter. Le righe già nella tabella hanno bisogno di un valore: a una colonna nuova dai un default(...) o nullable(); prima di rendere obbligatoria una colonna con change(), riempi le righe in cui è vuota.
```

Un vincolo `UNIQUE` o una chiave primaria su valori ripetuti, e un `CHECK` che le righe
esistenti non rispettano, fermano la migrazione allo stesso modo, con il loro consiglio.

**Rinominare colonne e tabelle.**

```python
class RenameCustomersToClienti(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.table("customers") as table:
            table.rename_column("name", "nome")
            table.rename("clienti")

    def down(self, db: Connection) -> None:
        with self.schema.table("clienti") as table:
            table.rename_column("nome", "name")
            table.rename("customers")
```

**Cambiare il tipo di una colonna**, con `change()`: la nuova definizione sostituisce la
vecchia. `using()` dice come convertire i valori che ci sono.

```python
class ChangePrezzoOnProdottiTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.table("prodotti") as table:
            table.decimal("prezzo", 10, 2).default(0).change().using("CAST(prezzo AS NUMERIC)")

    def down(self, db: Connection) -> None:
        with self.schema.table("prodotti") as table:
            table.string("prezzo", 20).change()
```

**Aggiungere un valore a un `enum`**: si riscrive la colonna con tutti i valori.

```python
class AddArchiviatoToPostsStato(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.table("posts") as table:
            table.enum("stato", ["bozza", "pubblicato", "archiviato"]).default("bozza").change()

    def down(self, db: Connection) -> None:
        db.update("posts", {"stato": "bozza"}, {"stato": "archiviato"})  # il valore sta per sparire
        with self.schema.table("posts") as table:
            table.enum("stato", ["bozza", "pubblicato"]).default("bozza").change()
```

**Indici parziali e su espressioni**, per le ricerche più frequenti.

```python
from remige.modules.database import Connection, Expression, Migration


class AddIndiciToUsersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.table("users") as table:
            table.unique("email", where="deleted_at IS NULL")          # unica tra gli utenti attivi
            table.index(Expression("lower(nome)"), "users_nome_lower")  # WHERE lower(nome) = ?

    def down(self, db: Connection) -> None:
        with self.schema.table("users") as table:
            table.drop_unique("users_email_unique")
            table.drop_index("users_nome_lower")
```

**Spostare dati mentre cambia lo schema** (una colonna diventa due): schema e dati nella stessa
transazione, quindi o va tutto o non cambia nulla.

```python
class SplitNomeOnUsersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.table("users") as table:
            table.string("cognome").nullable()
        for utente in db.fetch_all("SELECT id, nome FROM users"):
            nome, _, cognome = utente["nome"].partition(" ")
            db.update("users", {"nome": nome, "cognome": cognome or None}, {"id": utente["id"]})

    def down(self, db: Connection) -> None:
        db.execute("UPDATE users SET nome = nome || ' ' || cognome WHERE cognome IS NOT NULL")
        with self.schema.table("users") as table:
            table.drop_column("cognome")
```

**SQL scritto a mano**, per quello che lo schema builder non fa (viste, trigger, estensioni). Qui
l'SQL è di un database preciso: se l'applicazione gira su più database, si sceglie con
`self.schema.scheme`.

```python
class CreateOrdiniAperti(Migration):
    def up(self, db: Connection) -> None:
        db.execute(
            "CREATE VIEW ordini_aperti AS "
            "SELECT id, user_id, totale FROM orders WHERE stato <> 'spedito'"
        )
        if self.schema.scheme.startswith("postgres"):
            db.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    def down(self, db: Connection) -> None:
        db.execute("DROP VIEW ordini_aperti")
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
db.insert("tabella", {"colonna": "valore"})                    # una riga
db.insert("tabella", [{"a": 1}, {"a": 2, "b": "x"}])           # più righe
db.update("tabella", {"colonna": "nuovo"}, {"id": 3})          # SET ... WHERE id = 3
db.delete("tabella", {"chiave": ["a", "b"]})                   # WHERE chiave IN ('a', 'b')
db.delete("tabella", {"scadenza": None})                       # WHERE scadenza IS NULL
```

Restituiscono il numero di righe toccate. `update` e `delete` vogliono sempre una condizione:
un `where` vuoto è un errore, così non si svuota una tabella per sbaglio.

### Esempio: le impostazioni dell'applicazione

La tabella e i suoi valori iniziali nella stessa migrazione:

```python
"""database/migrations/2026_12_10_090000_create_impostazioni_table.py"""

from remige.modules.database import Connection, Migration


class CreateImpostazioniTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("impostazioni") as table:
            table.string("chiave", 100).primary()
            table.text("valore").nullable()
            table.string("descrizione").nullable()
        db.insert(
            "impostazioni",
            [
                {"chiave": "sito.nome", "valore": "Il mio negozio"},
                {"chiave": "sito.lingua", "valore": "it"},
                {"chiave": "ordini.iva", "valore": "22", "descrizione": "percentuale"},
                {"chiave": "email.mittente", "valore": "noreply@example.com"},
            ],
        )

    def down(self, db: Connection) -> None:
        with self.schema.table("impostazioni") as table:
            table.drop_if_exists()
```

```text
$ remige migrate
Eseguita: 2026_12_10_090000_create_impostazioni_table
$ remige migrate
Nessuna migrazione da eseguire.          # la seconda volta non carica più nulla
```

### Esempio: cambiare la configurazione dopo

Mesi dopo l'IVA cambia, e serve un'impostazione nuova. Non si modifica la migrazione di prima
(è già stata eseguita ovunque): se ne scrive **un'altra**.

```python
class UpdateImpostazioniIva(Migration):
    def up(self, db: Connection) -> None:
        db.update("impostazioni", {"valore": "24"}, {"chiave": "ordini.iva"})
        db.insert("impostazioni", {"chiave": "ordini.spedizione_gratis", "valore": "50"})

    def down(self, db: Connection) -> None:
        db.delete("impostazioni", {"chiave": "ordini.spedizione_gratis"})
        db.update("impostazioni", {"valore": "22"}, {"chiave": "ordini.iva"})
```

### Esempio: dati con id fissi

Ruoli o stati che il codice riferisce per id: li scrivi con il loro id, poi riallinei il
contatore con `self.schema.sync_auto_increment(...)`. Su PostgreSQL il contatore non sa degli id
scritti a mano, e il prossimo `INSERT` senza id ripartirebbe da 1; su SQLite non serve e non fa
nulla.

```python
class CreateRuoliTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("ruoli") as table:
            table.id()
            table.string("nome", 50).unique()
            table.json("permessi")
        db.insert(
            "ruoli",
            [
                {"id": 1, "nome": "amministratore", "permessi": '["*"]'},
                {"id": 2, "nome": "redattore", "permessi": '["articoli.*"]'},
                {"id": 3, "nome": "lettore", "permessi": '["articoli.leggi"]'},
            ],
        )
        self.schema.sync_auto_increment("ruoli")

    def down(self, db: Connection) -> None:
        with self.schema.table("ruoli") as table:
            table.drop_if_exists()
```

### Esempio: dati presi dalla configurazione

Valori diversi per ogni installazione (l'email dell'amministratore) si leggono dalle impostazioni
nel momento in cui la migrazione gira. `resolve` dà i servizi dell'applicazione, come altrove:

```python
from remige import Config, resolve


class CreateAmministratore(Migration):
    def up(self, db: Connection) -> None:
        config = resolve(Config)
        db.insert(
            "users",
            {
                "email": config.get_str("ADMIN_EMAIL", "admin@example.com"),
                "nome": "Amministratore",
                "ruolo_id": 1,
            },
        )

    def down(self, db: Connection) -> None:
        db.delete("users", {"ruolo_id": 1, "nome": "Amministratore"})
```

### Esempio: tanti dati da un file SQL

Per dati che hai già in SQL (i comuni italiani, un listino), il file sta accanto alle migrazioni e
la migrazione lo esegue, istruzione per istruzione:

```python
from pathlib import Path

from remige.modules.database.data import split_statements


class LoadComuni(Migration):
    def up(self, db: Connection) -> None:
        sql = (Path(__file__).parent / "dati" / "comuni.sql").read_text(encoding="utf-8")
        for istruzione in split_statements(sql):
            db.execute(istruzione)

    def down(self, db: Connection) -> None:
        db.execute("DELETE FROM comuni")
```

Il file si prepara da un database che ha già quei dati:
`remige db:export ./database/migrations/dati/comuni.sql --data-only --table comuni` (vedi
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
| `remige make:migration nome` | crea il file di una nuova migrazione |

Opzioni comuni:

- `--path cartella`: usa un'altra cartella al posto di `MIGRATIONS_PATH`;
- `--force`: in produzione non chiede conferma (vedi sotto).

Ogni opzione, con tutte le combinazioni ammesse e quelle rifiutate: [Console](../basics/console.md#comandi-inclusi).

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

Esempi e dettagli in [Import ed export in SQL](import-export.md#4-migrate-pretend-output-le-migrazioni-in-sql).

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

## 6. Lo schema builder

Ogni migrazione ha `self.schema`: con lui descrivi tabelle, colonne, indici e vincoli in Python,
e lo schema builder scrive l'SQL del database configurato. La **stessa migrazione** funziona su
SQLite (in sviluppo, nei test) e su PostgreSQL (in produzione).

```python
class CreateOrdersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("orders") as table:
            table.id()
            table.foreign_id("user_id").references("users").cascade_on_delete()
            table.string("codice", 20).unique()
            table.decimal("totale", 10, 2).default(0)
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
**[Lo schema builder](schema.md)**.

## 7. Lo schema in un file: `schema:dump`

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

## 8. Da un database esistente: `schema:import`

Su un progetto che non aveva le migrazioni, `schema:import` legge le tabelle e scrive la
migrazione che le crea, con lo schema builder. Le tabelle ci sono già, quindi la registra come
eseguita: da lì in avanti si prosegue con migrazioni normali.

```text
$ remige schema:import --name create_initial_tables
Creata: database/migrations/2026_12_10_164333_create_initial_tables.py (tabelle: teams, users, posts)
Registrata come già eseguita: le tabelle ci sono già.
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
| `STUBS_PATH` | `stubs` | i modelli propri per `make:migration`/`make:seeder` ([dettagli](internals.md#9-gli-stub-i-modelli-dei-file-generati)) |
| `APP_ENV` | `local` | con `production`, i comandi chiedono conferma |
