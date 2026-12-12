# Moduli inclusi

Remige include i servizi che servono quasi a ogni applicazione: database, mail, storage, archivi
zip, cache, log, eventi, code, scheduler, password e firme. Usano solo la libreria standard di
Python, quindi non aggiungono dipendenze (l'unica eccezione, facoltativa, è la cifratura), e si
caricano solo quando li usi.

## La stessa forma per tutti

Ogni modulo ha:

- un'**interfaccia** (una classe astratta) da chiedere nel costruttore dei tuoi servizi;
- una o più **implementazioni** pronte, scelte dalle impostazioni;
- un'implementazione **finta o in memoria** per i test;
- un **provider** che lo attiva.

| Modulo | Chiedi nel costruttore | Implementazioni | Guida |
|---|---|---|---|
| `remige.modules.database` | `Connection`, `AsyncConnection` | SQLite, PostgreSQL (`DATABASE_URL`) | [Connessioni e query](../database/getting-started.md) |
| `remige.modules.mail` | `Mailer` | `SmtpMailer`, `LogMailer`, `FakeMailer` | [Mail](mail.md) |
| `remige.modules.storage` | `Storage` | `LocalStorage`, `MemoryStorage` | [Storage](storage.md) |
| `remige.modules.archive` | `ZipArchiver` | zip nello storage | [Storage](storage.md#archivi-zip) |
| `remige.modules.cache` | `Cache` | `MemoryCache` | [Cache](cache.md) |
| `remige.modules.log` | `logging.Logger` | standard error o file | [Log](logging.md) |
| `remige.modules.events` | `Events` | `Events`, `FakeEvents` | [Eventi](events.md) |
| `remige.modules.queue` | `Queue` | `SyncQueue`, `DatabaseQueue`, `FakeQueue` (`QUEUE_DRIVER`) | [Code e job](queues.md) |
| `remige.modules.schedule` | `Schedule` | le attività del metodo `schedule()` dei provider, lanciate da `schedule:run` | [Attività pianificate](scheduling.md) |
| `remige.modules.security` | `Hasher`, `Signer`, `Encrypter` | scrypt, HMAC; AES-GCM con `remige[crypto]` | [Password, firme e cifratura](security.md) |
| `remige.modules.health` | `Health` | i controlli dei moduli presenti e quelli del metodo `health()` dei provider; `remige health`, `/livez`, `/readyz`, `/healthz` | [Salute dell'applicazione](health.md) |

## Attivarli

```python
from remige import DEFAULT_PROVIDERS, Application, DatabaseProvider, MailProvider

app = Application(providers=DEFAULT_PROVIDERS)                    # tutti
app = Application(providers=[DatabaseProvider, MailProvider])     # solo alcuni
app = Application(providers=[*DEFAULT_PROVIDERS, MioProvider])    # tutti più i tuoi
```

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

from remige import DEFAULT_PROVIDERS, Application, Config, transactional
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
                attachments=[Attachment("utenti.zip", self.storage.get(zip_path), "application/zip")],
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
    }
)
app = Application(providers=DEFAULT_PROVIDERS, config=config)

with app.scope():   # un solo scope: il database in memoria vive con la sua connessione
    export = app.resolve(ExportUtenti)
    export.prepara_dati()
    export.esporta_e_invia("capo@example.com")
    export.log.info("Conteggio utenti (dalla cache): %d", export.conta_utenti())

app.shutdown()
```

```text
2026-12-11 09:00:00,000 INFO     esempio: Esportati 3 utenti in export/utenti.csv
2026-12-11 09:00:00,001 INFO     esempio: Email (non inviata, MAIL_DRIVER=log) a capo@example.com — oggetto: Export utenti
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


class CacheRedisProvider(ServiceProvider):
    def register(self) -> None:
        self.app.singleton(Cache, RedisCache)


app = Application(providers=[*DEFAULT_PROVIDERS, CacheRedisProvider])
```

I servizi che chiedono `Cache` non cambiano. Il provider registrato **dopo** vince: vedi
[Service provider](../architecture/providers.md#sostituire-un-servizio-di-un-altro-provider).
