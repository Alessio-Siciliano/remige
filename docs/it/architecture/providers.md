# Service provider

I service provider sono il posto in cui l'applicazione **si configura**: ogni area (database,
mail, pagamenti, il tuo dominio) ha il suo provider, che registra i servizi nel container e
aggiunge i comandi. Anche i moduli inclusi in Remige sono provider.

## Scrivere un provider

Un provider è una sottoclasse di `ServiceProvider`, con due metodi facoltativi:

```python title="providers/negozio_provider.py"
from remige import ServiceProvider


class NegozioProvider(ServiceProvider):
    def register(self) -> None:
        self.app.singleton(Pagamenti, StripePagamenti)
        self.app.scoped(Carrello, crea_carrello)

    def boot(self) -> None:
        self.app.console.add(ChiudiOrdiniCommand)
```

`self.app` è l'`Application`; `self.app.config` sono le [impostazioni](../getting-started/configuration.md).

### `register()`: solo registrazioni

`register()` dice al container **come** costruire i servizi, senza crearli. Qui non si risolve
niente: un altro provider potrebbe non aver ancora registrato quello che ti serve.

### `boot()`: tutto è disponibile

`boot()` viene chiamato dopo il `register()` di **tutti** i provider: ora ogni servizio è
registrato, e si può usare. È il posto per aggiungere comandi, controllare le impostazioni o
preparare qualcosa all'avvio.

```python
class ReportProvider(ServiceProvider):
    def register(self) -> None:
        self.app.singleton(Esportatore)

    def boot(self) -> None:
        if self.app.config.get_str("APP_ENV", "local") == "production":
            self.app.config.require("REPORT_BUCKET")  # ConfigError all'avvio, se manca
        self.app.console.add(EsportaReportCommand)
```

## Registrare i provider

I provider si passano all'`Application`, nell'ordine in cui vanno caricati:

```python title="bootstrap/app.py"
from remige import DEFAULT_PROVIDERS, Application

app = Application(providers=[*DEFAULT_PROVIDERS, NegozioProvider, ReportProvider])
```

L'avvio fa:

1. `register()` di ogni provider, nell'ordine della lista;
2. `boot()` di ogni provider, nello stesso ordine.

Un provider registrato più tardi, con `app.register_provider(MioProvider)`, esegue subito sia
`register()` sia `boot()`.

### Sostituire un servizio di un altro provider

Se due provider registrano la stessa chiave, vince l'**ultimo**. Così un tuo provider può
sostituire un'implementazione inclusa:

```python
class CacheRedisProvider(ServiceProvider):
    def register(self) -> None:
        self.app.singleton(Cache, RedisCache)   # al posto della MemoryCache inclusa


app = Application(providers=[*DEFAULT_PROVIDERS, CacheRedisProvider])
```

Vedi [Moduli inclusi](../digging-deeper/modules.md#aggiungere-unimplementazione).

## I provider inclusi

| Provider | Registra | Guida |
|---|---|---|
| `DatabaseProvider` | `Connection`, `AsyncConnection`, `Database`, `Schema` e i comandi del database | [Database](../database/getting-started.md) |
| `MailProvider` | `Mailer` | [Mail](../digging-deeper/mail.md) |
| `StorageProvider` | `Storage` | [Storage](../digging-deeper/storage.md) |
| `CacheProvider` | `Cache` | [Cache](../digging-deeper/cache.md) |
| `LogProvider` | `logging.Logger` | [Log](../digging-deeper/logging.md) |
| `EventsProvider` | `Events` e i comandi `event:list`, `make:event`, `make:listener` | [Eventi](../digging-deeper/events.md) |
| `QueueProvider` | `Queue` e i comandi `queue:*`, `make:job` | [Code e job](../digging-deeper/queues.md) |
| `ScheduleProvider` | `Schedule`, `Scheduler` e i comandi `schedule:*` | [Attività pianificate](../digging-deeper/scheduling.md) |

`DEFAULT_PROVIDERS` li contiene tutti:

```python
from remige import DEFAULT_PROVIDERS, Application, DatabaseProvider, MailProvider

app = Application(providers=DEFAULT_PROVIDERS)                    # tutti
app = Application(providers=[DatabaseProvider, MailProvider])     # solo alcuni
app = Application(providers=[*DEFAULT_PROVIDERS, MioProvider])    # tutti più i tuoi
```

## Come organizzarli

- Un provider per **area**, non per classe: `NegozioProvider`, `PagamentiProvider`,
  `ReportProvider`.
- In un progetto piccolo basta un `AppProvider`.
- Le classi concrete non vanno registrate: il provider contiene solo quello che il container non
  può indovinare (interfacce, factory, scope diversi da `transient`).
