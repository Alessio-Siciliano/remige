---
title: Contare gli iscritti
---

# Contare gli iscritti

**Alla fine di questo capitolo** l'API dice quanti sono gli iscritti confermati. Il numero si
conta una volta e poi si legge dalla **cache**; quando qualcuno conferma, si conta di nuovo.

## Perché una cache

Il sito della newsletter mostra "già 1.234 lettori" in ogni pagina, e ogni volta chiede il
numero all'API. Contare vuol dire una query su tutta la tabella `subscribers`, a ogni pagina
vista. Eppure il numero cambia di rado: solo quando qualcuno conferma.

La cache tiene il numero da parte: la prima richiesta lo conta, le successive lo leggono già
pronto. Quando cambia, l'applicazione lo **dimentica**, e la richiesta dopo conta di nuovo.

## Accendere la cache

Un modulo in più in `bootstrap/app.py`:

<!-- test: file bootstrap/app.py -->
```python title="bootstrap/app.py" hl_lines="6 24"
"""Qui nasce l'applicazione: il comando remige, il server web e i worker usano questa `app`."""

from providers.app_provider import AppProvider
from remige import (
    Application,
    CacheProvider,
    DatabaseProvider,
    EventsProvider,
    LogProvider,
    MailProvider,
    QueueProvider,
    ScheduleProvider,
    SecurityProvider,
)

# I moduli attivi. Nessun modulo di Remige è acceso da solo: per usarne uno (database, mail,
# cache, coda, scheduler...) aggiungi qui il suo provider, come spiega la guida del modulo:
# https://alessio-siciliano.github.io/remige/it/digging-deeper/modules/
# I provider dei moduli vanno prima di AppProvider: se due registrano lo stesso servizio vince
# l'ultimo, così AppProvider può sostituirne uno con il tuo.
ENABLED_PROVIDERS = [
    LogProvider,  # il log: in sviluppo le email si scrivono qui
    DatabaseProvider,  # il database di DATABASE_URL (SQLite)
    CacheProvider,  # la cache: CACHE_DRIVER=database, condivisa da tutti i processi
    SecurityProvider,  # i link firmati
    EventsProvider,  # gli eventi, e chi ci reagisce
    MailProvider,  # le email
    QueueProvider,  # la coda da cui partono le email
    ScheduleProvider,  # le attività che partono all'ora giusta
    AppProvider,  # il tuo: i servizi e i comandi del progetto
]

app = Application(providers=ENABLED_PROVIDERS)
```

## Dove sta la cache

Per default la cache sta nella memoria del processo. La newsletter ha più di un processo (l'API,
il worker, lo scheduler), e in produzione l'API stessa gira in più copie: ognuna avrebbe il suo
numero, e dimenticarlo in una non toccherebbe le altre. Quindi la cache va nel database, che
tutti i processi vedono. Una riga in `.env`:

```text title=".env"
CACHE_DRIVER=database
```

I valori stanno in una tabella, e `remige cache:table` scrive la sua migrazione:

```text
$ remige cache:table
Creato: database/migrations/2026_12_14_120000_create_cache_table.py
Ora: remige migrate
```

Il file è pronto, non c'è niente da aggiungere:

<!-- test: file database/migrations/2026_12_14_120000_create_cache_table.py -->
```python title="database/migrations/2026_12_14_120000_create_cache_table.py"
"""Migrazione: la tabella della cache (remige cache:table)."""

from remige.modules.database import Connection, Migration


class CreateCacheTable(Migration):
    def up(self, db: Connection) -> None:
        # una riga per chiave: CACHE_DRIVER=database, condivisa da tutti i processi e i pod
        with self.schema.create("cache") as table:
            table.string("key").primary()  # la chiave: trovarla è immediato
            table.long_text("value")  # il valore, come testo JSON
            table.big_integer("expires_at").nullable()  # quando scade, in millisecondi Unix (NULL: mai)

    def down(self, db: Connection) -> None:
        with self.schema.table("cache") as table:
            table.drop_if_exists()
```

Una riga per chiave: il valore, come testo JSON, e quando scade.

```text
$ remige migrate
Eseguita: 2026_12_14_120000_create_cache_table
```

## Il servizio

<!-- test: file app/services/subscriber_count.py -->
```python title="app/services/subscriber_count.py"
"""Quanti sono gli iscritti confermati: contati una volta, poi letti dalla cache."""

from remige.modules.cache import Cache
from remige.modules.database import Connection

KEY = "subscribers:count"


class SubscriberCount:
    def __init__(self, db: Connection, cache: Cache) -> None:
        self.db = db
        self.cache = cache

    def get(self) -> int:
        return int(self.cache.remember(KEY, self.count, ttl=3600))  # (1)!

    def count(self) -> int:
        """La query, eseguita solo quando la cache non ha il numero."""
        return self.db.table("subscribers").where_not_null("confirmed_at").count()

    def forget(self) -> None:
        """Il numero è cambiato: il prossimo get() conta di nuovo."""
        self.cache.delete(KEY)
```

1.  `remember` legge la chiave; se manca, chiama `self.count`, salva il risultato e lo
    restituisce. `ttl=3600` è una rete di sicurezza: se un giorno la tabella cambiasse senza
    passare da una conferma, il numero si correggerebbe da solo entro un'ora.

- `KEY` è il nome del valore nella cache. Le chiavi si scrivono come un percorso, dal generale
  al particolare: `subscribers:count`.
- `forget` cancella la chiave. Il servizio che legge il numero è anche quello che sa come
  dimenticarlo: nessun altro ha bisogno di conoscere la chiave.

## L'endpoint

<!-- test: file main.py -->
```python title="main.py" hl_lines="9 20 55-57"
"""L'avvio web, con FastAPI: uvicorn main:api --reload"""

from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException
from pydantic import BaseModel

from app.services.confirmations import Confirmations, InvalidLink
from app.services.subscriber_count import SubscriberCount
from app.services.subscriptions import AlreadySubscribed, Subscriptions
from bootstrap.app import app
from remige import Application, Config, resolve
from remige.asgi import RemigeMiddleware

# Il ponte tra FastAPI e Remige: "per questo parametro, chiedi Config al container".
# Allo stesso modo si chiedono i servizi dell'applicazione.
Impostazioni = Annotated[Config, Depends(lambda: resolve(Config))]
SubscriptionsService = Annotated[Subscriptions, Depends(lambda: resolve(Subscriptions))]
ConfirmationsService = Annotated[Confirmations, Depends(lambda: resolve(Confirmations))]
SubscriberCountService = Annotated[SubscriberCount, Depends(lambda: resolve(SubscriberCount))]

router = APIRouter()  # gli endpoint dell'API


class SubscribeRequest(BaseModel):
    """Quello che l'API riceve per iscrivere."""

    email: str
    name: str | None = None


@router.get("/")
def index(config: Impostazioni) -> dict[str, str]:
    return {"app": config.get_str("APP_NAME", "Newsletter"), "stato": "ok"}


@router.post("/subscribers", status_code=202)
def subscribe(request: SubscribeRequest, subscriptions: SubscriptionsService) -> dict[str, str]:
    try:
        subscriptions.subscribe(request.email, request.name)
    except AlreadySubscribed:
        pass  # la stessa risposta: chi è nella lista resta privato
    return {"message": "Controlla la tua casella per confermare l'iscrizione."}


@router.get("/subscribers/confirm")
def confirm(token: str, confirmations: ConfirmationsService) -> dict[str, str]:
    try:
        confirmations.confirm(token)
    except InvalidLink:
        raise HTTPException(400, "Il link non è valido, o è scaduto.") from None
    return {"message": "Iscrizione confermata: benvenuto!"}


@router.get("/subscribers/count")
def count(subscriber_count: SubscriberCountService) -> dict[str, int]:
    return {"subscribers": subscriber_count.get()}


def create_api(application: Application) -> FastAPI:
    """L'API, con uno scope Remige per richiesta: i test la creano con la loro applicazione."""
    api = FastAPI(title="Newsletter")
    api.add_middleware(RemigeMiddleware, application=application)
    api.include_router(router)
    return api


api = create_api(app)
```

Con l'API accesa (`uvicorn main:api --reload`):

```text
$ curl http://127.0.0.1:8000/subscribers/count
{"subscribers":0}
```

La prima volta il numero si conta; poi è nella tabella `cache`, con la chiave
`subscribers:count`.

## Dimenticarlo quando cambia

Il numero cambia quando qualcuno conferma, e per questo il capitolo 7 ha già un evento: basta un
listener in più.

```text
$ remige make:listener ForgetSubscriberCount --event SubscriptionConfirmed
Creato: app/listeners/forget_subscriber_count.py
Collegalo nel `listen` di un provider: SubscriptionConfirmed: [ForgetSubscriberCount]
```

<!-- test: file app/listeners/forget_subscriber_count.py -->
```python title="app/listeners/forget_subscriber_count.py"
"""Listener: ForgetSubscriberCount."""

from app.events.subscription_confirmed import SubscriptionConfirmed
from app.services.subscriber_count import SubscriberCount


class ForgetSubscriberCount:
    after_commit = True  # (1)!

    def __init__(self, count: SubscriberCount) -> None:
        self.count = count

    def handle(self, event: SubscriptionConfirmed) -> None:
        self.count.forget()
```

1.  L'evento parte dentro la transazione di `confirm`, prima del commit. Dimenticare il numero
    subito sarebbe troppo presto: una richiesta arrivata in quell'istante conterebbe di nuovo
    senza il nuovo iscritto, e la cache terrebbe il numero vecchio per un'ora. Con
    `after_commit = True` il listener aspetta il commit, quando il numero nuovo è davvero nella
    tabella.

Nel provider il listener si aggiunge agli altri due. In `schedule` c'è anche una riga in più:

<!-- test: file providers/app_provider.py -->
```python title="providers/app_provider.py" hl_lines="4 15 36"
"""Il provider dell'applicazione: i servizi e i comandi del progetto."""

from app.events.subscription_confirmed import SubscriptionConfirmed
from app.listeners.forget_subscriber_count import ForgetSubscriberCount
from app.listeners.log_new_subscriber import LogNewSubscriber
from app.listeners.send_welcome_email import SendWelcomeEmail
from app.tasks.send_weekly_summary import SendWeeklySummary
from remige import ServiceProvider
from remige.modules.schedule import Schedule


class AppProvider(ServiceProvider):
    # cosa succede dopo un evento: l'evento, e i suoi listener in ordine
    listen = {
        SubscriptionConfirmed: [SendWelcomeEmail, LogNewSubscriber, ForgetSubscriberCount],
    }

    def register(self) -> None:
        """Registra i servizi nel container.

        Le classi concrete non vanno registrate: Remige le costruisce da solo, con le
        dipendenze del costruttore. Qui servono le interfacce e i servizi condivisi.
        """
        # self.app.singleton(Pagamenti, PagamentiConCarta)

    def boot(self) -> None:
        """Chiamato quando tutti i provider hanno registrato i loro servizi."""
        # self.app.console.add(ReportCommand)

    # Con i moduli eventi e scheduler attivi, qui vanno anche gli eventi (listen = {...}) e le
    # attività pianificate (def schedule(self, schedule): ...): lo spiegano le loro guide.

    def schedule(self, schedule: Schedule) -> None:
        """Le attività che partono da sole, alla loro ora."""
        schedule.call(SendWeeklySummary).weekly_on("monday", "08:00").without_overlapping()
        schedule.command("cache:prune").hourly()  # cancella dalla tabella i valori scaduti
```

Un valore scaduto non si legge più, ma la sua riga resta nella tabella: leggere non scrive mai.
`cache:prune` cancella le righe scadute, e lo scheduler del capitolo 8 lo lancia ogni ora.

```text
$ remige event:list
SubscriptionConfirmed
  → SendWelcomeEmail
  → LogNewSubscriber
  → ForgetSubscriberCount   (after_commit)
```

## I test

`tests/conftest.py` tiene `CACHE_DRIVER=memory`: ogni test ha una cache nuova e vuota, senza
niente da preparare. I test nuovi:

<!-- test: file tests/test_subscriber_count.py -->
```python title="tests/test_subscriber_count.py"
from datetime import UTC, datetime

from fastapi.testclient import TestClient

from remige import Application
from remige.modules.database import Connection
from remige.modules.mail import FakeMailer
from tests.test_confirmations import link_in


def subscribers(client: TestClient) -> object:
    return client.get("/subscribers/count").json()["subscribers"]


def test_at_first_nobody(client: TestClient) -> None:
    assert subscribers(client) == 0


def test_the_number_comes_from_the_cache(app: Application, client: TestClient) -> None:
    assert subscribers(client) == 0  # contato, e tenuto nella cache
    with app.scope():  # un iscritto confermato scritto direttamente nella tabella, senza l'evento
        db = app.resolve(Connection)
        db.table("subscribers").insert({"email": "ada@example.com", "confirmed_at": datetime.now(UTC)})
        db.commit()

    assert subscribers(client) == 0  # (1)!


def test_a_confirmation_updates_the_number(client: TestClient, mailer: FakeMailer) -> None:
    assert subscribers(client) == 0
    client.post("/subscribers", json={"email": "ada@example.com"})
    assert subscribers(client) == 0  # non ancora confermato

    [email] = mailer.assert_queued(subject="Conferma l'iscrizione")
    client.get(link_in(email))

    assert subscribers(client) == 1  # il listener ha dimenticato il numero vecchio
```

1.  L'iscritto è nella tabella, ma l'API dice ancora 0: il numero viene dalla cache, e nessuno
    ha detto che è cambiato. È la prova che la cache funziona, e anche il motivo per cui esiste
    il listener.

`link_in` viene dai test della conferma del capitolo 5: un file di test può importare da un
altro, perché `tests` è un pacchetto.

I test del riepilogo del capitolo 8 vanno ritoccati: chiedevano l'unica attività del lunedì
alle 8, e ora alle 8 parte anche `cache:prune`. Cercano il riepilogo per titolo:

<!-- test: file tests/test_weekly_summary.py -->
```python title="tests/test_weekly_summary.py" hl_lines="11-13 17-19 36"
from datetime import UTC, datetime, timedelta

from remige import Application
from remige.modules.database import Connection, Migrator
from remige.modules.mail import FakeMailer
from remige.modules.schedule import Schedule

MONDAY_8 = datetime(2026, 12, 14, 8, 0)


def due_at(app: Application, moment: datetime) -> list[str]:
    """I titoli delle attività che partono in quel minuto."""
    return [task.title for task in app.resolve(Schedule).due(moment)]


def test_the_summary_leaves_on_monday_at_8(app: Application) -> None:
    assert "SendWeeklySummary" in due_at(app, MONDAY_8)  # (1)!
    assert "SendWeeklySummary" not in due_at(app, MONDAY_8.replace(hour=9))
    assert "SendWeeklySummary" not in due_at(app, MONDAY_8 + timedelta(days=1))


def test_the_summary_counts_the_week(app: Application, mailer: FakeMailer) -> None:
    now = datetime.now(UTC)
    with app.scope():
        app.resolve(Migrator).migrate()
        db = app.resolve(Connection)
        db.table("subscribers").insert(
            [
                {"email": "ada@example.com", "confirmed_at": now - timedelta(days=2)},  # questa settimana
                {"email": "bob@example.com", "confirmed_at": now - timedelta(days=30)},  # prima
                {"email": "eve@example.com", "confirmed_at": None},  # non ancora confermato
            ]
        )
        db.commit()

    [task] = [task for task in app.resolve(Schedule).due(MONDAY_8) if task.title == "SendWeeklySummary"]
    task.run(app)  # (2)!

    [email] = mailer.assert_queued(to="team@example.com", subject="La newsletter questa settimana")
    assert (email.text or "").splitlines() == [
        "Nuovi iscritti questa settimana: 1",
        "Iscritti confermati in tutto: 2",
        "Ancora da confermare: 1",
    ]
```

1.  `due` risponde alla domanda dello scheduler, "a chi tocca in questo minuto?", per qualunque
    momento: lunedì alle 8 si controlla senza aspettare lunedì. Il titolo è il nome della
    classe.
2.  Esegue l'attività come fa lo scheduler, in uno scope suo.

```bash
pytest
```

## Cosa hai

| File | Cosa fa |
|---|---|
| `app/services/subscriber_count.py` | conta gli iscritti confermati una volta, poi legge la cache |
| `main.py` | `GET /subscribers/count` |
| `app/listeners/forget_subscriber_count.py` | dimentica il numero dopo una conferma |
| `providers/app_provider.py` | collega il listener, e pulisce la cache ogni ora |
| `database/migrations/..._create_cache_table.py` | la tabella della cache |
| `.env` | `CACHE_DRIVER=database` |

Tutto sulla cache è in [Cache](../digging-deeper/cache.md), compresi `many`, i contatori e i
lock.

Prossimo passo: [un comando](import.md) che importa gli iscritti da un file CSV.
