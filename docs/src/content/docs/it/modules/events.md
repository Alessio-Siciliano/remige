---
title: "Eventi"
---

Un utente si registra. Poi bisogna mandargli la mail di benvenuto, aggiornare le statistiche,
e il commerciale vuole una notifica. Senza eventi `register()` fa tutto da solo, e ogni nuovo
"e poi anche..." vuol dire modificarlo di nuovo.

Con gli eventi `register()` dice solo **cosa è successo** ("si è registrato un utente") e va
avanti. Chi è interessato reagisce, ognuno nella sua classe. `register()` non li conosce, e
aggiungere una reazione non lo tocca.

```python
self.events.dispatch(UserRegistered(user_id=user_id, email=email))
```

## Attivarlo

Il modulo è **spento** finché non aggiungi `EventsProvider` ai provider dell'applicazione. In un
progetto creato con `remige new` la lista è `ENABLED_PROVIDERS`, in `bootstrap/app.py`:

```python title="bootstrap/app.py"
from providers.app_provider import AppProvider
from remige import Application, EventsProvider

ENABLED_PROVIDERS = [
    EventsProvider,
    AppProvider,
]

app = Application(providers=ENABLED_PROVIDERS)
```

Con `EventsProvider` puoi chiedere `Events`, i provider possono avere il dizionario
`listen`, e `remige` ha `event:list`, `make:event` e `make:listener`. Senza, un provider con un
dizionario `listen` non vuoto ferma `Application(...)` all'avvio con un messaggio che dice di
aggiungere `EventsProvider` (altrimenti i listener non ascolterebbero niente, in silenzio). I
listener con `queued = True` vogliono anche `QueueProvider`.

## Funzioni

| Funzione | Async | Cosa fa |
|---|---|---|
| `Events(app)` | — | il servizio: si chiede nel costruttore, il container lo crea una volta sola (singleton) |
| `listen(event, listener)` | — | collega `listener` (una classe con `handle(event)`, o una funzione) alla classe `event` e alle sue sottoclassi; lo stesso collegamento due volte conta una |
| `listeners()` | — | tutti i collegamenti, evento per evento: `{Event: [listener, ...]}` (`remige event:list` li mostra) |
| `listeners_for(event)` | — | i listener della classe `event`: prima i suoi, poi quelli dei genitori, ognuno una volta |
| `dispatch(event)` | `dispatch_async` | consegna `event` ai suoi listener, uno dopo l'altro (quelli `after_commit` aspettano il commit, quelli `queued` vanno in coda); un'eccezione arriva al chiamante. `dispatch` solleva `AsyncResourceError` con un listener `async def handle`, `dispatch_async` lo aspetta con `await` |
| `FakeEvents()` | — | per i test: registra gli eventi nella lista `dispatched` invece di eseguire i listener (sia `dispatch` sia `dispatch_async`) |
| `FakeEvents.events(event_class)` | — | gli eventi registrati di quella classe (o delle sottoclassi), per guardarli |
| `FakeEvents.assert_dispatched(event_class, where=None)` | — | controlla che ne sia stato lanciato almeno uno (con `where`, uno per cui restituisce `True`) |
| `FakeEvents.assert_dispatched_times(event_class, times)` | — | controlla che ne siano stati lanciati esattamente `times` |
| `FakeEvents.assert_not_dispatched(event_class)` | — | controlla che non ne sia stato lanciato nessuno |
| `FakeEvents.assert_nothing_dispatched()` | — | controlla che non sia stato lanciato nessun evento |

## Le parole, spiegate semplici

Se non hai mai usato gli eventi, queste sono le cinque parole che incontrerai in questa
pagina:

| Parola | Cos'è | Esempio |
|---|---|---|
| **evento** | una piccola classe con i dati di **una cosa che è successa**. Il nome è al passato | `UserRegistered(user_id=7, email="ada@example.com")` |
| **listener** ("ascoltatore") | una classe con un metodo `handle(event)` che **reagisce** a un evento | `SendWelcomeEmail`, `UpdateStatistics` |
| **dispatch** ("spedire") | lanciare un evento: Remige lo consegna a tutti i listener collegati, uno dopo l'altro | `events.dispatch(UserRegistered(...))` |
| **listen** ("ascolta") | il dizionario che **collega** ogni evento ai suoi listener | `listen = {UserRegistered: [SendWelcomeEmail]}` |
| **`Events`** | il servizio che fa tutto questo: si chiede nel costruttore, come ogni altro | `def __init__(self, events: Events)` |

Un paragone di tutti i giorni: un giornale stampa la notizia (l'**evento**) senza sapere chi
la leggerà; gli abbonati (i **listener**) la leggono e ognuno fa una cosa diversa. Stampare il
giornale è il **dispatch**; l'elenco degli abbonati è **`listen`**.

## Un esempio completo

Un negozio online. Creare un ordine lancia `OrderCreated`; un listener riserva la merce in
magazzino (nella stessa transazione dell'ordine), un altro manda la mail di conferma, ma
**solo quando l'ordine è salvato davvero**. Il secondo ordine fallisce al pagamento: la sua
transazione va in rollback, e nessuna mail parte.

Copia il codice in `app.py` e lancialo con `python app.py`: usa un file SQLite, non serve
altro.

<!-- test: run and compare -->
```python title="app.py"
from dataclasses import dataclass

from remige import Application, Config, DatabaseProvider, EventsProvider, ServiceProvider, transactional
from remige.modules.database import Connection
from remige.modules.events import Events


@dataclass(frozen=True)
class OrderCreated:  # (1)
    order_id: int
    customer: str
    total: float


class ReserveStock:  # (2)
    def __init__(self, db: Connection) -> None:
        self.db = db

    def handle(self, event: OrderCreated) -> None:
        self.db.table("stock_moves").insert({"order_id": event.order_id, "note": "stock reserved"})
        print(f"  warehouse: stock reserved for order {event.order_id}")


class SendConfirmation:
    after_commit = True  # (3)

    def handle(self, event: OrderCreated) -> None:
        print(f"  email to {event.customer}: order of {event.total:.2f} EUR received")


class ShopProvider(ServiceProvider):
    listen = {OrderCreated: [ReserveStock, SendConfirmation]}  # (4)


class Orders:
    def __init__(self, db: Connection, events: Events) -> None:
        self.db = db
        self.events = events

    @transactional(Connection)
    def create(self, customer: str, total: float, payment_ok: bool = True) -> int:
        order_id = self.db.table("orders").insert_get_id({"customer": customer, "total": total})
        self.events.dispatch(OrderCreated(order_id, customer, total))  # (5)
        print("  event dispatched")
        if not payment_ok:
            raise ValueError("payment refused")
        return order_id


app = Application(
    providers=[DatabaseProvider, EventsProvider, ShopProvider],
    config=Config({"DATABASE_URL": "sqlite:///shop.sqlite3"}),
)
with app.scope():
    db = app.resolve(Connection)
    db.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY, customer TEXT, total REAL)")
    db.execute("CREATE TABLE stock_moves (id INTEGER PRIMARY KEY, order_id INTEGER, note TEXT)")
    db.commit()

print("Ada's order:")
with app.scope():
    app.resolve(Orders).create("Ada", 42.5)

print("Bob's order, payment refused:")
with app.scope():
    try:
        app.resolve(Orders).create("Bob", 10.0, payment_ok=False)
    except ValueError as error:
        print(f"  error: {error}")

with app.scope():
    db = app.resolve(Connection)
    print("orders:", db.table("orders").pluck("customer"))
    print("stock moves:", db.table("stock_moves").count())
```

1.  L'**evento**: solo dati, in una dataclass congelata (descrive una cosa già successa,
    nessuno deve cambiarla).
2.  Un **listener**: le sue dipendenze arrivano nel costruttore, come in ogni servizio. Riceve
    la **stessa connessione** di `Orders`, quindi il suo insert fa parte della transazione
    dell'ordine.
3.  `after_commit = True`: dentro un metodo `@transactional` questo listener aspetta il
    commit, e con il rollback non parte proprio.
4.  I collegamenti: `OrderCreated` ha due listener, chiamati in quest'ordine.
5.  Il **dispatch**. `Orders` non sa niente di magazzini né di mail.

```text
Ada's order:
  warehouse: stock reserved for order 1
  event dispatched
  email to Ada: order of 42.50 EUR received
Bob's order, payment refused:
  warehouse: stock reserved for order 2
  event dispatched
  error: payment refused
orders: ['Ada']
stock moves: 1
```

Come leggere l'output:

- per Ada il magazzino reagisce **subito** (dentro la transazione), la mail **alla fine**, dopo
  il commit;
- per Bob anche il magazzino reagisce, ma il rollback annulla sia l'ordine sia il movimento.
  La mail, che aspettava il commit, **non parte mai**: Bob non riceve la conferma di un
  ordine che non esiste.

## Quando usarli

Gli eventi convengono quando **un'azione ha più conseguenze**, e quelle conseguenze non sono
compito dell'azione:

- dopo una registrazione: mail di benvenuto, statistiche, notifica al team;
- dopo un pagamento: fattura, aggiornamento del magazzino, registro di audit;
- dopo un import: svuotare la cache, avvisare chi l'ha lanciato.

Quando la conseguenza è una sola e fa parte dell'azione stessa (salvare le righe dell'ordine,
controllare la disponibilità prima di accettarlo), una normale chiamata di metodo è più
semplice e più chiara. Gli eventi non sono un obiettivo in sé.

## 1. Scrivere un evento

Un evento è una classe con dei dati: una dataclass, meglio se `frozen=True` (nessuno la cambia
dopo averla lanciata). Il nome dice cosa è successo, **al passato**: `UserRegistered`,
`OrderShipped`, `PasswordChanged`.

```python title="app/events/user_registered.py"
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class UserRegistered:
    user_id: int
    email: str
```

`remige make:event` crea il file per te, in `app/events/` (impostazione `EVENTS_PATH`):

```text
$ remige make:event UserRegistered
Created: app/events/user_registered.py
```

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Id, non oggetti</span>


Nell'evento metti gli **id** e i pochi dati che servono ai listener, non oggetti interi o
connessioni. Un listener che ha bisogno di altro lo legge dal database. È anche quello che
permette a un listener di girare [in coda](#6-in-background-queued), dove l'evento viene
salvato come JSON.

</div>
</div>

## 2. Scrivere un listener

Un listener è una classe con un metodo `handle(event)`. Chiede le sue dipendenze nel
costruttore: il container lo crea **al momento dell'evento**, nello scope corrente, quindi
riceve le stesse istanze `scoped` (la stessa connessione, per esempio) del codice che ha
lanciato l'evento.

```python title="app/listeners/send_welcome_email.py"
from app.events.user_registered import UserRegistered
from remige.modules.mail import Mailer, Message


class SendWelcomeEmail:
    def __init__(self, mailer: Mailer) -> None:
        self.mailer = mailer

    def handle(self, event: UserRegistered) -> None:
        self.mailer.send(Message(to=event.email, subject="Welcome!", text="Glad to have you."))
```

`remige make:listener` lo crea in `app/listeners/` (impostazione `LISTENERS_PATH`); con
`--event` il file importa già l'evento e ha `handle` tipizzato:

```text
$ remige make:listener SendWelcomeEmail --event UserRegistered
Created: app/listeners/send_welcome_email.py
Next: add it to the `listen` dictionary of a provider: UserRegistered: [SendWelcomeEmail]
```

Per una reazione piccolissima va bene anche una semplice **funzione** (niente dipendenze,
niente opzioni):

```python
def log_sign_up(event: UserRegistered) -> None:
    print(f"new user: {event.email}")
```

## 3. Collegarli: il dizionario `listen`

I collegamenti si scrivono in un dizionario chiamato `listen`, su **uno qualsiasi** dei tuoi
provider: evento → lista di listener, chiamati in quell'ordine.

```python title="providers/app_provider.py"
from app.events.order_paid import OrderPaid
from app.events.user_registered import UserRegistered
from app.listeners.send_invoice import SendInvoice
from app.listeners.send_welcome_email import SendWelcomeEmail
from app.listeners.update_statistics import UpdateStatistics
from remige import ServiceProvider


class AppProvider(ServiceProvider):
    listen = {
        UserRegistered: [SendWelcomeEmail, UpdateStatistics],
        OrderPaid: [SendInvoice, UpdateStatistics],  # (1)
    }
```

1.  Lo stesso listener può ascoltare più eventi: `handle` riceve quello che è stato lanciato
    (tipizzalo come `UserRegistered | OrderPaid`).

- Più provider possono avere ognuno il suo `listen`: i collegamenti si sommano. In un
  progetto grande ogni area (utenti, ordini, fatturazione) tiene i suoi.
- Il dizionario viene controllato all'avvio dell'applicazione: un listener senza `handle`
  ferma subito `Application(...)`, non al primo evento.
- `EventsProvider` deve essere tra i provider ([Attivarlo](#attivarlo)): se un provider ha
  `listen` e manca, `Application(...)` si ferma subito invece di ignorare i listener.

Si può anche collegare a mano, per esempio nel `boot()` di un provider:

```python
def boot(self) -> None:
    events = self.app.resolve(Events)
    events.listen(UserRegistered, log_sign_up)
```

## 4. Lanciare un evento

Chiedi `Events` nel costruttore e chiama `dispatch` con un'**istanza** dell'evento:

```python title="app/services/sign_up.py"
from remige.modules.events import Events


class SignUp:
    def __init__(self, db: Connection, events: Events) -> None:
        self.db = db
        self.events = events

    @transactional(Connection)
    def register(self, email: str) -> int:
        user_id = self.db.table("users").insert_get_id({"email": email})
        self.events.dispatch(UserRegistered(user_id=user_id, email=email))
        return user_id
```

Cosa fa `dispatch`:

- chiama i listener **uno dopo l'altro, subito** (a meno che siano `after_commit` o `queued`,
  vedi sotto), e torna quando hanno finito;
- se un listener solleva un'eccezione, l'eccezione arriva a chi ha chiamato `dispatch`. Dentro
  `@transactional` vuol dire rollback: l'utente non viene salvato;
- un evento senza listener non è un errore: non succede niente.

## 5. Dopo il commit: `after_commit`

Alcune reazioni devono avvenire **solo se i dati sono stati salvati davvero**: una mail, una
chiamata a un altro servizio, un messaggio in chat. Se la transazione finisce in rollback, la
mail annuncerebbe una cosa che non esiste.

```python title="app/listeners/send_welcome_email.py"
class SendWelcomeEmail:
    after_commit = True

    def handle(self, event: UserRegistered) -> None:
        ...
```

| Dove viene chiamato `dispatch` | Listener senza `after_commit` | Listener con `after_commit = True` |
|---|---|---|
| fuori da una transazione | parte subito | parte subito |
| dentro `@transactional` | parte subito, **dentro** la transazione | aspetta il **commit**, poi parte |
| dentro `@transactional` che finisce in rollback | è partito, e le sue modifiche al database vengono annullate | **non parte mai** |

Con metodi `@transactional` annidati aspetta il commit di quello **più esterno**, quello che
scrive davvero nel database.

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">Perché sul listener e non sul `dispatch`?</span>


Se aspettare il commit dipende da cosa fa il listener (una mail: sì; una riga nella stessa
transazione: no), non da chi lancia l'evento. Scritto sul listener, si decide una volta e
vale ovunque l'evento venga lanciato.

</div>
</div>

## 6. In background: `queued`

Un listener lento (una mail con un server lento, un PDF, una chiamata a un'API esterna) non
deve far aspettare l'utente. Con `queued = True` il listener non gira durante il `dispatch`:
diventa un **job in coda**, e lo esegue un processo a parte, il worker.

```python title="app/listeners/send_welcome_email.py"
class SendWelcomeEmail:
    queued = True
    tries = 3          # fino a 3 tentativi
    backoff = [10, 60] # aspetta 10 s prima del 2°, 60 s prima del 3°
    queue = "emails"   # una coda tutta sua (facoltativo)

    def __init__(self, mailer: Mailer) -> None:
        self.mailer = mailer

    def handle(self, event: UserRegistered) -> None:
        ...

    def failed(self, event: UserRegistered, error: BaseException) -> None:
        ...  # tutti i tentativi sono falliti: avvisa qualcuno
```

- Serve anche `QueueProvider` tra i provider (senza, il primo `dispatch` dell'evento si ferma
  e dice di aggiungerlo) e, in produzione, `QUEUE_DRIVER=database` con `remige queue:work`
  acceso. Tutto sulle code è in [Code e job](queues.md).
- Dentro una transazione va in coda **dopo il commit**, come ogni job: `after_commit` è
  implicito.
- L'evento viene salvato in coda come JSON, quindi i suoi campi devono essere
  [tipi che si possono salvare](queues.md#3-cosa-si-può-mettere-in-un-job): id, testi, numeri,
  date.
- La classe del listener dev'essere importabile (in un modulo, non definita dentro una
  funzione), perché il worker è un altro processo e la ritrova per nome.
- Il worker lo esegue solo se è **ancora un listener di quell'evento** in `listen`: un job non
  può chiamare l'`handle()` di una classe qualunque. Se togli un listener da `listen`, i suoi
  job ancora in coda falliscono ("isn't a listener of UserRegistered") e finiscono tra i
  [job falliti](queues.md#6-job-falliti).

## 7. Famiglie di eventi

Un listener collegato a una classe riceve anche gli eventi delle sue **sottoclassi**. Serve
per una reazione comune a tutta una famiglia:

```python title="providers/app_provider.py"
@dataclass(frozen=True)
class UserEvent:
    user_id: int


@dataclass(frozen=True)
class UserRegistered(UserEvent):
    email: str


@dataclass(frozen=True)
class UserDeleted(UserEvent):
    reason: str


class AppProvider(ServiceProvider):
    listen = {
        UserEvent: [WriteAuditLog],         # riceve UserRegistered E UserDeleted
        UserRegistered: [SendWelcomeEmail], # solo UserRegistered
    }
```

Prima vengono i listener della classe dell'evento, poi quelli delle classi da cui deriva. Un
listener non viene mai chiamato due volte per lo stesso evento.

## 8. Codice async

Nel codice `async` usa `await events.dispatch_async(...)`: i listener con `async def handle`
vengono attesi, gli altri chiamati normalmente.

```python title="app/listeners/notify_slack.py"
class NotifySlack:
    def __init__(self, client: SlackClient) -> None:
        self.client = client

    async def handle(self, event: OrderPaid) -> None:
        await self.client.post(f"order {event.order_id} paid")


async def pay(self, order_id: int) -> None:
    ...
    await self.events.dispatch_async(OrderPaid(order_id=order_id))
```

Un `dispatch` normale con un listener async solleva `AsyncResourceError`, che ti dice di usare
`dispatch_async`: un listener `async` non viene mai saltato in silenzio.

## 9. Vedere tutti i collegamenti: `event:list`

`remige event:list` mostra ogni evento con i suoi listener e le loro opzioni:

```text
$ remige event:list
OrderPaid
  → SendInvoice   (queued)
  → UpdateStatistics
UserRegistered
  → SendWelcomeEmail   (after_commit)
  → UpdateStatistics
```

## 10. Nei test: `FakeEvents`

Per controllare che un'azione lanci l'evento giusto, senza eseguire i listener, sostituisci
`Events` con `FakeEvents`: registra gli eventi invece di consegnarli.

```python
from remige.modules.events import Events, FakeEvents


def test_sign_up_launches_the_event(app: Application) -> None:
    events = FakeEvents()
    with app.override(Events, events), app.scope():
        app.resolve(SignUp).register("ada@example.com")

    events.assert_dispatched(UserRegistered)
    events.assert_dispatched(UserRegistered, lambda e: e.email == "ada@example.com")
    events.assert_dispatched_times(UserRegistered, 1)
    events.assert_not_dispatched(UserDeleted)
    assert events.events(UserRegistered)[0].user_id > 0
```

I controlli sono nella [tabella delle funzioni](#funzioni).

Un listener invece si testa come ogni classe: lo crei con dipendenze finte e chiami `handle`
con un evento.

```python
def test_welcome_email() -> None:
    mailer = FakeMailer()
    SendWelcomeEmail(mailer).handle(UserRegistered(user_id=1, email="ada@example.com"))
    assert mailer.sent_to("ada@example.com")
```

## Comandi

| Comando | Cosa fa |
|---|---|
| `remige make:event NAME [--path FOLDER]` | crea l'evento in `EVENTS_PATH` (default `app/events`) |
| `remige make:listener NAME [--event EVENT] [--path FOLDER]` | crea il listener in `LISTENERS_PATH` (default `app/listeners`); con `--event` importa l'evento da `EVENTS_PATH` |
| `remige event:list` | mostra ogni evento con i suoi listener |

I nomi sono in `CamelCase`; il file è in `snake_case` (`SendWelcomeEmail` →
`send_welcome_email.py`). Un file esistente non viene mai sovrascritto. I file generati
vengono da modelli che puoi sostituire con i tuoi in `stubs/` (`event.stub`, `listener.stub`).
