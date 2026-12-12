# Included modules

Remige includes the services almost every application needs: database, mail, storage, zip
archives, cache, logging, events, queues, the scheduler, passwords and signing. They use only
Python's standard library, so they add no dependencies (the only exception, optional, is
encryption), and **none of them is on until you choose it**: see
[Enabling modules](#enabling-modules).

## The same shape for all

Every module has:

- an **interface** (an abstract class) to ask for in your services' constructors;
- one or more ready-made **implementations**, chosen by the settings;
- a **fake or in-memory** implementation for tests;
- a **provider** that turns it on: until you add it to the application's providers, the
  module is off.

| Module | Ask for in the constructor | Implementations | Guide |
|---|---|---|---|
| `remige.modules.database` | `Connection`, `AsyncConnection` | SQLite, PostgreSQL (`DATABASE_URL`) | [Connections and queries](../database/getting-started.md) |
| `remige.modules.mail` | `Mailer` | transports `SmtpTransport`, `LogTransport`, `FileTransport`, `FailoverTransport`; `FakeMailer` | [Mail](mail.md) |
| `remige.modules.storage` | `Storage` | `LocalStorage`, `MemoryStorage` | [Storage](storage.md) |
| `remige.modules.archive` | `ZipArchiver` | zip files in the storage | [Storage](storage.md#zip-archives) |
| `remige.modules.cache` | `Cache` | `MemoryCache`, `DatabaseCache` | [Cache](cache.md) |
| `remige.modules.log` | `logging.Logger` | standard error or file | [Logging](logging.md) |
| `remige.modules.events` | `Events` | `Events`, `FakeEvents` | [Events](events.md) |
| `remige.modules.queue` | `Queue` | `SyncQueue`, `DatabaseQueue`, `FakeQueue` (`QUEUE_DRIVER`) | [Queues and jobs](queues.md) |
| `remige.modules.schedule` | `Schedule` | the tasks of the providers' `schedule()` method, run by `schedule:run` | [Task scheduling](scheduling.md) |
| `remige.modules.security` | `Hasher`, `Signer`, `Encrypter` | scrypt, HMAC; AES-GCM with `remige[crypto]` | [Passwords, signing and encryption](security.md) |
| `remige.modules.health` | `Health` | the checks of the modules present and those of the providers' `health()` method; `remige health`, `/livez`, `/readyz`, `/healthz` | [Application health](health.md) |

## Enabling modules

**No module is on by itself.** A freshly created Remige application has only the container,
the configuration and the console: no database, no mail, no commands. Each module is turned on
by adding its **provider** to the application's list of providers. That way:

- the application does only what you chose, and you see it in one place;
- `remige --help` shows only the commands of the modules you use;
- at startup only the settings of the modules that are on get checked (a missing `MAIL_HOST`
  doesn't stop an app that sends no email);
- nothing starts "by itself": no check, no task, no lock you didn't ask for.

### Where to add them

In a project created with `remige new` the list is `ENABLED_PROVIDERS`, in `bootstrap/app.py`:

```python title="bootstrap/app.py"
from providers.app_provider import AppProvider
from remige import Application, CacheProvider, DatabaseProvider, MailProvider

ENABLED_PROVIDERS = [
    DatabaseProvider,  # the DATABASE_URL database
    MailProvider,  # email
    CacheProvider,  # the cache
    AppProvider,  # yours: the project's services and commands
]

app = Application(providers=ENABLED_PROVIDERS)
```

`ENABLED_PROVIDERS` is just a Python list: the name is a `remige new` convention, and
`Application(providers=[...])` accepts any list. Keep it where the application is created, so
the `remige` command, the web server, the workers and the tests all use the same modules (the
`conftest.py` created by `remige new` imports it from there).

**The order.** Startup first calls `register()` on every provider, then `boot()` on every
provider: a module can therefore use a service of another module even if it comes earlier in
the list. Order only matters when two providers register the same service: the last one wins.
That's why module providers go first and yours go last: one of your providers can replace a
module's service (see [Adding an implementation](#adding-an-implementation)).

### Each module's provider

| Module | Provider to add | What it adds | Guide |
|---|---|---|---|
| database | `DatabaseProvider` | `Connection`, `AsyncConnection`, `Database`, `Schema`; the migration, seeder, import and export commands | [Connections and queries](../database/getting-started.md#enabling-it) |
| mail | `MailProvider` | `Mailer` | [Mail](mail.md#enabling-it) |
| storage | `StorageProvider` | `Storage` (and so `ZipArchiver`) | [Storage](storage.md#enabling-it) |
| cache | `CacheProvider` | `Cache`; `cache:table`, `cache:clear`, `cache:prune` | [Cache](cache.md#enabling-it) |
| log | `LogProvider` | `logging.Logger`, configured by `LOG_*` | [Logging](logging.md#enabling-it) |
| events | `EventsProvider` | `Events`; the providers' `listen` dict; `event:list`, `make:event`, `make:listener` | [Events](events.md#enabling-it) |
| queue | `QueueProvider` | `Queue`; `queue:*`, `make:job` | [Queues and jobs](queues.md#enabling-it) |
| scheduler | `ScheduleProvider` | `Schedule`, `Scheduler`; the providers' `schedule()` method; `schedule:*` | [Task scheduling](scheduling.md#enabling-it) |
| security | `SecurityProvider` | `Hasher`, `Signer`, `Encrypter`; `key:generate` | [Passwords, signing and encryption](security.md#enabling-it) |
| health | `HealthProvider` | `Health`; the providers' `health()` method; `health`; `health_app()` and `--health-port` | [Application health](health.md#enabling-it) |

Every provider is imported from `remige` (`from remige import MailProvider`). Importing them is
cheap: each module is loaded only when one of its names is used.

### When a module is off

If the code uses a module you haven't turned on, Remige stops with a message saying **which
provider to add, in which file** and where the guide is. The file is the one where you created
the `Application`: Remige remembers it (`app.defined_in`). Remige's messages are in Italian
("non è attivo" means "is not on", "aggiungi" means "add"). It happens in three cases.

**1. A service asks for something from a module that is off**, in its constructor or with
`app.resolve()`:

```python
class Rates:
    def __init__(self, cache: Cache) -> None:  # but CacheProvider isn't among the providers
        self.cache = cache
```

```text
'Cache' è richiesto da 'Rates', ma il modulo cache non è attivo.
Per attivarlo aggiungi CacheProvider ai provider dell'applicazione, in bootstrap/app.py:

    from remige import CacheProvider

    ENABLED_PROVIDERS = [
        ...,
        CacheProvider,
    ]

Guida: https://alessio-siciliano.github.io/remige/it/digging-deeper/cache/
```

The error is a `ServiceNotRegisteredError` and comes when the service is built (at the first
request that uses it, or at startup if a provider builds it in `boot()`). An optional parameter
raises no error: with `cache: Cache | None` the service gets `None`, with
`cache: Cache | None = None` the default stays.

**2. One of your providers uses a module that is off**: it has the `schedule()` method without
`ScheduleProvider`, the `listen` dict without `EventsProvider`, or the `health()` method without
`HealthProvider`. Here the error comes **at startup**, in `Application(...)`: otherwise the tasks
would never run and the listeners would listen to nothing, silently.

```text
AppProvider ha schedule(), ma il modulo scheduler non è attivo.
Per attivarlo aggiungi ScheduleProvider ai provider dell'applicazione, in bootstrap/app.py:
...
```

**3. A module needs another one**, because of how you configured it:

| What | Needs | Error |
|---|---|---|
| `CACHE_DRIVER=database` | `DatabaseProvider` | at startup |
| `QUEUE_DRIVER=database` | `DatabaseProvider` | at startup |
| a task with `without_overlapping()` | `DatabaseProvider` (and the `schedule:table` table) | at startup |
| `schedule.job(...)` | `QueueProvider` | when the task runs |
| a listener with `queued = True` | `QueueProvider` | on `dispatch` |
| `health_app()`, `--health-port` | `HealthProvider` | when you use them |
| `ZipArchiver` | `StorageProvider` | when it is built |

Configuration errors are `ConfigError`s: `remige` shows them as messages, without a traceback.

Some modules instead **adapt** to the ones that are on, without errors: `remige health` checks
only the modules that are on; the scheduler without a database works but remembers nothing
between runs; `LogTransport` (with `MAIL_DRIVER=log`) writes to the application logger if `LogProvider` is there, otherwise
to the `remige.mail` logger.

### Outside a project

The `remige` command looks for the application in `bootstrap/app.py`, `app.py` or `main.py` (or
where `--app` says). If it doesn't find it, it doesn't make one up: in a folder that isn't a
project only `remige new`, `remige --help` and `remige --version` work. See
[Console](../basics/console.md#running-it-with-remige).

Settings are checked at startup: a `DATABASE_URL` without a driver, a missing `MAIL_HOST` or a
wrong `LOG_LEVEL` stop `Application(...)` with a `ConfigError`. All the settings are listed in
[Configuration](../getting-started/configuration.md#all-settings).

## All together

A service exports the users to CSV, compresses them into a zip and sends them by email. It asks
for everything in its constructor, and does not know how it is configured: the database could be
a file or in memory, the email could really be sent or end up in the log. The settings decide.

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


class UsersExport:
    def __init__(
        self,
        db: Connection,          # this request's connection
        storage: Storage,        # where to save the files
        archiver: ZipArchiver,   # for the zip (works on the same Storage)
        mailer: Mailer,          # for the email
        cache: Cache,            # to avoid recomputing the count
        log: logging.Logger,     # the application log
    ) -> None:
        self.db = db
        self.storage = storage
        self.archiver = archiver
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

        zip_path = self.archiver.create("export/users.zip", ["export/users.csv"], base="export")

        self.mailer.send(
            Message(
                to=recipient,
                subject="Users export",
                text=f"Attached is the export of {len(users)} users.",
                attachments=[Attachment.from_storage(zip_path)],  # read from Storage when sending
            )
        )

    def count_users(self) -> int:
        # the first time it runs the query, then for 60 seconds the cache answers
        total: int = self.cache.remember(
            "users:count", lambda: self.db.fetch_value("SELECT count(*) FROM users"), ttl=60
        )
        return total


# in a real project the settings come from .env; here there are no files on disk
config = Config(
    {
        "APP_NAME": "example",
        "DATABASE_URL": "sqlite:///:memory:",
        "STORAGE_DRIVER": "memory",
        "MAIL_DRIVER": "log",   # the email ends up in the log instead of being sent
        "MAIL_FROM": "Example <noreply@example.com>",
    }
)
# the modules it uses: database, storage (for the zip too), mail, cache and logging
providers = [DatabaseProvider, StorageProvider, MailProvider, CacheProvider, LogProvider]
app = Application(providers=providers, config=config)

with app.scope():   # a single scope: the in-memory database lives with its connection
    export = app.resolve(UsersExport)
    export.prepare_data()
    export.export_and_send("boss@example.com")
    export.log.info("User count (from the cache): %d", export.count_users())

app.shutdown()
```

```text
2026-12-11 09:00:00,000 INFO     example: Exported 3 users to export/users.csv
2026-12-11 09:00:00,001 INFO     example: Email (non inviata, MAIL_DRIVER=log)
  Da:         Example <noreply@example.com>
  A:          boss@example.com
  Oggetto:    Users export
  Allegato:   users.zip (application/zip, 169 B)
  Message-ID: <711ab21f603e41fc9029e0a2e5ae432a@example.com>

Attached is the export of 3 users.
2026-12-11 09:00:00,001 INFO     example: User count (from the cache): 3
```

With `MAIL_DRIVER=smtp` and `STORAGE_DRIVER=local` the same code really sends the email and
writes the files to disk.

## Adding an implementation

Every module is an interface: to use a different service (Redis for the cache, S3 for the
storage, another database) write a class that implements it and register it in place of the
included one, in a provider of your own:

```python
import redis

from remige import Config, ServiceProvider
from remige.modules.cache import Cache


class RedisCache(Cache):
    def __init__(self, config: Config) -> None:
        super().__init__(default_ttl=config.get_float("CACHE_TTL", None))
        self.redis = redis.Redis.from_url(config.require("REDIS_URL"))

    # the basic operations, on JSON text: the rest (many, remember, lock, async) is built in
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
    RedisCacheProvider,  # instead of CacheProvider: registers Cache with RedisCache
    AppProvider,
]
```

For the cache, the methods to write are explained in [Cache](cache.md#another-driver).
Services that ask for `Cache` do not change. Here `RedisCacheProvider` takes the place of
`CacheProvider`; if you keep `CacheProvider` too (for the `cache:*` commands), put yours
**after** it: when two providers register the same service the last one wins. See
[Service providers](../architecture/providers.md#replacing-a-service-from-another-provider).
