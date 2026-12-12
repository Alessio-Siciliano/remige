# Included modules

Remige includes the services almost every application needs: database, mail, storage, zip
archives, cache, logging, events, queues, the scheduler, passwords and signing. They use only
Python's standard library, so they add no dependencies (the only exception, optional, is
encryption), and they are loaded only when you use them.

## The same shape for all

Every module has:

- an **interface** (an abstract class) to ask for in your services' constructors;
- one or more ready-made **implementations**, chosen by the settings;
- a **fake or in-memory** implementation for tests;
- a **provider** that activates it.

| Module | Ask for in the constructor | Implementations | Guide |
|---|---|---|---|
| `remige.modules.database` | `Connection`, `AsyncConnection` | SQLite, PostgreSQL (`DATABASE_URL`) | [Connections and queries](../database/getting-started.md) |
| `remige.modules.mail` | `Mailer` | `SmtpMailer`, `LogMailer`, `FakeMailer` | [Mail](mail.md) |
| `remige.modules.storage` | `Storage` | `LocalStorage`, `MemoryStorage` | [Storage](storage.md) |
| `remige.modules.archive` | `ZipArchiver` | zip files in the storage | [Storage](storage.md#zip-archives) |
| `remige.modules.cache` | `Cache` | `MemoryCache` | [Cache](cache.md) |
| `remige.modules.log` | `logging.Logger` | standard error or file | [Logging](logging.md) |
| `remige.modules.events` | `Events` | `Events`, `FakeEvents` | [Events](events.md) |
| `remige.modules.queue` | `Queue` | `SyncQueue`, `DatabaseQueue`, `FakeQueue` (`QUEUE_DRIVER`) | [Queues and jobs](queues.md) |
| `remige.modules.schedule` | `Schedule` | the tasks of the providers' `schedule()` method, run by `schedule:run` | [Task scheduling](scheduling.md) |
| `remige.modules.security` | `Hasher`, `Signer`, `Encrypter` | scrypt, HMAC; AES-GCM with `remige[crypto]` | [Passwords, signing and encryption](security.md) |
| `remige.modules.health` | `Health` | the checks of the modules present and those of the providers' `health()` method; `remige health`, `/livez`, `/readyz`, `/healthz` | [Application health](health.md) |

## Activating them

```python
from remige import DEFAULT_PROVIDERS, Application, DatabaseProvider, MailProvider

app = Application(providers=DEFAULT_PROVIDERS)                    # all of them
app = Application(providers=[DatabaseProvider, MailProvider])     # only some
app = Application(providers=[*DEFAULT_PROVIDERS, MyProvider])     # all plus yours
```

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

from remige import DEFAULT_PROVIDERS, Application, Config, transactional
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
                attachments=[Attachment("users.zip", self.storage.get(zip_path), "application/zip")],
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
    }
)
app = Application(providers=DEFAULT_PROVIDERS, config=config)

with app.scope():   # a single scope: the in-memory database lives with its connection
    export = app.resolve(UsersExport)
    export.prepare_data()
    export.export_and_send("boss@example.com")
    export.log.info("User count (from the cache): %d", export.count_users())

app.shutdown()
```

```text
2026-12-11 09:00:00,000 INFO     example: Exported 3 users to export/users.csv
2026-12-11 09:00:00,001 INFO     example: Email (non inviata, MAIL_DRIVER=log) a boss@example.com — oggetto: Users export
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
from typing import Any

import redis

from remige import Config, ServiceProvider
from remige.modules.cache import Cache


class RedisCache(Cache):
    def __init__(self, config: Config) -> None:
        self.redis = redis.Redis.from_url(config.require("REDIS_URL"))

    def get(self, key: str, default: Any = None) -> Any: ...
    def set(self, key: str, value: Any, ttl: float | None = None) -> None: ...
    def delete(self, key: str) -> bool: ...
    def clear(self) -> None: ...


class RedisCacheProvider(ServiceProvider):
    def register(self) -> None:
        self.app.singleton(Cache, RedisCache)


app = Application(providers=[*DEFAULT_PROVIDERS, RedisCacheProvider])
```

Services that ask for `Cache` do not change. The provider registered **later** wins: see
[Service providers](../architecture/providers.md#replacing-a-service-from-another-provider).
