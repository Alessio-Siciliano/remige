---
title: "Connessioni e query"
---

Il modulo database di Remige è per i **database SQL**: SQLite (incluso in Python), PostgreSQL
(con l'extra `postgres`) e qualsiasi database con un driver DB-API 2.0 (PEP 249), lo standard
dei driver Python di MySQL, SQL Server, Oracle. I database NoSQL (MongoDB, Redis, ...) hanno
interfacce diverse e non passano da qui.

## Attivarlo

Il modulo è **spento** finché non aggiungi `DatabaseProvider` ai provider dell'applicazione. In un
progetto creato con `remige new` la lista è `ENABLED_PROVIDERS`, in `bootstrap/app.py`:

```python title="bootstrap/app.py"
from providers.app_provider import AppProvider
from remige import Application, DatabaseProvider

ENABLED_PROVIDERS = [
    DatabaseProvider,
    AppProvider,
]

app = Application(providers=ENABLED_PROVIDERS)
```

Con `DatabaseProvider` puoi chiedere `Connection` (la connessione della richiesta),
`AsyncConnection`, `Database` e `Schema`, e `remige` ha i 13 comandi del database: le
migrazioni (`make:migration`, `migrate`...), `schema:dump`, `schema:import`, i seeder e
`db:export`/`db:import`. All'avvio legge `DATABASE_URL` e controlla che il driver ci sia.

Senza, un servizio che chiede `Connection` si ferma con un messaggio che dice di aggiungere
`DatabaseProvider`, e `remige migrate` non esiste. Con `remige new --sqlite` o
`remige new --postgres` il modulo è già attivo. Lo vogliono anche `CACHE_DRIVER=database`, `QUEUE_DRIVER=database` e
`without_overlapping()` dello scheduler.

## Configurazione

Basta un'impostazione:

```ini title=".env"
DATABASE_URL=sqlite:///database.sqlite3
```

| Database | `DATABASE_URL` | Driver |
|---|---|---|
| SQLite, file relativo | `sqlite:///database.sqlite3` | `sqlite3`, incluso |
| SQLite, percorso assoluto | `sqlite:////var/lib/app/db.sqlite3` | |
| SQLite, in memoria | `sqlite:///:memory:` | |
| PostgreSQL | `postgresql://user:password@host:5432/name` | psycopg 3: `pip install "remige[postgres]"` |

Queste impostazioni le legge `DatabaseProvider`: senza, non contano (vedi [Attivarlo](#attivarlo)).

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">`sqlite:///:memory:`</span>


Ogni connessione ha un database **nuovo e vuoto**: due richieste non vedono gli stessi
dati. Va bene nei test, non in un'applicazione.

</div>
</div>

Su SQLite Remige attiva sempre le **chiavi esterne** (`PRAGMA foreign_keys = ON`): una riga
che punta a una riga inesistente fallisce con
[`ForeignKeyViolation`](#quando-il-database-dice-di-no), come su PostgreSQL.

Un **file** SQLite passa anche al modo **WAL** (`PRAGMA journal_mode = WAL`): chi legge non
blocca chi scrive. Conta appena due connessioni usano lo stesso file: l'API e il
[worker](../modules/queues.md), o un servizio che legge e poi mette un job in coda, che
lo salva con una connessione sua.

<!-- test: translated -->
```text
database.sqlite3       i dati
database.sqlite3-wal   le ultime modifiche, spostate nel file dei dati ogni tanto
database.sqlite3-shm   un indice del file -wal, condiviso dalle connessioni
```

I tre file vanno insieme: per copiare il database a mano, prima ferma l'applicazione, oppure
usa [`remige db:export`](import-export.md). Il `.gitignore` di `remige new` li tiene già tutti
e tre fuori da git.

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">Non su un disco di rete</span>


WAL ha bisogno che i processi condividano la memoria: non funziona su un file in un file
system di rete (NFS, SMB). Tieni il file SQLite su un disco locale; per un'applicazione su
più server, usa PostgreSQL.

</div>
</div>

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">Ogni connessione vede il database com'era quando ha cominciato a leggere</span>


Dopo una lettura, una connessione continua a vedere i dati di quel momento fino al suo
`commit()` o `rollback()`, anche se intanto un'altra connessione scrive. Una richiesta
nuova, o uno [scope](../under-the-hood/scopes.md) nuovo, parte dai dati più recenti.

Se poi quella connessione scrive, mentre un'altra ha scritto o sta scrivendo, SQLite non la
lascia scrivere su dati vecchi. Remige chiude la transazione, che ha solo letto e quindi non
perde niente, e rifà la scrittura in una nuova, che aspetta il suo turno e vede i dati più
recenti:

```python
count = db.fetch_value("SELECT count(*) FROM subscribers")  # i dati di questo momento
# ... intanto il worker scrive e fa commit ...
db.insert("reports", {"subscribers": count})  # funziona: riparte dai dati più recenti
db.commit()
```

PostgreSQL si comporta allo stesso modo: quello che hai letto prima della scrittura può
essere già vecchio (`count` non conta la riga del worker). Quando una decisione deve
basarsi sui dati più recenti, falla prendere al database in una sola istruzione: un
vincolo unico, oppure `UPDATE ... SET n = n + 1`.

</div>
</div>

## La connessione

Nel costruttore si chiede `Connection`:

| Chiedi | Scope | Cos'è |
|---|---|---|
| `Connection` | `scoped` | la connessione della richiesta, aperta al primo uso e chiusa alla fine |
| `AsyncConnection` | `scoped` | la stessa cosa, con `await` ([sotto](#connessioni-asincrone)) |
| `Database` | `app_singleton` | sa come connettersi; non tiene connessioni aperte |

```python title="app/repositories/user_repository.py"
from typing import Any

from remige import transactional
from remige.modules.database import Connection


class UserRepository:
    def __init__(self, db: Connection) -> None:
        self.db = db

    def all(self) -> list[dict[str, Any]]:
        return self.db.fetch_all("SELECT id, name FROM users")   # [{"id": 1, "name": "Ada"}, ...]

    @transactional(Connection)
    def create(self, name: str) -> None:
        self.db.execute("INSERT INTO users (name) VALUES (?)", (name,))
```

Tutti i servizi della stessa richiesta ricevono la **stessa** connessione: una transazione
aperta da uno è vista dagli altri.

Tutta l'API della connessione, in una tabella. I metodi senza classe sono di `Connection`;
la colonna Async ha il metodo di `AsyncConnection` che fa lo stesso lavoro, da chiamare con
`await` ([sotto](#connessioni-asincrone)).

| Funzione | Async | Cosa fa |
|---|---|---|
| `Database(url, pool=None)` | — | sa come aprire connessioni a `url`, e controlla subito che il driver e il suo pacchetto ci siano (altrimenti `ConfigError`). `DatabaseProvider` lo crea da `DATABASE_URL`: crealo tu solo in uno script o in un test. Con `pool` le connessioni vengono da un pool |
| `PoolSettings(min_size=1, max_size=10, timeout=30.0)` | — | le dimensioni del pool, per `Database(url, pool=...)`; il provider le legge da `DB_POOL_*` ([Pool di connessioni](#pool-di-connessioni)) |
| `Database.connect()` | `Database.connect_async()` | una nuova `Connection`, o una presa in prestito dal pool. `connect_async` restituisce una `AsyncConnection` senza `await`: si connette al primo `await`, e solleva `ConfigError` se il database non ha un driver asincrono |
| `Database.register_driver(scheme, driver, *, async_driver=None, requires=None, pool=None, async_pool=None, pool_requires=None, placeholder="?")` | — | aggiunge un driver per gli URL `scheme://...` ([Altri database](#altri-database)) |
| `fetch_all(sql, params=(), *, into=None)` | `fetch_all` | tutte le righe, come lista di dizionari `{column: value}`; con `into` ogni riga diventa `into(**row)` |
| `fetch_one(sql, params=(), *, into=None)` | `fetch_one` | la prima riga (o `into(**row)`), o `None` |
| `fetch_value(sql, params=())` | `fetch_value` | il primo valore della prima riga, o `None` |
| `table(name)` | `table` | un [query builder](query-builder.md) sulla tabella; con `AsyncConnection` l'`await` va alla fine della query, non su `table` |
| `execute(sql, params=())` | `execute` | esegue qualsiasi istruzione e restituisce il cursore del driver |
| `insert(table, rows)` | `insert` | inserisce una riga (`{column: value}`) o una lista di righe e dice quante |
| `update(table, values, where)` | `update` | aggiorna le righe che corrispondono a `where` e dice quante; un `where` vuoto è un errore |
| `delete(table, where)` | `delete` | cancella le righe che corrispondono a `where` e dice quante; un `where` vuoto è un errore |
| `commit()` | `commit` | rende definitive le modifiche; un vincolo controllato alla fine (`DEFERRABLE`) fallisce qui |
| `rollback()` | `rollback` | annulla le modifiche non ancora confermate |
| `raw` | `raw()` | la connessione originale del driver, per le sue funzioni; in `AsyncConnection` è un metodo da chiamare con `await`, che apre la connessione se serve |
| `transactional(connection)` | — | decoratore: `commit()` alla fine del metodo, `rollback()` e l'eccezione rilanciata in caso di errore. Su un `async def` li attende entrambi ([Transazioni](transactions.md)) |

Una riga che viola un vincolo solleva gli stessi errori con ogni database (`execute`,
`insert`, `update`, `delete`, `commit`): vedi [Quando il database dice di no](#quando-il-database-dice-di-no).

## Leggere

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Senza scrivere SQL</span>


Per le query di tutti i giorni c'è il [query builder](query-builder.md):
`db.table("users").where("active", True).order_by("name").get()`. Si usa insieme a
quello che segue, anche nello stesso servizio.

</div>
</div>

```python
users = db.fetch_all("SELECT id, name FROM users WHERE active = ?", (True,))
ada = db.fetch_one("SELECT * FROM users WHERE email = ?", ("ada@example.com",))
total = db.fetch_value("SELECT count(*) FROM users")
```

Con `into=` le righe diventano oggetti, `Class(**row)`: una dataclass, un modello Pydantic,
... (vedi [Righe come oggetti](query-builder.md#righe-come-oggetti)).

```python title="app/models/user.py"
@dataclass
class User:
    id: int
    name: str


users = db.fetch_all("SELECT id, name FROM users WHERE active = ?", (True,), into=User)  # list[User]
ada = db.fetch_one("SELECT id, name FROM users WHERE id = ?", (1,), into=User)           # User | None
```

## Scrivere

`execute(sql, params)` esegue qualsiasi istruzione. Per le operazioni più comuni non serve
nemmeno l'SQL: `insert`, `update` e `delete` usano il segnaposto giusto per il driver e
restituiscono il numero di righe toccate.

```python
db.insert("users", {"name": "Ada", "email": "ada@example.com"})          # una riga
db.insert("users", [{"name": "Alan"}, {"name": "Grace", "admin": True}])  # più righe
db.update("users", {"admin": True}, {"id": 3})                          # ... WHERE id = 3
db.update("orders", {"status": "cancelled"}, {"id": [4, 5, 6]})         # ... WHERE id IN (4, 5, 6)
db.delete("sessions", {"expires_at": None})                              # ... WHERE expires_at IS NULL
```

| Valore nel `where` | Diventa |
|---|---|
| un valore | `column = ?` |
| `None` | `column IS NULL` |
| una lista | `column IN (...)` |
| più chiavi | unite con `AND` |

`insert` e `update` scrivono ogni chiave del dizionario: con dati che arrivano da fuori (un form,
una richiesta JSON) scegli le colonne, o chi li manda può impostarne qualunque (`admin`). Vedi
[Solo le colonne che scegli tu](query-builder.md#scrivere).

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Niente tabelle svuotate per sbaglio</span>


`update` e `delete` vogliono sempre una condizione: con un `where` vuoto sollevano un
errore. Per svuotare davvero una tabella: `db.execute("DELETE FROM sessions")`.

</div>
</div>

Le modifiche diventano definitive con `commit()` (o con [`@transactional`](transactions.md)).
`rollback()` le annulla; la connessione originale del driver è in `db.raw`.

## Quando il database dice di no

Una riga che viola un vincolo (un'email già presente, un riferimento a una riga che non
esiste, una colonna obbligatoria lasciata vuota) fallisce con **lo stesso errore su ogni
database**: Remige traduce l'eccezione del driver, così lo stesso `except` funziona su SQLite
e su PostgreSQL.

| Errore | Quando |
|---|---|
| `UniqueViolation` | il valore è già in una colonna unica, o nella chiave primaria |
| `ForeignKeyViolation` | un riferimento a una riga che non esiste, o una riga cancellata mentre altre la puntano ancora |
| `NotNullViolation` | una colonna obbligatoria lasciata vuota |
| `IntegrityError` | il padre di tutti e tre; da solo, ogni altro vincolo (un `CHECK`, ad esempio) |

<!-- test: run and compare -->
```python
from remige.modules.database import Database, UniqueViolation

db = Database("sqlite:///:memory:").connect()
db.execute("CREATE TABLE subscribers (id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE)")
db.insert("subscribers", {"email": "ada@example.com"})

try:
    db.insert("subscribers", {"email": "ada@example.com"})
except UniqueViolation as error:
    print(error.table, error.columns)
    print(error)
```

```text
subscribers ('email',)
Duplicate value in subscribers.email.
```

L'errore dice **dove**, per quanto lo dice il database:

| Attributo | SQLite | PostgreSQL |
|---|---|---|
| `table` | per le colonne uniche e obbligatorie | sempre |
| `columns` | per le colonne uniche e obbligatorie | per colonne uniche, obbligatorie e chiavi esterne |
| `constraint` | solo per un `CHECK` con un nome | sempre |

Quello che il database non dice vale `None` (`columns` è vuota).

- Il messaggio non contiene mai **i valori**: un'email non finisce nei log per colpa di un
  errore. Nemmeno l'eccezione del driver gli resta attaccata (`raise ... from None`): quella di
  PostgreSQL li contiene (`DETAIL: Key (email)=(ada@example.com) already exists.`), e un
  traceback la stamperebbe nel log, nei job falliti e in un sistema di raccolta errori.
- Un vincolo controllato alla fine della transazione (`DEFERRABLE` su PostgreSQL) fallisce
  al `commit()`, con gli stessi errori.
- Un **valore** che il tipo della colonna rifiuta (un testo in un numero, una data che non
  esiste, un testo troppo lungo) è un `DataError` su PostgreSQL, il cui messaggio conterrebbe
  anche il valore. Remige tiene il messaggio del database e sostituisce quello che sta tra
  virgolette con `"…"`; `sqlstate` dice di che caso si tratta (`22P02` non valido per il tipo,
  `22001` troppo lungo, `22003` fuori dai limiti). SQLite non rifiuta i valori per il tipo,
  tranne in una tabella `STRICT`: lì l'errore è quello di `sqlite3`, che nomina la colonna e non
  il valore (`cannot store TEXT value in INTEGER column subscribers.age`). Su PostgreSQL:

  ```text
  DataError: Invalid input syntax for type integer: "…".
  ```
- Ogni altro errore (una sintassi sbagliata, una tabella che non c'è, una connessione caduta)
  resta quello del driver.

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Prova, non controllare prima</span>


Per rifiutare un'email doppia, non cercarla prima di inserire: tra la tua `SELECT` e la
tua `INSERT` un'altra richiesta può inserire la stessa email. Lascia decidere al vincolo
`UNIQUE` e intercetta `UniqueViolation`: il database lo controlla in modo atomico.

</div>
</div>

## I segnaposto dei parametri

L'SQL arriva al driver così com'è, quindi i segnaposto sono quelli del driver:

<div class="tabset">
<div class="tablist" role="tablist">
<button role="tab" id="tg1-t0" aria-selected="true" aria-controls="tg1-p0">SQLite</button>
<button role="tab" id="tg1-t1" aria-selected="false" aria-controls="tg1-p1" tabindex="-1">PostgreSQL</button>
</div>
<div role="tabpanel" id="tg1-p0" aria-labelledby="tg1-t0">


```python
db.execute("INSERT INTO users (name) VALUES (?)", (name,))
```

</div>
<div role="tabpanel" id="tg1-p1" aria-labelledby="tg1-t1" hidden>


```python
db.execute("INSERT INTO users (name) VALUES (%s)", (name,))
```

</div>
</div>

`insert`, `update` e `delete` li scelgono da soli: il codice che li usa gira su entrambi.

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">Mai i valori dentro l'SQL</span>


Passa sempre i valori come parametri, mai con le f-string: `f"... WHERE name = '{name}'"` è
una SQL injection.

</div>
</div>

### Apici: 'valori' e "colonne"

In SQL i due tipi di apici vogliono dire cose diverse, e confonderli è un errore frequente:

| Scrivi | SQL lo legge come | Esempio |
|---|---|---|
| `'ada'`, apici singoli | un **valore**: il testo *ada* | `WHERE name = 'ada'` |
| `"name"`, doppi apici | il **nome** di una colonna o di una tabella | `SELECT "name" FROM "users"` |
| `name`, senza apici | anche questo un nome | `SELECT name FROM users` |

I doppi apici servono solo per i nomi che SQL altrimenti leggerebbe male: una parola riservata
(`"order"`), le maiuscole da conservare (`"firstName"`) o uno spazio (`"first name"`). Il query
builder (`table()`, `insert`, `update`, `delete`) li mette da solo attorno a ogni nome.

Quindi `WHERE name = "ada"` non vuol dire "il nome è *ada*": vuol dire "la colonna `name` è
uguale alla colonna `ada`", e siccome la colonna `ada` non c'è, il database si ferma con un
errore:

<!-- test: run -->
```python
from remige.modules.database import Database

db = Database("sqlite:///:memory:").connect()
db.execute("CREATE TABLE users (name TEXT)")
db.execute("INSERT INTO users (name) VALUES ('ada')")

print(db.fetch_value("SELECT name FROM users WHERE name = 'ada'"))  # apici singoli: il testo ada
print(db.fetch_value("SELECT name FROM users WHERE name = ?", ("ada",)))  # meglio: il valore come parametro
try:
    db.fetch_value('SELECT name FROM users WHERE name = "ada"')  # doppi apici: la colonna "ada", che non esiste
except Exception as error:
    print(error)
```

```text
ada
ada
no such column: "ada" - should this be a string literal in single-quotes?
```

Il messaggio di SQLite suggerisce già la correzione ("dovrebbe essere un testo tra apici
singoli?"). Le versioni di SQLite più vecchie di quelle incluse nei Python recenti scrivono
solo `no such column: ada`.

Un valore che arriva da un utente va sempre in un parametro (`?`), mai tra apici dentro l'SQL:
vedi il riquadro sopra.

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">SQLite da solo tira a indovinare: Remige non glielo lascia fare</span>


Da solo, SQLite legge come testo un nome tra doppi apici che non è una colonna: `"ada"`
diventa `'ada'`. Sembra comodo, ma l'ipotesi dipende dalle colonne che esistono in quel
momento:

- lo stesso `CHECK (name <> "admin")` rifiuta il nome *admin* in una tabella senza la colonna
  `admin`, e in una tabella che ce l'ha confronta invece due colonne, senza dire niente;
- con una colonna scritta male o sconosciuta, `where("nosuchcol", "nosuchcol")` confronterebbe
  un testo con se stesso e troverebbe **tutte le righe**: un `update` o un `delete` cambierebbe
  tutta la tabella.

Remige spegne l'ipotesi su ogni connessione SQLite, così le regole della tabella valgono
sempre, esattamente come su PostgreSQL. Vale anche per i file di `db:import` e
`schema:import --file`: un testo tra doppi apici li ferma con `no such column`, e si corregge
scrivendolo tra apici singoli.

</div>
</div>

## Connessioni asincrone

Negli endpoint `async def` usa **`AsyncConnection`**: stessi metodi di `Connection`, con
`await`, così la query non blocca l'event loop (e quindi le altre richieste).

```python title="app/repositories/user_repository.py"
from typing import Any

from remige.modules.database import AsyncConnection


class UserRepository:
    def __init__(self, db: AsyncConnection) -> None:
        self.db = db

    async def all(self) -> list[dict[str, Any]]:
        return await self.db.fetch_all("SELECT id, name FROM users")

    async def create(self, name: str) -> None:
        await self.db.insert("users", {"name": name})
        await self.db.commit()
```

- La connessione si apre al primo `await` e si chiude a fine scope (`scope_async`).
- PostgreSQL usa il driver asincrono di psycopg; SQLite esegue `sqlite3` in un thread.
- Regola pratica: endpoint `async def` → `AsyncConnection`; endpoint `def` → `Connection`.

## Pool di connessioni

Senza pool ogni richiesta apre una connessione e la chiude alla fine. Con PostgreSQL in rete
aprirla costa (connessione, autenticazione, TLS): con il **pool** l'applicazione tiene aperte
alcune connessioni e le **presta** alle richieste, che le restituiscono alla fine.

```ini title=".env"
DB_POOL=true
DB_POOL_MIN=1        # connessioni sempre aperte
DB_POOL_MAX=10       # al massimo: oltre, le richieste aspettano una connessione libera
DB_POOL_TIMEOUT=30   # secondi di attesa, poi errore
```

Il codice non cambia: chiedi `Connection` o `AsyncConnection` come sempre.

- Usa `psycopg_pool`, già nell'extra `remige[postgres]`: controlla ogni connessione prima di
  prestarla (scarta quelle cadute, per esempio dopo un riavvio del server) e le rinnova ogni ora.
- A fine richiesta Remige fa **rollback** prima di restituirla: le modifiche senza commit non
  passano alla richiesta successiva.
- Il pool si apre alla prima richiesta e si chiude con l'applicazione (`app.shutdown()`, o
  `await app.shutdown_async()` per quello asincrono; con `RemigeMiddleware` è automatico).
- Ogni processo tiene al massimo `DB_POOL_MAX` connessioni: con 4 worker e `DB_POOL_MAX=10`
  sono 40, da confrontare con `max_connections` di PostgreSQL (100 di default).
- SQLite non ha pool: aprire un file locale costa pochissimo. `DB_POOL=true` con SQLite ferma
  l'avvio con un errore chiaro.

## Altri database

Per un database senza driver incluso basta una funzione che riceve l'URL e restituisce una
connessione DB-API, registrata nel `register()` di un provider:

```python title="providers/mysql_provider.py"
from urllib.parse import urlsplit

import pymysql

from remige import ServiceProvider
from remige.modules.database import Database


def connect_mysql(url: str) -> pymysql.Connection:
    parts = urlsplit(url)
    return pymysql.connect(
        host=parts.hostname,
        user=parts.username,
        password=parts.password,
        database=parts.path.lstrip("/"),
    )


class MysqlProvider(ServiceProvider):
    def register(self) -> None:
        Database.register_driver(
            "mysql",                                   # DATABASE_URL=mysql://...
            connect_mysql,
            requires=("pymysql", "pip install pymysql"),  # controllato all'avvio
        )
```

`register_driver` accetta anche `async_driver=`, `pool=`, `async_pool=`, `pool_requires=` e `placeholder=` (il
segnaposto per `insert`/`update`/`delete`). Per avere anche lo schema builder, le migrazioni e
l'import/export su quel database serve un dialetto: vedi
[Aggiungere un database](../under-the-hood/new-database.md).

## E poi

<div class="cards">
<article class="card">

<p>**[Query builder](query-builder.md)**: le query in Python, senza scrivere SQL.</p>



</article>
<article class="card">

<p>**[Transazioni](transactions.md)**: commit e rollback con `@transactional`.</p>



</article>
<article class="card">

<p>**[Schema builder](schema.md)**: tabelle e colonne in Python.</p>



</article>
<article class="card">

<p>**[Migrazioni](migrations.md)**: lo schema versionato con il codice.</p>



</article>
<article class="card">

<p>**[Seeder](seeding.md)**: dati iniziali e di prova.</p>



</article>
</div>
