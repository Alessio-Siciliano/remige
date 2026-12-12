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

I provider si passano all'`Application`, nell'ordine in cui vanno caricati. In un progetto
creato con `remige new` la lista si chiama `ENABLED_PROVIDERS` e sta in `bootstrap/app.py`:
contiene i provider dei moduli di Remige che usi (qui il database) e i tuoi.

```python title="bootstrap/app.py"
from remige import Application, DatabaseProvider

ENABLED_PROVIDERS = [
    DatabaseProvider,  # un modulo di Remige
    NegozioProvider,   # i tuoi
    ReportProvider,
]

app = Application(providers=ENABLED_PROVIDERS)
```

Nessun modulo di Remige è acceso da solo: se un servizio chiede `Database` e `DatabaseProvider`
non è nella lista, l'avvio si ferma con un messaggio che dice quale provider aggiungere e in
quale file. Vedi [Attivare i moduli](../digging-deeper/modules.md#attivare-i-moduli).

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


app = Application(providers=[CacheProvider, CacheRedisProvider])
```

`CacheRedisProvider` viene dopo `CacheProvider`, quindi la sua `Cache` vince. Per questo i
provider dei moduli vanno prima dei tuoi.

Vedi [Moduli inclusi](../digging-deeper/modules.md#aggiungere-unimplementazione).

## I provider inclusi

| Provider | Registra | Guida |
|---|---|---|
| `DatabaseProvider` | `Connection`, `AsyncConnection`, `Database`, `Schema` e i comandi del database | [Database](../database/getting-started.md) |
| `MailProvider` | `Mailer` | [Mail](../digging-deeper/mail.md) |
| `StorageProvider` | `Storage` | [Storage](../digging-deeper/storage.md) |
| `CacheProvider` | `Cache` e i comandi `cache:*` | [Cache](../digging-deeper/cache.md) |
| `LogProvider` | `logging.Logger` | [Log](../digging-deeper/logging.md) |
| `EventsProvider` | `Events` e i comandi `event:list`, `make:event`, `make:listener` | [Eventi](../digging-deeper/events.md) |
| `QueueProvider` | `Queue` e i comandi `queue:*`, `make:job` | [Code e job](../digging-deeper/queues.md) |
| `ScheduleProvider` | `Schedule`, `Scheduler` e i comandi `schedule:*` | [Attività pianificate](../digging-deeper/scheduling.md) |
| `SecurityProvider` | `Hasher`, `Signer`, `Encrypter` e il comando `key:generate` | [Password, firme e cifratura](../digging-deeper/security.md) |
| `HealthProvider` | `Health` e il comando `health` | [Salute dell'applicazione](../digging-deeper/health.md) |

**Nessuno è attivo da solo**: ognuno c'è solo se lo metti nella lista. Si importano tutti da
`remige`, e importarli non carica niente finché non li usi.

```python
from remige import Application, DatabaseProvider, MailProvider

app = Application(providers=[DatabaseProvider, MailProvider])               # solo questi due
app = Application(providers=[DatabaseProvider, MailProvider, MioProvider])  # più i tuoi
app = Application()                                                         # nessun modulo
```

## Come organizzarli

- Un provider per **area**, non per classe: `NegozioProvider`, `PagamentiProvider`,
  `ReportProvider`.
- In un progetto piccolo basta un `AppProvider`.
- Le classi concrete non vanno registrate: il provider contiene solo quello che il container non
  può indovinare (interfacce, factory, scope diversi da `transient`).
