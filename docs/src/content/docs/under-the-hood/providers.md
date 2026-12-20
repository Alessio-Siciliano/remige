---
title: "Service providers"
---

Service providers are where the application **configures itself**: every area (database, mail,
payments, your domain) has its own provider, which registers services in the container and adds
commands. The modules included in Remige are providers too.

## Why providers?

Your plain classes (`Catalog`, `SignUp`, `UserRepository`) need no setup: the
[container](container.md) builds them on its own. Some things, however, must be configured when
the application starts:

- telling the container which implementation to use for an interface (`Payments` →
  `StripePayments`), or how to open a connection from `.env`;
- registering CLI commands (`remige catalog:add`), event listeners, scheduled tasks or health
  checks.

Instead of crowding `bootstrap/app.py` with all that setup, you group it into a **service
provider** (`providers/app_provider.py` in a project created with `remige new`). Each built-in
module (`DatabaseProvider`, `MailProvider`, `CacheProvider`, ...) is a provider too: adding it to
`ENABLED_PROVIDERS` in `bootstrap/app.py` turns that module on.

<!-- test: translated -->
```text
Application(providers=[DatabaseProvider, MailProvider, AppProvider])
 │
 ├─ 1. register() on every provider   (tells the container how to build services; nothing created yet)
 │     ├── DatabaseProvider.register()
 │     ├── MailProvider.register()
 │     └── AppProvider.register()
 │
 └─ 2. boot() on every provider       (all services are registered; adds commands, checks settings)
       ├── DatabaseProvider.boot()
       ├── MailProvider.boot()
       └── AppProvider.boot()
```

Running every `register()` before every `boot()` means a provider's `boot()` can safely use a
service registered by another provider, even one listed after it.

## Writing a provider

A provider is a subclass of `ServiceProvider`, with two optional methods:

```python title="providers/shop_provider.py"
from remige import ServiceProvider


class ShopProvider(ServiceProvider):
    def register(self) -> None:
        self.app.singleton(Payments, StripePayments)
        self.app.scoped(Cart, make_cart)

    def boot(self) -> None:
        self.app.console.add(CloseOrdersCommand)
```

`self.app` is the `Application`; `self.app.config` holds the [settings](../getting-started/configuration.md).

### `register()`: registrations only

`register()` tells the container **how** to build services, without creating them. Nothing is
resolved here: another provider may not have registered what you need yet.

### `boot()`: everything is available

`boot()` is called after the `register()` of **every** provider: now every service is registered
and can be used. It is the place to add commands, check settings or prepare something at
startup.

```python title="providers/report_provider.py"
class ReportProvider(ServiceProvider):
    def register(self) -> None:
        self.app.singleton(Exporter)

    def boot(self) -> None:
        if self.app.config.get_str("APP_ENV", "local") == "production":
            self.app.config.require("REPORT_BUCKET")  # ConfigError at startup, if missing
        self.app.console.add(ExportReportCommand)
```

## Registering providers

Providers are passed to the `Application`, in the order they should be loaded. In a project
created with `remige new` the list is called `ENABLED_PROVIDERS` and lives in `bootstrap/app.py`:
it holds the providers of the Remige modules you use (here the database) and your own.

```python title="bootstrap/app.py"
from remige import Application, DatabaseProvider

ENABLED_PROVIDERS = [
    DatabaseProvider,  # a Remige module
    ShopProvider,      # yours
    ReportProvider,
]

app = Application(providers=ENABLED_PROVIDERS)
```

No Remige module is on by itself: if a service asks for `Database` and `DatabaseProvider` isn't in
the list, startup stops with a message saying which provider to add and in which file. See
[Enabling modules](../modules/index.md#enabling-modules).

Startup does:

1. `register()` on every provider, in list order;
2. `boot()` on every provider, in the same order.

A provider registered later, with `app.register_provider(MyProvider)`, runs both `register()`
and `boot()` right away.

### Replacing a service from another provider

If two providers register the same key, the **last** one wins. This way one of your providers can
replace an included implementation:

```python title="providers/redis_cache_provider.py"
class RedisCacheProvider(ServiceProvider):
    def register(self) -> None:
        self.app.singleton(Cache, RedisCache)   # instead of the included MemoryCache


app = Application(providers=[CacheProvider, RedisCacheProvider])
```

`RedisCacheProvider` comes after `CacheProvider`, so its `Cache` wins. That's why the modules'
providers go before yours.

See [Included modules](../modules/index.md#adding-an-implementation).

## Included providers

| Provider | Registers | Guide |
|---|---|---|
| `DatabaseProvider` | `Connection`, `AsyncConnection`, `Database`, `Schema` and the database commands | [Database](../database/getting-started.md) |
| `MailProvider` | `Mailer` | [Mail](../modules/mail.md) |
| `StorageProvider` | `Storage` | [Storage](../modules/storage.md) |
| `CacheProvider` | `Cache` and the `cache:*` commands | [Cache](../modules/cache.md) |
| `EventsProvider` | `Events` and the `event:list`, `make:event`, `make:listener` commands | [Events](../modules/events.md) |
| `QueueProvider` | `Queue` and the `queue:*`, `make:job` commands | [Queues and jobs](../modules/queues.md) |
| `ScheduleProvider` | `Schedule`, `Scheduler` and the `schedule:*` commands | [Task scheduling](../modules/scheduling.md) |
| `SecurityProvider` | `Hasher`, `Signer`, `Encrypter` and the `key:generate` command | [Passwords, signing and encryption](../modules/security.md) |
| `HealthProvider` | `Health` and the `health` command | [Application health](../modules/health.md) |

**None is on by itself**: each one is there only if you put it in the list. They're all imported
from `remige`, and importing them loads nothing until you use them.

```python
from remige import Application, DatabaseProvider, MailProvider

app = Application(providers=[DatabaseProvider, MailProvider])              # only these two
app = Application(providers=[DatabaseProvider, MailProvider, MyProvider])  # plus yours
app = Application()                                                        # no modules
```

## How to organize them

- One provider per **area**, not per class: `ShopProvider`, `PaymentsProvider`,
  `ReportProvider`.
- In a small project a single `AppProvider` is enough.
- Concrete classes do not need to be registered: the provider only contains what the container
  cannot guess (interfaces, factories, scopes other than `transient`).
