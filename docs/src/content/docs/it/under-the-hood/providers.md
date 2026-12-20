---
title: "Service provider"
---

I service provider sono il posto in cui l'applicazione **si configura**: ogni area (database,
mail, pagamenti, il tuo dominio) ha il suo provider, che registra i servizi nel container e
aggiunge i comandi. Anche i moduli inclusi in Remige sono provider.

## Perché i provider?

Le tue classi normali (`Catalog`, `SignUp`, `UserRepository`) non hanno bisogno di configurazione:
il [container](container.md) le costruisce da solo. Alcune cose, però, vanno configurate quando
l'applicazione parte:

- dire al container quale implementazione usare per un'interfaccia (`Payments` →
  `StripePayments`), o come aprire una connessione leggendo `.env`;
- registrare i comandi CLI (`remige catalog:add`), i listener degli eventi, le attività
  pianificate o i controlli di salute.

Invece di riempire `bootstrap/app.py` con tutta questa configurazione, la raggruppi in un
**service provider** (`providers/app_provider.py` in un progetto creato con `remige new`). Anche
ogni modulo incluso (`DatabaseProvider`, `MailProvider`, `CacheProvider`, ...) è un provider:
aggiungerlo a `ENABLED_PROVIDERS` in `bootstrap/app.py` accende quel modulo.

<!-- test: translated -->
```text
Application(providers=[DatabaseProvider, MailProvider, AppProvider])
 │
 ├─ 1. register() di tutti i provider   (dice al container come costruire i servizi; non crea ancora nulla)
 │     ├── DatabaseProvider.register()
 │     ├── MailProvider.register()
 │     └── AppProvider.register()
 │
 └─ 2. boot() di tutti i provider       (tutti i servizi sono registrati; aggiunge comandi, controlla impostazioni)
       ├── DatabaseProvider.boot()
       ├── MailProvider.boot()
       └── AppProvider.boot()
```

Eseguire tutti i `register()` prima di tutti i `boot()` fa sì che il `boot()` di un provider possa
usare tranquillamente un servizio registrato da un altro provider, anche se viene dopo nella lista.

## Scrivere un provider

Un provider è una sottoclasse di `ServiceProvider`, con due metodi facoltativi:

```python title="providers/shop_provider.py"
from remige import ServiceProvider


class ShopProvider(ServiceProvider):
    def register(self) -> None:
        self.app.singleton(Payments, StripePayments)
        self.app.scoped(Cart, make_cart)

    def boot(self) -> None:
        self.app.console.add(CloseOrdersCommand)
```

`self.app` è l'`Application`; `self.app.config` sono le [impostazioni](../getting-started/configuration.md).

### `register()`: solo registrazioni

`register()` dice al container **come** costruire i servizi, senza crearli. Qui non si risolve
niente: un altro provider potrebbe non aver ancora registrato quello che ti serve.

### `boot()`: tutto è disponibile

`boot()` viene chiamato dopo il `register()` di **tutti** i provider: ora ogni servizio è
registrato, e si può usare. È il posto per aggiungere comandi, controllare le impostazioni o
preparare qualcosa all'avvio.

```python title="providers/report_provider.py"
class ReportProvider(ServiceProvider):
    def register(self) -> None:
        self.app.singleton(Exporter)

    def boot(self) -> None:
        if self.app.config.get_str("APP_ENV", "local") == "production":
            self.app.config.require("REPORT_BUCKET")  # ConfigError all'avvio, se manca
        self.app.console.add(ExportReportCommand)
```

## Registrare i provider

I provider si passano all'`Application`, nell'ordine in cui vanno caricati. In un progetto
creato con `remige new` la lista si chiama `ENABLED_PROVIDERS` e sta in `bootstrap/app.py`:
contiene i provider dei moduli di Remige che usi (qui il database) e i tuoi.

```python title="bootstrap/app.py"
from remige import Application, DatabaseProvider

ENABLED_PROVIDERS = [
    DatabaseProvider,  # un modulo di Remige
    ShopProvider,      # i tuoi
    ReportProvider,
]

app = Application(providers=ENABLED_PROVIDERS)
```

Nessun modulo di Remige è acceso da solo: se un servizio chiede `Database` e `DatabaseProvider`
non è nella lista, l'avvio si ferma con un messaggio che dice quale provider aggiungere e in
quale file. Vedi [Attivare i moduli](../modules/index.md#attivare-i-moduli).

L'avvio fa:

1. `register()` di ogni provider, nell'ordine della lista;
2. `boot()` di ogni provider, nello stesso ordine.

Un provider registrato più tardi, con `app.register_provider(MyProvider)`, esegue subito sia
`register()` sia `boot()`.

### Sostituire un servizio di un altro provider

Se due provider registrano la stessa chiave, vince l'**ultimo**. Così un tuo provider può
sostituire un'implementazione inclusa:

```python title="providers/redis_cache_provider.py"
class RedisCacheProvider(ServiceProvider):
    def register(self) -> None:
        self.app.singleton(Cache, RedisCache)   # al posto della MemoryCache inclusa


app = Application(providers=[CacheProvider, RedisCacheProvider])
```

`RedisCacheProvider` viene dopo `CacheProvider`, quindi la sua `Cache` vince. Per questo i
provider dei moduli vanno prima dei tuoi.

Vedi [Moduli inclusi](../modules/index.md#aggiungere-unimplementazione).

## I provider inclusi

| Provider | Registra | Guida |
|---|---|---|
| `DatabaseProvider` | `Connection`, `AsyncConnection`, `Database`, `Schema` e i comandi del database | [Database](../database/getting-started.md) |
| `MailProvider` | `Mailer` | [Mail](../modules/mail.md) |
| `StorageProvider` | `Storage` | [Storage](../modules/storage.md) |
| `CacheProvider` | `Cache` e i comandi `cache:*` | [Cache](../modules/cache.md) |
| `EventsProvider` | `Events` e i comandi `event:list`, `make:event`, `make:listener` | [Eventi](../modules/events.md) |
| `QueueProvider` | `Queue` e i comandi `queue:*`, `make:job` | [Code e job](../modules/queues.md) |
| `ScheduleProvider` | `Schedule`, `Scheduler` e i comandi `schedule:*` | [Attività pianificate](../modules/scheduling.md) |
| `SecurityProvider` | `Hasher`, `Signer`, `Encrypter` e il comando `key:generate` | [Password, firme e cifratura](../modules/security.md) |
| `HealthProvider` | `Health` e il comando `health` | [Salute dell'applicazione](../modules/health.md) |

**Nessuno è attivo da solo**: ognuno c'è solo se lo metti nella lista. Si importano tutti da
`remige`, e importarli non carica niente finché non li usi.

```python
from remige import Application, DatabaseProvider, MailProvider

app = Application(providers=[DatabaseProvider, MailProvider])              # solo questi due
app = Application(providers=[DatabaseProvider, MailProvider, MyProvider])  # più i tuoi
app = Application()                                                        # nessun modulo
```

## Come organizzarli

- Un provider per **area**, non per classe: `ShopProvider`, `PaymentsProvider`,
  `ReportProvider`.
- In un progetto piccolo basta un `AppProvider`.
- Le classi concrete non vanno registrate: il provider contiene solo quello che il container non
  può indovinare (interfacce, factory, scope diversi da `transient`).
