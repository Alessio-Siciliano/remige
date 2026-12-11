# Moduli inclusi

Remige include i servizi che servono quasi a ogni applicazione. Usano solo la libreria standard
di Python, quindi non aggiungono dipendenze.

Ogni modulo ha la stessa forma:

- un'**interfaccia** (classe astratta) da chiedere nel costruttore dei tuoi servizi;
- una o più **implementazioni** pronte, scelte dalle impostazioni;
- un'implementazione **finta o in memoria** per i test;
- un **provider** che lo attiva.

```python
from remige import DEFAULT_PROVIDERS, Application

app = Application(providers=DEFAULT_PROVIDERS)                      # tutti i moduli
app = Application(providers=[DatabaseProvider, MailProvider])       # solo alcuni
app = Application(providers=[*DEFAULT_PROVIDERS, MioProvider])      # tutti + i tuoi
```

Esempio completo: [`examples/04_moduli_inclusi.py`](../examples/04_moduli_inclusi.py).

**Le impostazioni si controllano all'avvio.** Ogni provider crea il suo servizio quando
l'applicazione parte: un `DATABASE_URL` senza driver, `MAIL_HOST` mancante o un `LOG_LEVEL`
sbagliato fermano `Application(...)` con un `ConfigError`, invece di far fallire la prima
richiesta di un utente. Le connessioni al database invece si aprono solo quando servono.

## Impostazioni (`Config`)

Ogni `Application` ha una `Config`, letta dal file `.env` (se esiste) e dalle variabili
d'ambiente, che hanno la precedenza. Si può chiedere nel costruttore di qualsiasi servizio:

```python
class Benvenuto:
    def __init__(self, config: Config) -> None:
        self.nome_app = config.get_str("APP_NAME", "La mia app")
```

| Metodo | Restituisce |
|---|---|
| `get(chiave, default=None)` | il testo, o `default` |
| `require(chiave)` | il testo; `ConfigError` se manca |
| `get_str` / `get_int` / `get_float` / `get_bool` / `get_path` | il valore convertito; `ConfigError` se non è valido |

Nei test si passa una `Config` scritta a mano: `Application(config=Config({"MAIL_DRIVER": "log"}))`.

## Database — `remige.modules.database`

Per i **database SQL**: qualsiasi database con un driver DB-API 2.0 (PEP 249), lo standard che
seguono i driver Python di SQLite, PostgreSQL, MySQL, SQL Server, Oracle. I database NoSQL
(MongoDB, Redis, ...) hanno interfacce diverse e non passano da qui: avranno moduli propri, o
saranno implementazioni di moduli esistenti (es. Redis per la `Cache`).

| Chiedi | Scope | Cos'è |
|---|---|---|
| `Connection` | `scoped` | la connessione della richiesta, chiusa alla fine |
| `Database` | `app_singleton` | sa come connettersi; non tiene connessioni aperte |

```python
class UtenteRepository:
    def __init__(self, db: Connection) -> None:
        self.db = db

    def tutti(self) -> list[dict[str, Any]]:
        return self.db.fetch_all("SELECT id, name FROM users")   # [{"id": 1, "name": "Ada"}, ...]

    @transactional(Connection)
    def crea(self, nome: str) -> None:
        self.db.execute("INSERT INTO users (name) VALUES (?)", (nome,))
```

`Connection` offre `execute`, `fetch_all`, `fetch_one`, `fetch_value`, `commit`, `rollback`; la
connessione originale del driver è in `.raw`.

Per le operazioni più comuni non serve scrivere l'SQL: `insert`, `update` e `delete` usano il
segnaposto giusto per il driver (`?` su SQLite, `%s` su PostgreSQL) e restituiscono il numero di
righe toccate. Le stesse ci sono, con `await`, in `AsyncConnection`.

```python
db.insert("users", {"name": "Ada", "email": "ada@example.com"})          # una riga
db.insert("users", [{"name": "Alan"}, {"name": "Grace", "admin": True}])  # più righe
db.update("users", {"admin": True}, {"id": 3})                          # UPDATE ... WHERE id = 3
db.update("orders", {"stato": "annullato"}, {"id": [4, 5, 6]})          # WHERE id IN (4, 5, 6)
db.delete("sessions", {"scadenza": None})                                # WHERE scadenza IS NULL
```

`update` e `delete` vogliono sempre una condizione: con un `where` vuoto sollevano un errore,
così una tabella non si svuota per sbaglio (per farlo davvero: `db.execute("DELETE FROM ...")`).

| Impostazione | Default | Note |
|---|---|---|
| `DATABASE_URL` | `sqlite:///database.sqlite3` | `sqlite:///:memory:`, `sqlite:////percorso/assoluto.db`, `postgresql://utente:password@host:5432/nome` |

| Database | Driver | Installazione |
|---|---|---|
| SQLite | `sqlite3` (libreria standard) | inclusa |
| PostgreSQL | psycopg 3 | `pip install "remige[postgres]"` |
| altri (MySQL, ...) | quello del database | `Database.register_driver(...)`, vedi sotto |

L'SQL arriva al driver così com'è, quindi i **segnaposto dei parametri** sono quelli del driver:

```python
self.db.execute("INSERT INTO users (name) VALUES (?)", (nome,))    # SQLite
self.db.execute("INSERT INTO users (name) VALUES (%s)", (nome,))   # PostgreSQL
```

Per un database senza driver incluso basta una funzione che riceve l'URL e restituisce una
connessione DB-API, registrata nel `register()` di un provider:

```python
from urllib.parse import urlsplit

import pymysql

def connect_mysql(url: str) -> pymysql.Connection:
    parti = urlsplit(url)
    return pymysql.connect(host=parti.hostname, user=parti.username, password=parti.password,
                           database=parti.path.lstrip("/"))

class MysqlProvider(ServiceProvider):
    def register(self) -> None:
        Database.register_driver("mysql", connect_mysql,    # DATABASE_URL=mysql://...
                                 requires=("pymysql", "pip install pymysql"))  # controllato all'avvio
```

> Con `sqlite:///:memory:` ogni connessione ha un database **nuovo e vuoto**: due richieste non
> vedono gli stessi dati. Va bene nei test, non in un'applicazione.

### Connessioni asincrone

Negli endpoint `async def` usa **`AsyncConnection`**: stessi metodi di `Connection`, ma con
`await`, così la query non blocca l'event loop (e quindi le altre richieste).

```python
from remige.modules.database import AsyncConnection

class UtenteRepository:
    def __init__(self, db: AsyncConnection) -> None:
        self.db = db

    async def tutti(self) -> list[dict[str, Any]]:
        return await self.db.fetch_all("SELECT id, name FROM users")
```

- La connessione si apre al primo `await` e si chiude a fine scope (`scope_async`).
- PostgreSQL usa il driver asincrono di psycopg; SQLite esegue `sqlite3` in un thread.
- Regola pratica: endpoint `async def` → `AsyncConnection`; endpoint `def` → `Connection`.
  Un driver aggiunto con `register_driver(..., async_driver=...)` vale anche per questa.

### Pool di connessioni

Senza pool, ogni richiesta apre una connessione e la chiude alla fine. Con PostgreSQL in rete
aprirla costa (connessione, autenticazione, TLS): con il **pool** l'applicazione tiene aperte
alcune connessioni e le **presta** alle richieste, che a fine richiesta le restituiscono.

```text
DB_POOL=true
DB_POOL_MIN=1        # connessioni sempre aperte
DB_POOL_MAX=10       # al massimo: oltre, le richieste aspettano una connessione libera
DB_POOL_TIMEOUT=30   # secondi di attesa, poi errore
```

Il codice non cambia: chiedi `Connection` o `AsyncConnection` come sempre.

- Usa `psycopg_pool`, già nell'extra `remige[postgres]`: controlla ogni connessione prima di
  prestarla (scarta quelle cadute, es. dopo un riavvio del server) e le rinnova ogni ora.
- A fine richiesta Remige fa **rollback** prima di restituirla: le modifiche senza commit non
  passano alla richiesta successiva.
- Il pool si apre alla prima richiesta e si chiude con l'applicazione (`app.shutdown()`, o
  `await app.shutdown_async()` per quello asincrono; con `RemigeMiddleware` è automatico).
- Il server non riceve mai più di `DB_POOL_MAX` connessioni da ogni processo: con 4 worker di
  uvicorn e `DB_POOL_MAX=10` sono al massimo 40, da confrontare con `max_connections` di
  PostgreSQL (100 di default).
- SQLite non ha pool: aprire un file locale costa pochissimo. `DB_POOL=true` con SQLite ferma
  l'avvio con un errore chiaro. Per altri database:
  `Database.register_driver(..., pool=..., async_pool=...)`.

### Migrazioni

Le modifiche allo schema si scrivono in migrazioni versionate e si eseguono dal
terminale con `remige migrate`. Tutto è spiegato in [migrazioni.md](migrazioni.md).

### Schema builder

Tabelle, colonne, indici e vincoli in Python, con l'SQL scritto per SQLite o PostgreSQL:
`self.schema` nelle migrazioni, `Schema` dal container altrove. Guida completa in
[schema.md](schema.md).

Com'è organizzato il modulo (cartelle, nomi dei file, dialetti, stub, come aggiungere un
database): [database.md](database.md).

### Import ed export in SQL

`remige db:export` scrive schema e dati in un file SQL, anche **per un altro database**
(`--dialect postgresql` da SQLite, o il contrario); `remige db:import` lo esegue in una
transazione. `migrate --pretend --output` scrive l'SQL delle migrazioni, `schema:import` scrive
una migrazione dalle tabelle che esistono già, `make:seeder --from-table` un seeder con le righe
di una tabella. I file da caricare stanno in `database/imports`, quelli generati in
`database/exports`; `--per-table` scrive un file per tabella. Vedi [dati.md](dati.md).

Per aggiungere un database SQL (driver, dialetto, lettura delle tabelle):
[nuovo-database.md](nuovo-database.md).

### Seeder

I dati iniziali o di prova si scrivono in seeder (`database/seeders/`) e si caricano con
`remige db:seed`, anche subito dopo le migrazioni (`remige migrate --seed`). Vedi
[seeder.md](seeder.md).

## Mail — `remige.modules.mail`

| Chiedi | Scope |
|---|---|
| `Mailer` | `app_singleton` |

```python
self.mailer.send(Message(
    to="ada@example.com",
    subject="Benvenuta",
    text="Ciao Ada!",
    html="<p>Ciao <b>Ada</b>!</p>",                       # facoltativo
    attachments=[Attachment("report.pdf", contenuto, "application/pdf")],
))
```

| `MAIL_DRIVER` | Implementazione |
|---|---|
| `log` (default) | `LogMailer`: scrive l'email nel log, non la invia |
| `smtp` | `SmtpMailer`: invia via SMTP |

| Impostazione | Default |
|---|---|
| `MAIL_HOST` | obbligatoria con `smtp` |
| `MAIL_PORT` | `587` |
| `MAIL_USERNAME` / `MAIL_PASSWORD` | nessuno (niente login) |
| `MAIL_STARTTLS` | `true` |
| `MAIL_SSL` | `false` (connessione SSL diretta, di solito porta 465) |
| `MAIL_FROM` | mittente predefinito |
| `MAIL_INSECURE_LOGIN` | `false`: con un utente, la connessione deve essere cifrata (STARTTLS o SSL) |

Il login senza cifratura è **rifiutato**, perché la password viaggerebbe in chiaro sulla rete.
Per un server di posta locale di sviluppo che lo richiede, imposta `MAIL_INSECURE_LOGIN=true`.

Nei test: `app.instance(Mailer, FakeMailer())`, poi `fake.sent` o `fake.sent_to("ada@example.com")`.

## Storage — `remige.modules.storage`

| Chiedi | Scope |
|---|---|
| `Storage` | `app_singleton` |

```python
self.storage.put("report/gennaio.csv", testo)     # crea le cartelle intermedie
self.storage.get_text("report/gennaio.csv")
self.storage.files("report")                      # ["report/gennaio.csv", ...]
self.storage.delete("report/gennaio.csv")
```

I percorsi sono **relativi** alla cartella dello storage, con `/`. Un percorso che prova a uscirne
(`../segreti`, `/etc/passwd`, un link simbolico verso l'esterno) solleva `UnsafePathError`.

| `STORAGE_DRIVER` | Implementazione |
|---|---|
| `local` (default) | `LocalStorage`: file nella cartella `STORAGE_ROOT` (default `storage`) |
| `memory` | `MemoryStorage`: in memoria, per test e prototipi |

## Archivi zip — `remige.modules.archive`

`ZipArchiver` è una classe concreta: non va registrata, basta lo storage attivo.

```python
self.archiver.create("backup/report.zip", self.storage.files("report"), base="report")
self.archiver.names("backup/report.zip")              # ["gennaio.csv", ...]
self.archiver.extract("backup/report.zip", "ripristino")
```

`extract` è protetto contro i due attacchi classici: i nomi che escono dalla cartella di
destinazione (*zip slip*) e gli archivi che si espandono a dismisura (*zip bomb*, limite
`max_bytes`, default 100 MB). In entrambi i casi solleva `UnsafePathError` senza scrivere nulla.

## Cache — `remige.modules.cache`

| Chiedi | Scope |
|---|---|
| `Cache` | `app_singleton` |

```python
self.cache.set("chiave", valore, ttl=60)          # secondi
self.cache.get("chiave", default=None)
self.cache.remember("cambio", scarica_cambio, ttl=600)   # calcola solo se manca o è scaduto
self.cache.delete("chiave"); self.cache.clear()
```

| Impostazione | Default |
|---|---|
| `CACHE_DRIVER` | `memory` (`MemoryCache`) |
| `CACHE_TTL` | nessuna scadenza |

La cache in memoria vive nel singolo processo. Una cache condivisa tra processi (Redis) si
aggiunge implementando l'interfaccia `Cache`.

## Log — `remige.modules.log`

| Chiedi | Scope |
|---|---|
| `logging.Logger` | `app_singleton` |

È il `logging` della libreria standard, già configurato:

| Impostazione | Default |
|---|---|
| `LOG_NAME` | `APP_NAME`, oppure `app` |
| `LOG_LEVEL` | `INFO` |
| `LOG_FILE` | nessuno: scrive sullo standard error |
| `LOG_FORMAT` | data, livello, nome, messaggio |

Con `LogProvider` attivo, anche `LogMailer` scrive nel log dell'applicazione.

## Aggiungere un'implementazione

Ogni modulo è un'interfaccia: per usare un servizio diverso (Redis per la cache, S3 per lo
storage, un altro database) scrivi una classe che la implementa e registrala al posto di quella
predefinita, in un tuo provider:

```python
class RedisCache(Cache):
    ...

class CacheRedisProvider(ServiceProvider):
    def register(self) -> None:
        self.app.singleton(Cache, RedisCache)
```

I servizi che chiedono `Cache` non cambiano.
