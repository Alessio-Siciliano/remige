---
title: "Moduli inclusi"
---

Remige include i servizi che servono quasi a ogni applicazione: database, mail, storage, cache,
log, eventi, code, scheduler, password e firme. Usano solo la libreria standard di Python,
quindi non aggiungono dipendenze (l'unica eccezione, facoltativa, è la cifratura), e **nessuno
è acceso finché non lo scegli tu**: vedi [Attivare i moduli](#attivare-i-moduli).

## La stessa forma per tutti

Ogni modulo ha:

- un'**interfaccia** (una classe astratta) da chiedere nel costruttore dei tuoi servizi;
- una o più **implementazioni** pronte, scelte dalle impostazioni;
- un'implementazione **finta o in memoria** per i test;
- un **provider** che lo attiva: finché non lo aggiungi ai provider dell'applicazione, il
  modulo è spento.

Lo storage fa eccezione: è una classe sola che lavora su una cartella, e nei test usa una
cartella temporanea ([Storage](storage.md#nei-test)). Anche gli archivi: due funzioni da
importare e chiamare, senza provider né impostazioni ([Archivi](archives.md)).

| Modulo | Chiedi nel costruttore | Implementazioni | Guida |
|---|---|---|---|
| `remige.modules.database` | `Connection`, `AsyncConnection` | SQLite, PostgreSQL (`DATABASE_URL`) | [Connessioni e query](../database/getting-started.md) |
| `remige.modules.mail` | `Mailer` | trasporti `SmtpTransport`, `LogTransport`, `FileTransport`, `FailoverTransport`; `FakeMailer` | [Mail](mail.md) |
| `remige.modules.storage` | `Storage` | una cartella su disco (`STORAGE_ROOT`) | [Storage](storage.md) |
| `remige.modules.archive` | niente: importa `create_archive`, `extract_archive` | `.zip` (con password: `remige[zip-password]`), `.tar`, `.tar.gz`, `.tar.bz2`, `.tar.xz` | [Archivi](archives.md) |
| `remige.modules.cache` | `Cache` | `MemoryCache`, `DatabaseCache` | [Cache](cache.md) |
| `remige.modules.log` | `logging.Logger` | standard output o file | [Log](logging.md) |
| `remige.modules.events` | `Events` | `Events`, `FakeEvents` | [Eventi](events.md) |
| `remige.modules.queue` | `Queue` | `QUEUE_DRIVER=sync` (esegue il job subito) o `database` (lo esegue `remige queue:work`); `FakeQueue` nei test | [Code e job](queues.md) |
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
| storage | `StorageProvider` | `Storage` | [Storage](storage.md#attivarlo) |
| cache | `CacheProvider` | `Cache`; `cache:table`, `cache:clear`, `cache:prune` | [Cache](cache.md#attivarla) |
| eventi | `EventsProvider` | `Events`; il dizionario `listen` dei provider; `event:list`, `make:event`, `make:listener` | [Eventi](events.md#attivarlo) |
| coda | `QueueProvider` | `Queue`; `queue:*`, `make:job` | [Code e job](queues.md#attivarlo) |
| scheduler | `ScheduleProvider` | `Schedule`; il metodo `schedule()` dei provider; `schedule:*` | [Attività pianificate](scheduling.md#attivarlo) |
| sicurezza | `SecurityProvider` | `Hasher`, `Signer`, `Encrypter`; `key:generate` | [Password, firme e cifratura](security.md#attivarlo) |
| salute | `HealthProvider` | `Health`; il metodo `health()` dei provider; `health`; `health_app()` e `--health-port` | [Salute dell'applicazione](health.md#attivarlo) |

Il log non è un modulo: è sempre acceso, e `logging.Logger` si può chiedere sempre
([Log](logging.md#sempre-acceso)).

Tutti i provider si importano da `remige` (`from remige import MailProvider`). Importarli
costa poco: ogni modulo si carica solo quando si usa uno dei suoi nomi.

### Quando un modulo non è attivo

Se il codice usa un modulo che non hai acceso, Remige si ferma con un messaggio che dice
**quale provider aggiungere, in quale file** e dov'è la guida. Il file è quello in cui hai
creato l'`Application`: Remige se lo ricorda (`app.defined_in`). Succede in tre casi.

**1. Un servizio chiede qualcosa di un modulo spento**, nel costruttore o con `app.resolve()`:

```python title="app/services/rates.py"
class Rates:
    def __init__(self, cache: Cache) -> None:  # ma CacheProvider non è tra i provider
        self.cache = cache
```

```text
'Cache' is required by 'Rates', but the cache module is not active.
To turn it on, add CacheProvider to the application's providers, in bootstrap/app.py:

    from remige import CacheProvider

    ENABLED_PROVIDERS = [
        ...,
        CacheProvider,
    ]

Guide: https://alessio-siciliano.github.io/remige/modules/cache/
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
AppProvider has schedule(), but the scheduler module is not active.
To turn it on, add ScheduleProvider to the application's providers, in bootstrap/app.py:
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

Gli errori di configurazione sono dei `ConfigError`, con un messaggio che dice cosa fare, senza
traceback: `Error: ...` se arrivano all'avvio, una riga `ERROR` nel log se arrivano durante un
comando.

Alcuni moduli invece **si adattano** a quelli accesi, senza errori: `remige health` controlla
solo i moduli attivi; lo scheduler senza database funziona ma non ricorda niente tra un giro e
l'altro.

### Fuori da un progetto

Il comando `remige` cerca l'applicazione in `bootstrap/app.py`, `app.py` o `main.py` (o dove
dice `--app`). Se non la trova non ne inventa una: in una cartella che non è un progetto
funzionano solo `remige new`, `remige --help` e `remige --version`. Vedi
[Comandi](console.md#eseguirlo-con-remige).

Le impostazioni si controllano all'avvio: un `DATABASE_URL` senza driver, `MAIL_HOST` mancante o
un `LOG_LEVEL` sbagliato fermano `Application(...)` con un `ConfigError`. Tutte le impostazioni
sono in [Configurazione](../getting-started/configuration.md#tutte-le-impostazioni).

## Tutti insieme

Un servizio esporta gli utenti in CSV e invia il file per email. Chiede tutto
nel costruttore, e non sa come è configurato: il database potrebbe essere un file o in memoria,
l'email potrebbe partire davvero o finire nel log. Lo decidono le impostazioni.

<!-- test: run -->
```python title="example.py"
import logging

from remige import (
    Application,
    CacheProvider,
    Config,
    DatabaseProvider,
    MailProvider,
    StorageProvider,
    transactional,
)
from remige.modules.cache import Cache
from remige.modules.database import Connection
from remige.modules.mail import Attachment, Mailer, Message
from remige.modules.storage import Storage


class UsersExport:
    def __init__(
        self,
        db: Connection,          # la connessione di questa richiesta
        storage: Storage,        # dove salvare i file
        mailer: Mailer,          # per l'email
        cache: Cache,            # per non ricalcolare il conteggio
        log: logging.Logger,     # il log dell'applicazione
    ) -> None:
        self.db = db
        self.storage = storage
        self.mailer = mailer
        self.cache = cache
        self.log = log

    @transactional(Connection)
    def prepare_data(self) -> None:
        self.db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT, email TEXT)")
        for name in ("Ada", "Alan", "Grace"):
            self.db.insert("users", {"name": name, "email": f"{name.lower()}@example.com"})

    def export_and_send(self, recipient: str) -> None:
        users = self.db.fetch_all("SELECT name, email FROM users ORDER BY id")

        rows = ["name;email", *(f"{u['name']};{u['email']}" for u in users)]
        self.storage.put("export/users.csv", "\n".join(rows))
        self.log.info("Exported %d users to export/users.csv", len(users))

        self.mailer.send(
            Message(
                to=recipient,
                subject="Users export",
                text=f"Attached is the export of {len(users)} users.",
                attachments=[Attachment.from_storage("export/users.csv")],  # letto dallo Storage all'invio
            )
        )

    def count_users(self) -> int:
        # la prima volta esegue la query, poi per 60 secondi risponde la cache
        total: int = self.cache.remember(
            "users:count", lambda: self.db.fetch_value("SELECT count(*) FROM users"), ttl=60
        )
        return total


# in un progetto vero le impostazioni arrivano da .env; qui il database è in memoria
config = Config(
    {
        "APP_NAME": "example",
        "DATABASE_URL": "sqlite:///:memory:",
        "MAIL_DRIVER": "log",   # l'email finisce nel log invece di partire
        "MAIL_FROM": "Example <noreply@example.com>",
    }
)
# i moduli che usa: database, storage, mail e cache; il log è sempre acceso
providers = [DatabaseProvider, StorageProvider, MailProvider, CacheProvider]
app = Application(providers=providers, config=config)

with app.scope():   # un solo scope: il database in memoria vive con la sua connessione
    export = app.resolve(UsersExport)
    export.prepare_data()
    export.export_and_send("boss@example.com")
    export.log.info("User count (from the cache): %d", export.count_users())

app.shutdown()
```

```text
2026-12-11 09:00:00,000 INFO     example: Exported 3 users to export/users.csv
2026-12-11 09:00:00,001 INFO     example: Email (not sent, MAIL_DRIVER=log)
  From:       Example <noreply@example.com>
  To:         boss@example.com
  Subject:    Users export
  Attachment: users.csv (text/csv, 76 B)
  Message-ID: <711ab21f603e41fc9029e0a2e5ae432a@example.com>

Attached is the export of 3 users.
2026-12-11 09:00:00,001 INFO     example: User count (from the cache): 3
```

Il CSV finisce in `storage/export/users.csv`. Con `MAIL_DRIVER=smtp` lo stesso codice invia
l'email davvero.

## Aggiungere un'implementazione

Ogni modulo è un'interfaccia: per usare un servizio diverso (Redis per la cache, un altro
database) scrivi una classe che la implementa e registrala al posto di quella inclusa, in un tuo
provider:

```python title="providers/redis_cache_provider.py"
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


class RedisCacheProvider(ServiceProvider):
    def register(self) -> None:
        self.app.singleton(Cache, RedisCache)


ENABLED_PROVIDERS = [
    RedisCacheProvider,  # al posto di CacheProvider: registra Cache con RedisCache
    AppProvider,
]
```

Per la cache, i metodi da scrivere sono spiegati in [Cache](cache.md#un-altro-driver). I
servizi che chiedono `Cache` non cambiano. Qui `RedisCacheProvider` prende il posto di
`CacheProvider`; se tieni anche `CacheProvider` (per i comandi `cache:*`), metti il tuo
**dopo**: se due provider registrano lo stesso servizio vince l'ultimo. Vedi
[Service provider](../under-the-hood/providers.md#sostituire-un-servizio-di-un-altro-provider).
