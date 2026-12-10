# Concetti

## Application, Container, Scope

- **`Application`** — possiede un `Container`, carica i `ServiceProvider` e gestisce la CLI. È
  **istanziabile**: puoi avere più applicazioni isolate nello stesso processo. Apre gli scope e li
  rende attivi nel contesto corrente.
- **`Container`** — registra i servizi **per classe** e li costruisce leggendo i tipi dei
  costruttori (*autowiring*). Contiene solo stato sicuro da condividere: le registrazioni
  (immutabili dopo il bootstrap) e gli `app_singleton`.
- **`Scope`** — rappresenta un singolo contesto di esecuzione (una richiesta, un task, un comando
  CLI). Contiene le istanze `scoped` e le chiude a fine contesto.

## Autowiring

Un servizio dichiara le proprie dipendenze nel costruttore, con i tipi:

```python
class UserService:
    def __init__(self, users: UserRepository, mailer: Mailer) -> None:
        self.users = users
        self.mailer = mailer
```

`app.resolve(UserService)` legge la firma, risolve `UserRepository` e `Mailer` (e le loro
dipendenze, ricorsivamente) e costruisce il servizio. Le regole:

| Parametro | Cosa succede |
|---|---|
| tipo registrato | risolto secondo il suo scope |
| tipo non registrato, parametro con default | riceve il default |
| classe concreta non registrata, senza default | costruita al volo, come `transient` |
| classe astratta / `Protocol` / tipo predefinito non registrato, senza default | `ServiceNotRegisteredError` |
| `X \| None` senza default, con `X` non risolvibile | riceve `None` |
| senza annotazione di tipo | usa il default; senza default `UnresolvableDependencyError` |
| `*args` / `**kwargs` | ignorati |

Le annotazioni vengono risolte nel modulo della classe: definisci le classi a livello di modulo,
non dentro una funzione.

## Registrare i servizi

```python
app.register(Chiave, factory=None, scope="transient")   # forma generale

app.transient(Validatore)
app.scoped(Connessione, lambda: sqlite3.connect("app.db", factory=Connessione))
app.singleton(Mailer, SmtpMailer)        # interfaccia -> implementazione (deve estenderla)
app.instance(Config, config)             # oggetto già pronto: Remige non lo chiude
```

- La **chiave** è sempre una classe, anche astratta o `Protocol`.
- La **factory** può essere una classe o una funzione; i suoi parametri annotati vengono risolti
  dal container, come quelli di un costruttore:

```python
def crea_client(config: Config) -> ClientHttp:
    return ClientHttp(base_url=config.api_url)

app.singleton(ClientHttp, crea_client)
```

- Si possono chiedere nel costruttore anche `Application`, `Container` e `ConsoleApp`.

## I tre scope

| Scope | Durata | Dove vive l'istanza |
|---|---|---|
| `transient` | ricreata a ogni `resolve` | da nessuna parte (usa e getta) |
| `scoped` | per il contesto corrente | nello `Scope` del `contextvar` |
| `app_singleton` | per l'`Application` | nel `Container` (con lock) |

- `transient`: validator, DTO, oggetti *stateless*.
- `scoped`: connessioni DB, sessioni, *unit of work*, utente corrente.
- `app_singleton`: client HTTP, logger, cache, configurazione.

### Errori sugli scope

- **`ScopeMismatchError`** — un `app_singleton` che dipende (anche indirettamente) da un servizio
  `scoped`. Terrebbe viva la connessione della prima richiesta e la condividerebbe con tutte le
  altre: è il bug classico dei container, e Remige lo blocca.
- **`CircularDependencyError`** — `A` chiede `B` che chiede `A`. Il messaggio mostra la catena.
- **`NoActiveScopeError`** — si risolve un servizio `scoped` fuori da uno scope.

## Service provider

Ogni area dell'applicazione (database, mail, cache, ...) ha il proprio provider:

```python
class NegozioProvider(ServiceProvider):
    def register(self) -> None:
        self.app.scoped(Connessione, crea_connessione)

    def boot(self) -> None:
        self.app.console.add(ImportaProdottiCommand)

app = Application(providers=[NegozioProvider, MailProvider])
```

1. `register()` di **tutti** i provider: solo registrazioni, senza risolvere servizi;
2. `boot()` di **tutti** i provider: qui tutti i servizi sono disponibili.

Un provider aggiunto dopo con `app.register_provider(...)` fa subito `register()` e `boot()`.

## Perché `contextvars` e non un Singleton globale

Un Singleton globale condivide lo stato tra tutte le richieste: due task asincroni o due thread
finirebbero per usare la stessa connessione, con *race condition* e *leak* tra richieste.

Remige mette lo **scope attivo** in un `ContextVar`. Alla creazione di ogni task asincrono il
contesto viene **copiato**, e i `ContextVar` sono già isolati per thread: così ogni contesto ha il
proprio scope e le proprie istanze `scoped`.

> **Punto chiave:** il `Container` è condiviso, ma lo stato `scoped` **non** vive sul Container —
> vive nello `Scope` puntato dal `contextvar`. È questa separazione a rendere l'isolamento reale.

## Ciclo di vita di uno scope

```python
with app.scope():                         # 1. apre lo scope e setta il contextvar
    db = app.resolve(Connessione)         # 2. crea l'istanza scoped (una sola per questo scope)
    service = app.resolve(UserService)    # 3. riceve la stessa connessione
# 4. all'uscita: close() delle risorse scoped + reset del contextvar
```

Scorciatoie:

```python
app.run_in_context(func, *args)              # sync
await app.run_in_context_async(coro, *args)  # async
```

Dove non c'è un costruttore (un endpoint a funzione, uno script), `resolve(Tipo)` prende il
servizio dallo scope attivo:

```python
from remige import resolve

def endpoint() -> dict[str, int]:
    return {"utenti": resolve(UserService).conta()}
```

## Teardown

- Le risorse `scoped` che espongono `close()` vengono chiuse a fine scope, in ordine inverso di
  creazione. Gli errori di chiusura vengono loggati (logger `remige`) ma non propagati.
- Gli `app_singleton` sopravvivono agli scope e vengono chiusi con `app.shutdown()`. Gli oggetti
  registrati con `app.instance(...)` non vengono chiusi: li possiede chi li ha creati.
- **Chiusure asincrone** (driver async, `redis.asyncio`, ...): `app.scope_async()` e
  `await app.shutdown_async()` attendono `aclose()` (preferito) o `close()` se è una coroutine. Le
  versioni sincrone non possono attenderle: registrano un warning e lasciano la risorsa aperta.
- Con `RemigeMiddleware` entrambe le cose sono automatiche (scope async per richiesta,
  `shutdown_async()` allo spegnimento del server).

## Sostituire un servizio nei test

`app.override(Tipo, oggetto)` sostituisce un servizio **solo dentro il blocco `with`**: chi lo
chiede (anche indirettamente, via autowiring) riceve l'oggetto finto. All'uscita torna quello vero.

```python
class FakeMailer:
    def __init__(self) -> None:
        self.inviate: list[str] = []

    def send(self, to: str, subject: str, body: str) -> None:
        self.inviate.append(to)

def test_registrazione_manda_la_mail(app: Application) -> None:
    finto = FakeMailer()
    with app.override(Mailer, finto), app.scope():
        app.resolve(Registrazione).registra("ada@example.com")
    assert finto.inviate == ["ada@example.com"]
```

- L'oggetto mantiene lo scope del servizio originale, quindi `@transactional` continua a
  funzionare (es. una `Connection` di test).
- Remige non lo chiude e non lo mette in cache: lo possiede il test.
- Se il tipo non è un `Protocol`, l'oggetto deve esserne un'istanza (`TypeError` altrimenti).
