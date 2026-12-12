# Moduli inclusi

Remige include i servizi che servono quasi a ogni applicazione: database, mail, storage, archivi
zip, cache, log, eventi, code, scheduler, password e firme. Usano solo la libreria standard di
Python, quindi non aggiungono dipendenze (l'unica eccezione, facoltativa, è la cifratura), e
**nessuno è acceso finché non lo scegli tu**: vedi [Attivare i moduli](#attivare-i-moduli).

## La stessa forma per tutti

Ogni modulo ha:

- un'**interfaccia** (una classe astratta) da chiedere nel costruttore dei tuoi servizi;
- una o più **implementazioni** pronte, scelte dalle impostazioni;
- un'implementazione **finta o in memoria** per i test;
- un **provider** che lo attiva: finché non lo aggiungi ai provider dell'applicazione, il
  modulo è spento.

| Modulo | Chiedi nel costruttore | Implementazioni | Guida |
|---|---|---|---|
| `remige.modules.database` | `Connection`, `AsyncConnection` | SQLite, PostgreSQL (`DATABASE_URL`) | [Connessioni e query](../database/getting-started.md) |
| `remige.modules.mail` | `Mailer` | trasporti `SmtpTransport`, `LogTransport`, `FileTransport`, `FailoverTransport`; `FakeMailer` | [Mail](mail.md) |
| `remige.modules.storage` | `Storage` | `LocalStorage`, `MemoryStorage` | [Storage](storage.md) |
| `remige.modules.archive` | `ZipArchiver` | zip nello storage | [Storage](storage.md#archivi-zip) |
| `remige.modules.cache` | `Cache` | `MemoryCache`, `DatabaseCache` | [Cache](cache.md) |
| `remige.modules.log` | `logging.Logger` | standard error o file | [Log](logging.md) |
| `remige.modules.events` | `Events` | `Events`, `FakeEvents` | [Eventi](events.md) |
| `remige.modules.queue` | `Queue` | `SyncQueue`, `DatabaseQueue`, `FakeQueue` (`QUEUE_DRIVER`) | [Code e job](queues.md) |
| `remige.modules.schedule` | `Schedule` | le attività del metodo `schedule()` dei provider, lanciate da `schedule:run` | [Attività pianificate](scheduling.md) |
| `remige.modules.security` | `Hasher`, `Signer`, `Encrypter` | scrypt, HMAC; AES-GCM con `remige[crypto]` | [Password, firme e cifratura](security.md) |
| `remige.modules.health` | `Health` | i controlli dei moduli presenti e quelli del metodo `health()` dei provider; `remige health`, `/livez`, `/readyz`, `/healthz` | [Salute dell'applicazione](health.md) |

## Attivare i moduli

**Nessun modulo è acceso da solo.** Un'applicazione Remige appena creata ha solo il container,
la configurazione e la console: niente database, niente mail, niente comandi. Ogni modulo si
accende aggiungendo il suo **provider** alla lista dei provider dell'applicazione. Così:

- l'applicazione fa solo quello che hai scelto, e lo vedi in un posto solo;
- `remige --help` mostra solo i comandi dei moduli che usi;
- all'avvio si controllano solo le impostazioni dei moduli accesi (un `MAIL_HOST` mancante
  non ferma un'app che non manda email);
- niente parte "da solo": nessun controllo, nessuna attività, nessun lucchetto che non hai
  chiesto.

### Dove si aggiungono

In un progetto creato con `remige new` la lista è `ENABLED_PROVIDERS`, in `bootstrap/app.py`:

```python title="bootstrap/app.py"
from providers.app_provider import AppProvider
from remige import Application, CacheProvider, DatabaseProvider, MailProvider

ENABLED_PROVIDERS = [
    DatabaseProvider,  # il database di DATABASE_URL
    MailProvider,  # le email
    CacheProvider,  # la cache
    AppProvider,  # il tuo: i servizi e i comandi del progetto
]

app = Application(providers=ENABLED_PROVIDERS)
```

`ENABLED_PROVIDERS` è solo una lista Python: il nome è una convenzione di `remige new`, e
`Application(providers=[...])` accetta qualsiasi lista. Mettila dove nasce l'applicazione, così
il comando `remige`, il server web, i worker e i test usano gli stessi moduli (il `conftest.py`
creato da `remige new` la importa da lì).

**L'ordine.** Prima l'avvio chiama `register()` di tutti i provider, poi `boot()` di tutti: un
modulo può quindi usare un servizio di un altro modulo anche se viene prima nella lista.
L'ordine conta solo quando due provider registrano lo stesso servizio: vince l'ultimo. Per
questo i provider dei moduli vanno all'inizio e i tuoi in fondo: un tuo provider può
sostituire un servizio di un modulo (vedi [Aggiungere un'implementazione](#aggiungere-unimplementazione)).

### Il provider di ogni modulo

| Modulo | Provider da aggiungere | Cosa aggiunge | Guida |
|---|---|---|---|
| database | `DatabaseProvider` | `Connection`, `AsyncConnection`, `Database`, `Schema`; i comandi delle migrazioni, dei seeder, di import ed export | [Connessioni e query](../database/getting-started.md#attivarlo) |
| mail | `MailProvider` | `Mailer` | [Mail](mail.md#attivarlo) |
| storage | `StorageProvider` | `Storage` (e quindi `ZipArchiver`) | [Storage](storage.md#attivarlo) |
| cache | `CacheProvider` | `Cache`; `cache:table`, `cache:clear`, `cache:prune` | [Cache](cache.md#attivarla) |
| log | `LogProvider` | `logging.Logger`, configurato da `LOG_*` | [Log](logging.md#attivarlo) |
| eventi | `EventsProvider` | `Events`; il dizionario `listen` dei provider; `event:list`, `make:event`, `make:listener` | [Eventi](events.md#attivarlo) |
| coda | `QueueProvider` | `Queue`; `queue:*`, `make:job` | [Code e job](queues.md#attivarlo) |
| scheduler | `ScheduleProvider` | `Schedule`, `Scheduler`; il metodo `schedule()` dei provider; `schedule:*` | [Attività pianificate](scheduling.md#attivarlo) |
| sicurezza | `SecurityProvider` | `Hasher`, `Signer`, `Encrypter`; `key:generate` | [Password, firme e cifratura](security.md#attivarlo) |
| salute | `HealthProvider` | `Health`; il metodo `health()` dei provider; `health`; `health_app()` e `--health-port` | [Salute dell'applicazione](health.md#attivarlo) |

Tutti i provider si importano da `remige` (`from remige import MailProvider`). Importarli
costa poco: ogni modulo si carica solo quando si usa uno dei suoi nomi.

### Quando un modulo non è attivo

Se il codice usa un modulo che non hai acceso, Remige si ferma con un messaggio che dice
**quale provider aggiungere, in quale file** e dov'è la guida. Il file è quello in cui hai
creato l'`Application`: Remige se lo ricorda (`app.defined_in`). Succede in tre casi.

**1. Un servizio chiede qualcosa di un modulo spento**, nel costruttore o con `app.resolve()`:

```python
class Cambi:
    def __init__(self, cache: Cache) -> None:  # ma CacheProvider non è tra i provider
        self.cache = cache
```

```text
'Cache' è richiesto da 'Cambi', ma il modulo cache non è attivo.
Per attivarlo aggiungi CacheProvider ai provider dell'applicazione, in bootstrap/app.py:

    from remige import CacheProvider

    ENABLED_PROVIDERS = [
        ...,
        CacheProvider,
    ]

Guida: https://alessio-siciliano.github.io/remige/it/digging-deeper/cache/
```

L'errore è un `ServiceNotRegisteredError` e arriva quando il servizio viene costruito (alla
prima richiesta che lo usa, o all'avvio se un provider lo costruisce nel `boot()`). Un
parametro facoltativo non dà errore: con `cache: Cache | None` il servizio riceve `None`, con
`cache: Cache | None = None` resta il default.

**2. Un tuo provider usa un modulo spento**: ha il metodo `schedule()` senza
`ScheduleProvider`, il dizionario `listen` senza `EventsProvider`, o il metodo `health()` senza
`HealthProvider`. Qui l'errore arriva **all'avvio**, in `Application(...)`: senza, le attività
non partirebbero mai e i listener non ascolterebbero niente, in silenzio.

```text
AppProvider ha schedule(), ma il modulo scheduler non è attivo.
Per attivarlo aggiungi ScheduleProvider ai provider dell'applicazione, in bootstrap/app.py:
...
```

**3. Un modulo ne vuole un altro**, per come l'hai configurato:

| Cosa | Vuole | Errore |
|---|---|---|
| `CACHE_DRIVER=database` | `DatabaseProvider` | all'avvio |
| `QUEUE_DRIVER=database` | `DatabaseProvider` | all'avvio |
| un'attività con `without_overlapping()` | `DatabaseProvider` (e la tabella di `schedule:table`) | all'avvio |
| `schedule.job(...)` | `QueueProvider` | quando l'attività parte |
| un listener con `queued = True` | `QueueProvider` | al `dispatch` |
| `health_app()`, `--health-port` | `HealthProvider` | quando li usi |
| `ZipArchiver` | `StorageProvider` | quando viene costruito |

Gli errori di configurazione sono dei `ConfigError`: `remige` li mostra come messaggi, senza
traceback.

Alcuni moduli invece **si adattano** a quelli accesi, senza errori: `remige health` controlla
solo i moduli attivi; lo scheduler senza database funziona ma non ricorda niente tra un giro e
l'altro; `LogTransport` (con `MAIL_DRIVER=log`) scrive nel logger dell'applicazione se c'è `LogProvider`, altrimenti nel
logger `remige.mail`.

### Fuori da un progetto

Il comando `remige` cerca l'applicazione in `bootstrap/app.py`, `app.py` o `main.py` (o dove
dice `--app`). Se non la trova non ne inventa una: in una cartella che non è un progetto
funzionano solo `remige new`, `remige --help` e `remige --version`. Vedi
[Console](../basics/console.md#eseguirlo-con-remige).

Le impostazioni si controllano all'avvio: un `DATABASE_URL` senza driver, `MAIL_HOST` mancante o
un `LOG_LEVEL` sbagliato fermano `Application(...)` con un `ConfigError`. Tutte le impostazioni
sono in [Configurazione](../getting-started/configuration.md#tutte-le-impostazioni).

## Tutti insieme

Un servizio esporta gli utenti in CSV, li comprime in uno zip e li invia per email. Chiede tutto
nel costruttore, e non sa come è configurato: il database potrebbe essere un file o in memoria,
l'email potrebbe partire davvero o finire nel log. Lo decidono le impostazioni.

<!-- test: esegui -->
```python
import logging

from remige import (
    Application,
    CacheProvider,
    Config,
    DatabaseProvider,
    LogProvider,
    MailProvider,
    StorageProvider,
    transactional,
)
from remige.modules.archive import ZipArchiver
from remige.modules.cache import Cache
from remige.modules.database import Connection
from remige.modules.mail import Attachment, Mailer, Message
from remige.modules.storage import Storage


class ExportUtenti:
    def __init__(
        self,
        db: Connection,          # la connessione di questa richiesta
        storage: Storage,        # dove salvare i file
        archiver: ZipArchiver,   # per lo zip (lavora sullo stesso Storage)
        mailer: Mailer,          # per l'email
        cache: Cache,            # per non ricalcolare il conteggio
        log: logging.Logger,     # il log dell'applicazione
    ) -> None:
        self.db = db
        self.storage = storage
        self.archiver = archiver
        self.mailer = mailer
        self.cache = cache
        self.log = log

    @transactional(Connection)
    def prepara_dati(self) -> None:
        self.db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT, email TEXT)")
        for nome in ("Ada", "Alan", "Grace"):
            self.db.insert("users", {"name": nome, "email": f"{nome.lower()}@example.com"})

    def esporta_e_invia(self, destinatario: str) -> None:
        utenti = self.db.fetch_all("SELECT name, email FROM users ORDER BY id")

        righe = ["nome;email", *(f"{u['name']};{u['email']}" for u in utenti)]
        self.storage.put("export/utenti.csv", "\n".join(righe))
        self.log.info("Esportati %d utenti in export/utenti.csv", len(utenti))

        zip_path = self.archiver.create("export/utenti.zip", ["export/utenti.csv"], base="export")

        self.mailer.send(
            Message(
                to=destinatario,
                subject="Export utenti",
                text=f"In allegato l'export di {len(utenti)} utenti.",
                attachments=[Attachment.from_storage(zip_path)],  # letto dallo Storage all'invio
            )
        )

    def conta_utenti(self) -> int:
        # la prima volta esegue la query, poi per 60 secondi risponde la cache
        totale: int = self.cache.remember(
            "utenti:conteggio", lambda: self.db.fetch_value("SELECT count(*) FROM users"), ttl=60
        )
        return totale


# in un progetto vero le impostazioni arrivano da .env; qui niente file sul disco
config = Config(
    {
        "APP_NAME": "esempio",
        "DATABASE_URL": "sqlite:///:memory:",
        "STORAGE_DRIVER": "memory",
        "MAIL_DRIVER": "log",   # l'email finisce nel log invece di partire
        "MAIL_FROM": "Esempio <noreply@example.com>",
    }
)
# i moduli che usa: database, storage (anche per lo zip), mail, cache e log
providers = [DatabaseProvider, StorageProvider, MailProvider, CacheProvider, LogProvider]
app = Application(providers=providers, config=config)

with app.scope():   # un solo scope: il database in memoria vive con la sua connessione
    export = app.resolve(ExportUtenti)
    export.prepara_dati()
    export.esporta_e_invia("capo@example.com")
    export.log.info("Conteggio utenti (dalla cache): %d", export.conta_utenti())

app.shutdown()
```

```text
2026-12-11 09:00:00,000 INFO     esempio: Esportati 3 utenti in export/utenti.csv
2026-12-11 09:00:00,001 INFO     esempio: Email (non inviata, MAIL_DRIVER=log)
  Da:         Esempio <noreply@example.com>
  A:          capo@example.com
  Oggetto:    Export utenti
  Allegato:   utenti.zip (application/zip, 171 B)
  Message-ID: <15c4c404110947b99235fcabc22e3e59@example.com>

In allegato l'export di 3 utenti.
2026-12-11 09:00:00,001 INFO     esempio: Conteggio utenti (dalla cache): 3
```

Con `MAIL_DRIVER=smtp` e `STORAGE_DRIVER=local` lo stesso codice invia l'email davvero e scrive
i file su disco.

## Aggiungere un'implementazione

Ogni modulo è un'interfaccia: per usare un servizio diverso (Redis per la cache, S3 per lo
storage, un altro database) scrivi una classe che la implementa e registrala al posto di quella
inclusa, in un tuo provider:

```python
import redis

from remige import Config, ServiceProvider
from remige.modules.cache import Cache


class RedisCache(Cache):
    def __init__(self, config: Config) -> None:
        super().__init__(default_ttl=config.get_float("CACHE_TTL", None))
        self.redis = redis.Redis.from_url(config.require("REDIS_URL"))

    # le operazioni di base, su testo JSON: il resto (many, remember, lock, async) c'è già
    def _read(self, keys: list[str], now: float) -> dict[str, str]: ...
    def _write(self, items: dict[str, str], expires_at: float | None) -> None: ...
    def _add(self, key: str, text: str, expires_at: float | None, now: float) -> bool: ...
    def _increment(self, key: str, by: int, expires_at: float | None, now: float) -> int: ...
    def _delete(self, key: str, text: str | None = None) -> bool: ...
    def _clear(self) -> None: ...
    def _prune(self, now: float) -> int: ...


class CacheRedisProvider(ServiceProvider):
    def register(self) -> None:
        self.app.singleton(Cache, RedisCache)


ENABLED_PROVIDERS = [
    CacheRedisProvider,  # al posto di CacheProvider: registra Cache con RedisCache
    AppProvider,
]
```

Per la cache, i metodi da scrivere sono spiegati in [Cache](cache.md#un-altro-driver). I
servizi che chiedono `Cache` non cambiano. Qui `CacheRedisProvider` prende il posto di
`CacheProvider`; se tieni anche `CacheProvider` (per i comandi `cache:*`), metti il tuo
**dopo**: se due provider registrano lo stesso servizio vince l'ultimo. Vedi
[Service provider](../architecture/providers.md#sostituire-un-servizio-di-un-altro-provider).
