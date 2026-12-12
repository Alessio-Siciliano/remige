# Eventi

Un utente si registra. Poi bisogna mandargli la mail di benvenuto, aggiornare le statistiche,
e il commerciale vuole una notifica. Senza eventi `registra()` fa tutto da solo, e ogni nuovo
"e poi anche..." vuol dire modificarlo di nuovo.

Con gli eventi `registra()` dice solo **cosa è successo** ("si è registrato un utente") e va
avanti. Chi è interessato reagisce, ognuno nella sua classe. `registra()` non li conosce, e
aggiungere una reazione non lo tocca.

```python
self.events.dispatch(UtenteRegistrato(utente_id=utente_id, email=email))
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

## Le parole, spiegate semplici

Se non hai mai usato gli eventi, queste sono le cinque parole che incontrerai in questa
pagina:

| Parola | Cos'è | Esempio |
|---|---|---|
| **evento** | una piccola classe con i dati di **una cosa che è successa**. Il nome è al passato | `UtenteRegistrato(utente_id=7, email="ada@example.com")` |
| **listener** ("ascoltatore") | una classe con un metodo `handle(evento)` che **reagisce** a un evento | `MandaMailDiBenvenuto`, `AggiornaStatistiche` |
| **dispatch** ("spedire") | lanciare un evento: Remige lo consegna a tutti i listener collegati, uno dopo l'altro | `events.dispatch(UtenteRegistrato(...))` |
| **listen** ("ascolta") | il dizionario che **collega** ogni evento ai suoi listener | `listen = {UtenteRegistrato: [MandaMailDiBenvenuto]}` |
| **`Events`** | il servizio che fa tutto questo: si chiede nel costruttore, come ogni altro | `def __init__(self, events: Events)` |

Un paragone di tutti i giorni: un giornale stampa la notizia (l'**evento**) senza sapere chi
la leggerà; gli abbonati (i **listener**) la leggono e ognuno fa una cosa diversa. Stampare il
giornale è il **dispatch**; l'elenco degli abbonati è **`listen`**.

## Un esempio completo

Un negozio online. Creare un ordine lancia `OrdineCreato`; un listener riserva la merce in
magazzino (nella stessa transazione dell'ordine), un altro manda la mail di conferma, ma
**solo quando l'ordine è salvato davvero**. Il secondo ordine fallisce al pagamento: la sua
transazione va in rollback, e nessuna mail parte.

Copia il codice in `app.py` e lancialo con `python app.py`: usa un file SQLite, non serve
altro.

<!-- test: esegui e confronta -->
```python title="app.py"
from dataclasses import dataclass

from remige import Application, Config, DatabaseProvider, EventsProvider, ServiceProvider, transactional
from remige.modules.database import Connection
from remige.modules.events import Events


@dataclass(frozen=True)
class OrdineCreato:  # (1)!
    ordine_id: int
    cliente: str
    totale: float


class RiservaLaMerce:  # (2)!
    def __init__(self, db: Connection) -> None:
        self.db = db

    def handle(self, evento: OrdineCreato) -> None:
        self.db.table("movimenti").insert({"ordine_id": evento.ordine_id, "nota": "merce riservata"})
        print(f"  magazzino: merce riservata per l'ordine {evento.ordine_id}")


class MandaLaConferma:
    after_commit = True  # (3)!

    def handle(self, evento: OrdineCreato) -> None:
        print(f"  mail a {evento.cliente}: ordine da {evento.totale:.2f} EUR ricevuto")


class NegozioProvider(ServiceProvider):
    listen = {OrdineCreato: [RiservaLaMerce, MandaLaConferma]}  # (4)!


class Ordini:
    def __init__(self, db: Connection, events: Events) -> None:
        self.db = db
        self.events = events

    @transactional(Connection)
    def crea(self, cliente: str, totale: float, pagamento_ok: bool = True) -> int:
        ordine_id = self.db.table("ordini").insert_get_id({"cliente": cliente, "totale": totale})
        self.events.dispatch(OrdineCreato(ordine_id, cliente, totale))  # (5)!
        print("  evento lanciato")
        if not pagamento_ok:
            raise ValueError("pagamento rifiutato")
        return ordine_id


app = Application(
    providers=[DatabaseProvider, EventsProvider, NegozioProvider],
    config=Config({"DATABASE_URL": "sqlite:///negozio.sqlite3"}),
)
with app.scope():
    db = app.resolve(Connection)
    db.execute("CREATE TABLE ordini (id INTEGER PRIMARY KEY, cliente TEXT, totale REAL)")
    db.execute("CREATE TABLE movimenti (id INTEGER PRIMARY KEY, ordine_id INTEGER, nota TEXT)")
    db.commit()

print("Ordine di Ada:")
with app.scope():
    app.resolve(Ordini).crea("Ada", 42.5)

print("Ordine di Bruno, pagamento rifiutato:")
with app.scope():
    try:
        app.resolve(Ordini).crea("Bruno", 10.0, pagamento_ok=False)
    except ValueError as errore:
        print(f"  errore: {errore}")

with app.scope():
    db = app.resolve(Connection)
    print("ordini:", db.table("ordini").pluck("cliente"))
    print("movimenti di magazzino:", db.table("movimenti").count())
```

1.  L'**evento**: solo dati, in una dataclass congelata (descrive una cosa già successa,
    nessuno deve cambiarla).
2.  Un **listener**: le sue dipendenze arrivano nel costruttore, come in ogni servizio. Riceve
    la **stessa connessione** di `Ordini`, quindi il suo insert fa parte della transazione
    dell'ordine.
3.  `after_commit = True`: dentro un metodo `@transactional` questo listener aspetta il
    commit, e con il rollback non parte proprio.
4.  I collegamenti: `OrdineCreato` ha due listener, chiamati in quest'ordine.
5.  Il **dispatch**. `Ordini` non sa niente di magazzini né di mail.

```text
Ordine di Ada:
  magazzino: merce riservata per l'ordine 1
  evento lanciato
  mail a Ada: ordine da 42.50 EUR ricevuto
Ordine di Bruno, pagamento rifiutato:
  magazzino: merce riservata per l'ordine 2
  evento lanciato
  errore: pagamento rifiutato
ordini: ['Ada']
movimenti di magazzino: 1
```

Come leggere l'output:

- per Ada il magazzino reagisce **subito** (dentro la transazione), la mail **alla fine**, dopo
  il commit;
- per Bruno anche il magazzino reagisce, ma il rollback annulla sia l'ordine sia il movimento.
  La mail, che aspettava il commit, **non parte mai**: Bruno non riceve la conferma di un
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
dopo averla lanciata). Il nome dice cosa è successo, **al passato**: `UtenteRegistrato`,
`OrdineSpedito`, `PasswordCambiata`.

```python title="app/events/utente_registrato.py"
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class UtenteRegistrato:
    utente_id: int
    email: str
```

`remige make:event` crea il file per te, in `app/events/` (impostazione `EVENTS_PATH`):

```text
$ remige make:event UtenteRegistrato
Creato: app/events/utente_registrato.py
```

!!! tip "Id, non oggetti"

    Nell'evento metti gli **id** e i pochi dati che servono ai listener, non oggetti interi o
    connessioni. Un listener che ha bisogno di altro lo legge dal database. È anche quello che
    permette a un listener di girare [in coda](#6-in-background-queued), dove l'evento viene
    salvato come JSON.

## 2. Scrivere un listener

Un listener è una classe con un metodo `handle(evento)`. Chiede le sue dipendenze nel
costruttore: il container lo crea **al momento dell'evento**, nello scope corrente, quindi
riceve le stesse istanze `scoped` (la stessa connessione, per esempio) del codice che ha
lanciato l'evento.

```python title="app/listeners/manda_mail_di_benvenuto.py"
from app.events.utente_registrato import UtenteRegistrato
from remige.modules.mail import Mailer, Message


class MandaMailDiBenvenuto:
    def __init__(self, mailer: Mailer) -> None:
        self.mailer = mailer

    def handle(self, evento: UtenteRegistrato) -> None:
        self.mailer.send(Message(to=evento.email, subject="Benvenuto!", text="Felici di averti qui."))
```

`remige make:listener` lo crea in `app/listeners/` (impostazione `LISTENERS_PATH`); con
`--event` il file importa già l'evento e ha `handle` tipizzato:

```text
$ remige make:listener MandaMailDiBenvenuto --event UtenteRegistrato
Creato: app/listeners/manda_mail_di_benvenuto.py
Collegalo nel `listen` di un provider: UtenteRegistrato: [MandaMailDiBenvenuto]
```

Per una reazione piccolissima va bene anche una semplice **funzione** (niente dipendenze,
niente opzioni):

```python
def scrivi_nel_log(evento: UtenteRegistrato) -> None:
    print(f"nuovo utente: {evento.email}")
```

## 3. Collegarli: il dizionario `listen`

I collegamenti si scrivono in un dizionario chiamato `listen`, su **uno qualsiasi** dei tuoi
provider: evento → lista di listener, chiamati in quell'ordine.

```python title="providers/app_provider.py"
from app.events.ordine_pagato import OrdinePagato
from app.events.utente_registrato import UtenteRegistrato
from app.listeners.aggiorna_statistiche import AggiornaStatistiche
from app.listeners.manda_fattura import MandaFattura
from app.listeners.manda_mail_di_benvenuto import MandaMailDiBenvenuto
from remige import ServiceProvider


class AppProvider(ServiceProvider):
    listen = {
        UtenteRegistrato: [MandaMailDiBenvenuto, AggiornaStatistiche],
        OrdinePagato: [MandaFattura, AggiornaStatistiche],  # (1)!
    }
```

1.  Lo stesso listener può ascoltare più eventi: `handle` riceve quello che è stato lanciato
    (tipizzalo come `UtenteRegistrato | OrdinePagato`).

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
    events.listen(UtenteRegistrato, scrivi_nel_log)
```

## 4. Lanciare un evento

Chiedi `Events` nel costruttore e chiama `dispatch` con un'**istanza** dell'evento:

```python
from remige.modules.events import Events


class Registrazione:
    def __init__(self, db: Connection, events: Events) -> None:
        self.db = db
        self.events = events

    @transactional(Connection)
    def registra(self, email: str) -> int:
        utente_id = self.db.table("users").insert_get_id({"email": email})
        self.events.dispatch(UtenteRegistrato(utente_id=utente_id, email=email))
        return utente_id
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

```python
class MandaMailDiBenvenuto:
    after_commit = True

    def handle(self, evento: UtenteRegistrato) -> None:
        ...
```

| Dove viene chiamato `dispatch` | Listener senza `after_commit` | Listener con `after_commit = True` |
|---|---|---|
| fuori da una transazione | parte subito | parte subito |
| dentro `@transactional` | parte subito, **dentro** la transazione | aspetta il **commit**, poi parte |
| dentro `@transactional` che finisce in rollback | è partito, e le sue modifiche al database vengono annullate | **non parte mai** |

Con metodi `@transactional` annidati aspetta il commit di quello **più esterno**, quello che
scrive davvero nel database.

!!! question "Perché sul listener e non sul `dispatch`?"

    Se aspettare il commit dipende da cosa fa il listener (una mail: sì; una riga nella stessa
    transazione: no), non da chi lancia l'evento. Scritto sul listener, si decide una volta e
    vale ovunque l'evento venga lanciato.

## 6. In background: `queued`

Un listener lento (una mail con un server lento, un PDF, una chiamata a un'API esterna) non
deve far aspettare l'utente. Con `queued = True` il listener non gira durante il `dispatch`:
diventa un **job in coda**, e lo esegue un processo a parte, il worker.

```python
class MandaMailDiBenvenuto:
    queued = True
    tries = 3          # fino a 3 tentativi
    backoff = [10, 60] # aspetta 10 s prima del 2°, 60 s prima del 3°
    queue = "mail"     # una coda tutta sua (facoltativo)

    def __init__(self, mailer: Mailer) -> None:
        self.mailer = mailer

    def handle(self, evento: UtenteRegistrato) -> None:
        ...

    def failed(self, evento: UtenteRegistrato, errore: BaseException) -> None:
        ...  # tutti i tentativi sono falliti: avvisa qualcuno
```

- Serve anche `QueueProvider` tra i provider (senza, il primo `dispatch` dell'evento si ferma
  e dice di aggiungerlo) e, in produzione, `QUEUE_DRIVER=database` con `remige queue:work`
  acceso. Tutto sulle code è in [Code e job](queues.md).
- Dentro una transazione va in coda **dopo il commit**, come ogni job: `after_commit` è
  implicito.
- L'evento viene salvato in coda come JSON, quindi i suoi campi devono essere
  [tipi che si possono salvare](queues.md#3-cosa-si-puo-mettere-in-un-job): id, testi, numeri,
  date.
- La classe del listener dev'essere importabile (in un modulo, non definita dentro una
  funzione), perché il worker è un altro processo e la ritrova per nome.

## 7. Famiglie di eventi

Un listener collegato a una classe riceve anche gli eventi delle sue **sottoclassi**. Serve
per una reazione comune a tutta una famiglia:

```python
@dataclass(frozen=True)
class EventoUtente:
    utente_id: int


@dataclass(frozen=True)
class UtenteRegistrato(EventoUtente):
    email: str


@dataclass(frozen=True)
class UtenteEliminato(EventoUtente):
    motivo: str


class AppProvider(ServiceProvider):
    listen = {
        EventoUtente: [ScriviAudit],                # riceve UtenteRegistrato E UtenteEliminato
        UtenteRegistrato: [MandaMailDiBenvenuto],   # solo UtenteRegistrato
    }
```

Prima vengono i listener della classe dell'evento, poi quelli delle classi da cui deriva. Un
listener non viene mai chiamato due volte per lo stesso evento.

## 8. Codice async

Nel codice `async` usa `await events.dispatch_async(...)`: i listener con `async def handle`
vengono attesi, gli altri chiamati normalmente.

```python
class AvvisaSuSlack:
    def __init__(self, client: SlackClient) -> None:
        self.client = client

    async def handle(self, evento: OrdinePagato) -> None:
        await self.client.post(f"ordine {evento.ordine_id} pagato")


async def paga(self, ordine_id: int) -> None:
    ...
    await self.events.dispatch_async(OrdinePagato(ordine_id=ordine_id))
```

Un `dispatch` normale con un listener async solleva `AsyncResourceError`, che ti dice di usare
`dispatch_async`: un listener `async` non viene mai saltato in silenzio.

## 9. Vedere tutti i collegamenti: `event:list`

`remige event:list` mostra ogni evento con i suoi listener e le loro opzioni:

```text
$ remige event:list
OrdinePagato
  → MandaFattura   (queued)
  → AggiornaStatistiche
UtenteRegistrato
  → MandaMailDiBenvenuto   (after_commit)
  → AggiornaStatistiche
```

## 10. Nei test: `FakeEvents`

Per controllare che un'azione lanci l'evento giusto, senza eseguire i listener, sostituisci
`Events` con `FakeEvents`: registra gli eventi invece di consegnarli.

```python
from remige.modules.events import Events, FakeEvents


def test_la_registrazione_lancia_l_evento(app: Application) -> None:
    events = FakeEvents()
    with app.override(Events, events), app.scope():
        app.resolve(Registrazione).registra("ada@example.com")

    events.assert_dispatched(UtenteRegistrato)
    events.assert_dispatched(UtenteRegistrato, lambda e: e.email == "ada@example.com")
    events.assert_dispatched_times(UtenteRegistrato, 1)
    events.assert_not_dispatched(UtenteEliminato)
    assert events.events(UtenteRegistrato)[0].utente_id > 0
```

| Metodo | Controlla che |
|---|---|
| `assert_dispatched(Evento, where=None)` | sia stato lanciato almeno un `Evento` (e, con `where`, uno per cui restituisce `True`) |
| `assert_dispatched_times(Evento, n)` | ne siano stati lanciati esattamente `n` |
| `assert_not_dispatched(Evento)` | non ne sia stato lanciato nessuno |
| `assert_nothing_dispatched()` | non sia stato lanciato nessun evento |
| `events(Evento)` | (non è un controllo) la lista degli `Evento` lanciati, per guardarli |

Un listener invece si testa come ogni classe: lo crei con dipendenze finte e chiami `handle`
con un evento.

```python
def test_mail_di_benvenuto() -> None:
    mailer = FakeMailer()
    MandaMailDiBenvenuto(mailer).handle(UtenteRegistrato(utente_id=1, email="ada@example.com"))
    assert mailer.sent_to("ada@example.com")
```

## Comandi

| Comando | Cosa fa |
|---|---|
| `remige make:event NOME [--path CARTELLA]` | crea l'evento in `EVENTS_PATH` (default `app/events`) |
| `remige make:listener NOME [--event EVENTO] [--path CARTELLA]` | crea il listener in `LISTENERS_PATH` (default `app/listeners`); con `--event` importa l'evento da `EVENTS_PATH` |
| `remige event:list` | mostra ogni evento con i suoi listener |

I nomi sono in `CamelCase`; il file è in `snake_case` (`MandaMailDiBenvenuto` →
`manda_mail_di_benvenuto.py`). Un file esistente non viene mai sovrascritto. I file generati
vengono da modelli che puoi sostituire con i tuoi in `stubs/` (`event.stub`, `listener.stub`).
