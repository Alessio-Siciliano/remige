# Service providers

Service providers are where the application **configures itself**: every area (database, mail,
payments, your domain) has its own provider, which registers services in the container and adds
commands. The modules included in Remige are providers too.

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

```python
class ReportProvider(ServiceProvider):
    def register(self) -> None:
        self.app.singleton(Exporter)

    def boot(self) -> None:
        if self.app.config.get_str("APP_ENV", "local") == "production":
            self.app.config.require("REPORT_BUCKET")  # ConfigError at startup, if missing
        self.app.console.add(ExportReportCommand)
```

## Registering providers

Providers are passed to the `Application`, in the order they should be loaded:

```python title="bootstrap/app.py"
from remige import DEFAULT_PROVIDERS, Application

app = Application(providers=[*DEFAULT_PROVIDERS, ShopProvider, ReportProvider])
```

Startup does:

1. `register()` on every provider, in list order;
2. `boot()` on every provider, in the same order.

A provider registered later, with `app.register_provider(MyProvider)`, runs both `register()`
and `boot()` right away.

### Replacing a service from another provider

If two providers register the same key, the **last** one wins. This way one of your providers can
replace an included implementation:

```python
class RedisCacheProvider(ServiceProvider):
    def register(self) -> None:
        self.app.singleton(Cache, RedisCache)   # instead of the included MemoryCache


app = Application(providers=[*DEFAULT_PROVIDERS, RedisCacheProvider])
```

See [Included modules](../digging-deeper/modules.md#adding-an-implementation).

## Included providers

| Provider | Registers | Guide |
|---|---|---|
| `DatabaseProvider` | `Connection`, `AsyncConnection`, `Database`, `Schema` and the database commands | [Database](../database/getting-started.md) |
| `MailProvider` | `Mailer` | [Mail](../digging-deeper/mail.md) |
| `StorageProvider` | `Storage` | [Storage](../digging-deeper/storage.md) |
| `CacheProvider` | `Cache` | [Cache](../digging-deeper/cache.md) |
| `LogProvider` | `logging.Logger` | [Logging](../digging-deeper/logging.md) |
| `EventsProvider` | `Events` and the `event:list`, `make:event`, `make:listener` commands | [Events](../digging-deeper/events.md) |
| `QueueProvider` | `Queue` and the `queue:*`, `make:job` commands | [Queues and jobs](../digging-deeper/queues.md) |
| `ScheduleProvider` | `Schedule`, `Scheduler` and the `schedule:*` commands | [Task scheduling](../digging-deeper/scheduling.md) |

`DEFAULT_PROVIDERS` contains all of them:

```python
from remige import DEFAULT_PROVIDERS, Application, DatabaseProvider, MailProvider

app = Application(providers=DEFAULT_PROVIDERS)                    # all of them
app = Application(providers=[DatabaseProvider, MailProvider])     # only some
app = Application(providers=[*DEFAULT_PROVIDERS, MyProvider])     # all plus yours
```

## How to organize them

- One provider per **area**, not per class: `ShopProvider`, `PaymentsProvider`,
  `ReportProvider`.
- In a small project a single `AppProvider` is enough.
- Concrete classes do not need to be registered: the provider only contains what the container
  cannot guess (interfaces, factories, scopes other than `transient`).
