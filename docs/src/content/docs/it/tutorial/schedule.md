---
title: Un riepilogo ogni settimana
---

**Alla fine di questo capitolo** ogni lunedì alle 8 chi cura la newsletter riceve un'email con
i numeri della settimana. Nessuno preme un pulsante: la fa partire all'ora giusta un terzo
processo, lo **scheduler**.

## Chi la fa partire

Finora ogni lavoro partiva per merito di qualcuno: una richiesta all'API, un link aperto,
un'email in attesa nella coda. Il riepilogo non ha nessuno: parte perché è lunedì alle 8. Lo
scheduler serve a questo: un elenco di **attività**, ognuna con il suo orario, e un processo
che ogni minuto guarda l'orologio e fa partire quelle a cui tocca.

## Accendere lo scheduler

Un modulo in più in `bootstrap/app.py`:

<!-- test: file bootstrap/app.py -->
```python title="bootstrap/app.py" hl_lines="10 25"
"""The application is created here: the remige command, the web server and the workers use this `app`."""

from providers.app_provider import AppProvider
from remige import (
    Application,
    DatabaseProvider,
    EventsProvider,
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
    DatabaseProvider,  # il database di DATABASE_URL (SQLite)
    SecurityProvider,  # i link firmati
    EventsProvider,  # gli eventi, e chi ci reagisce
    MailProvider,  # le email
    QueueProvider,  # la coda da cui partono le email
    ScheduleProvider,  # le attività che partono all'ora giusta
    AppProvider,  # il tuo: i servizi e i comandi del progetto
]

app = Application(providers=ENABLED_PROVIDERS)
```

## Chi lo riceve

L'indirizzo del team è un'impostazione del progetto, come `APP_URL` nel capitolo 5. Una riga in
`.env`:

```text title=".env"
TEAM_EMAIL=team@example.com
```

## L'attività

Un'attività è una classe con un metodo `handle`, come un listener senza l'evento. Crea la
cartella `app/tasks` e lì dentro il file:

<!-- test: file app/tasks/send_weekly_summary.py -->
```python title="app/tasks/send_weekly_summary.py"
"""The week's numbers, by email to whoever runs the newsletter."""

from datetime import UTC, datetime, timedelta

from remige import Config
from remige.modules.database import Connection
from remige.modules.mail import Mailer, Message


class SendWeeklySummary:
    def __init__(self, db: Connection, mailer: Mailer, config: Config) -> None:
        self.db = db
        self.mailer = mailer
        self.team = config.require("TEAM_EMAIL")  # (1)

    def handle(self) -> None:  # (2)
        week_ago = datetime.now(UTC) - timedelta(days=7)
        new = self.db.table("subscribers").where("confirmed_at", ">=", week_ago).count()
        confirmed = self.db.table("subscribers").where_not_null("confirmed_at").count()
        waiting = self.db.table("subscribers").where_null("confirmed_at").count()
        self.mailer.queue(
            Message(
                to=self.team,
                subject="The newsletter this week",
                text=(
                    f"New subscribers this week: {new}\n"
                    f"Confirmed subscribers in all: {confirmed}\n"
                    f"Still to confirm: {waiting}"
                ),
            )
        )
```

1.  `require` invece di `get_str`: per il riepilogo non c'è un indirizzo predefinito sensato.
    Se `TEAM_EMAIL` manca, l'attività fallisce con un messaggio che nomina l'impostazione,
    invece di mandare i numeri a un indirizzo inventato.
2.  Quello che chiama lo scheduler, all'ora dell'attività. Come un servizio, la classe chiede le
    sue dipendenze nel costruttore: il container la crea a ogni esecuzione.

- I tre numeri sono tre query sulla tabella del capitolo 3. `confirmed_at` è salvato in UTC
  (capitolo 5), quindi anche la settimana si conta in UTC.
- L'attività non spedisce l'email: la mette in coda, come ovunque. Ci mette pochi
  millisecondi, e la spedizione la fa il worker del capitolo 6, con i suoi tentativi.

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Lavori lunghi: un job</span>


Le attività dello stesso minuto girano una dopo l'altra. Se un giorno il riepilogo dovesse
leggere migliaia di righe, pianifica invece un [job](../digging-deeper/queues.md)
(`schedule.job(...)`): lo scheduler lo mette solo in coda, e lo esegue un worker. Vedi
[Scrivere le attività](../digging-deeper/scheduling.md#1-scrivere-le-attività).

</div>
</div>

## Quando

L'elenco delle attività va in un metodo `schedule` del provider, accanto al `listen` del
capitolo 7:

<!-- test: file providers/app_provider.py -->
```python title="providers/app_provider.py" hl_lines="6 8 32-34"
"""The application provider: the project's services and commands."""

from app.events.subscription_confirmed import SubscriptionConfirmed
from app.listeners.log_new_subscriber import LogNewSubscriber
from app.listeners.send_welcome_email import SendWelcomeEmail
from app.tasks.send_weekly_summary import SendWeeklySummary
from remige import ServiceProvider
from remige.modules.schedule import Schedule


class AppProvider(ServiceProvider):
    # cosa succede dopo un evento: l'evento, e i suoi listener in ordine
    listen = {
        SubscriptionConfirmed: [SendWelcomeEmail, LogNewSubscriber],
    }

    def register(self) -> None:
        """Registers the services in the container.

        Concrete classes don't need registering: Remige builds them on its own, with the
        dependencies of their constructor. Register interfaces and shared services here.
        """
        # self.app.singleton(Payments, CardPayments)

    def boot(self) -> None:
        """Called once every provider has registered its services."""
        # self.app.console.add(ReportCommand)

    # Con i moduli eventi e scheduler attivi, qui vanno anche gli eventi (listen = {...}) e le
    # attività pianificate (def schedule(self, schedule): ...): lo spiegano le loro guide.

    def schedule(self, schedule: Schedule) -> None:
        """The tasks that start by themselves, at their time."""
        schedule.call(SendWeeklySummary).weekly_on("monday", "08:00").without_overlapping()
```

La riga si legge come è scritta:

- `call(SendWeeklySummary)`: l'attività, la classe qui sopra;
- `weekly_on("monday", "08:00")`: ogni lunedì alle 8, sull'orologio del server;
- `without_overlapping()`: mai due volte. Se per sbaglio girassero due scheduler (due copie
  dell'applicazione, o un terminale dimenticato), il riepilogo lo manderebbe uno solo.

`without_overlapping()` tiene il suo lucchetto nel database, in una tabella dello scheduler.
`remige schedule:table` scrive la sua migrazione:

```text
$ remige schedule:table
Created: database/migrations/2026_12_14_110000_create_scheduled_tasks_table.py
Next: remige migrate
```

Il file è pronto, non c'è niente da aggiungere:

<!-- test: file database/migrations/2026_12_14_110000_create_scheduled_tasks_table.py -->
```python title="database/migrations/2026_12_14_110000_create_scheduled_tasks_table.py"
"""Migration: the scheduled tasks table (remige schedule:table)."""

from remige.modules.database import Connection, Migration


class CreateScheduledTasksTable(Migration):
    def up(self, db: Connection) -> None:
        # una riga per attività: il suo stato e il lucchetto di without_overlapping()
        with self.schema.create("scheduled_tasks") as table:
            table.string("task_key").primary()  # chi è: cosa fa e quando, uguale su ogni server
            table.string("title")  # il nome leggibile
            table.string("expression")  # l'orario, in formato cron
            table.big_integer("created_at")  # quando è comparsa la prima volta
            table.big_integer("last_due_at").nullable()  # l'ultima volta che toccava a lei
            table.big_integer("last_run_at").nullable()  # l'ultima volta che è partita
            table.string("last_status").nullable()  # running, done o failed
            table.integer("last_duration_ms").nullable()  # quanto è durata
            table.text("last_error").nullable()  # perché è fallita
            table.string("locked_by").nullable()  # chi la sta eseguendo (without_overlapping)
            table.big_integer("locked_until").nullable()  # fino a quando il lucchetto è chiuso

    def down(self, db: Connection) -> None:
        with self.schema.table("scheduled_tasks") as table:
            table.drop_if_exists()
```

Una riga per attività: com'è andata la sua ultima esecuzione, e il lucchetto. È anche il modo
in cui, nel capitolo sui controlli di salute, `remige health` dirà se lo scheduler gira davvero.

```text
$ remige migrate
Migrated: 2026_12_14_110000_create_scheduled_tasks_table
```

## Vedere l'elenco

```text
$ remige schedule:list
Schedule   Next              Task
0 8 * * 1  2026-12-21 08:00  SendWeeklySummary   (without_overlapping)
```

L'orario è scritto come espressione cron, `0 8 * * 1`: minuto 0, ora 8, qualunque giorno del
mese, qualunque mese, giorno della settimana 1, lunedì. La colonna da controllare è la
prossima esecuzione: qui, lunedì prossimo alle 8.

## Tre processi

Lo scheduler è un comando in più, in un terzo terminale, accanto all'API e al worker:

```bash
remige schedule:work
```

```text
2026-12-18 17:40:02,118 INFO     remige.schedule: Scheduler started: checking the tasks at the start of every minute. Ctrl+C to stop it.
```

Resta acceso, e lunedì alle 8 scrive:

```text
2026-12-21 08:00:00,003 DEBUG    remige.schedule: Task SendWeeklySummary: running
2026-12-21 08:00:00,023 INFO     remige.schedule: Task SendWeeklySummary: done in 20 ms
```

L'email è in coda: la spedisce il worker, e con `MAIL_DRIVER=log` compare nel terminale del
worker. Per vedere cosa succede senza aspettare lunedì, ci sono i test.

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">L'ora è quella del server</span>


`08:00` sono le 8 sull'orologio del computer su cui gira lo scheduler. Sul tuo computer è
la tua ora; i server nel cloud sono spesso in UTC, una o due ore indietro rispetto
all'Italia. `SCHEDULE_TIMEZONE=Europe/Rome` in `.env` dà alle attività l'ora italiana,
ovunque sia il server. Vedi [Il fuso orario](../digging-deeper/scheduling.md#4-il-fuso-orario).

</div>
</div>

## I test

I test del riepilogo hanno bisogno del mailer finto del capitolo 5. Due file di test che lo
usano sono un buon motivo per spostarlo in `tests/conftest.py`, dove ogni test può chiederlo.
Nello stesso file, l'indirizzo del team per i test:

<!-- test: file tests/conftest.py -->
```python title="tests/conftest.py" hl_lines="13 31 48-52"
"""A fresh application for each test, with the same modules as bootstrap/app.py."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from bootstrap.app import ENABLED_PROVIDERS
from main import create_api
from remige import Application, Config
from remige.modules.database import Migrator
from remige.modules.mail import FakeMailer, Mailer


@pytest.fixture
def app(tmp_path: Path) -> Iterator[Application]:
    # Le impostazioni dei test, al posto di .env: valgono per i moduli che attivi.
    config = Config(
        {
            "APP_ENV": "testing",
            "APP_KEY": "a-key-only-for-tests-at-least-32-characters-long",
            "HASH_SCRYPT_N": "1024",  # password veloci da calcolare: solo nei test
            # un database nuovo per ogni test, in un file: lo vedono tutte le connessioni del
            # test (le richieste all'API e i comandi aprono ognuno la sua)
            "DATABASE_URL": f"sqlite:///{tmp_path / 'database.sqlite3'}",
            "MAIL_DRIVER": "log",  # niente email vere
            "STORAGE_ROOT": str(tmp_path / "storage"),  # una cartella vuota per ogni test
            "CACHE_DRIVER": "memory",
            "QUEUE_DRIVER": "sync",  # i job partono subito
            "TEAM_EMAIL": "team@example.com",  # chi riceve il riepilogo della settimana
        }
    )
    application = Application(providers=ENABLED_PROVIDERS, config=config)
    yield application
    application.shutdown()


@pytest.fixture
def client(app: Application) -> Iterator[TestClient]:
    """The API, with the application and the database of this test."""
    with app.scope():
        app.resolve(Migrator).migrate()  # le tabelle del progetto, dalle migrazioni
    with TestClient(create_api(app)) as client:
        yield client


@pytest.fixture
def mailer(app: Application) -> Iterator[FakeMailer]:
    """The emails stay here, instead of leaving."""
    with app.override(Mailer, FakeMailer(sender="newsletter@example.com")) as fake:
        yield fake
```

In `tests/test_confirmations.py` cancella la fixture, e gli import che usava solo lei. I test non
cambiano: chiedono `mailer` come prima, e pytest lo trova in `conftest.py`.

<!-- test: file tests/test_confirmations.py -->
```python title="tests/test_confirmations.py"
from fastapi.testclient import TestClient

from remige import Application
from remige.modules.database import Connection
from remige.modules.mail import FakeMailer, Message


def link_in(email: Message) -> str:
    return next(word for word in (email.text or "").split() if word.startswith("http"))


def confirmed_at(app: Application) -> object:
    with app.scope():
        return app.resolve(Connection).table("subscribers").value("confirmed_at")


def test_the_link_in_the_email_confirms(app: Application, client: TestClient, mailer: FakeMailer) -> None:
    client.post("/subscribers", json={"email": "ada@example.com"})

    [email] = mailer.assert_queued(to="ada@example.com", subject="Confirm your subscription")
    response = client.get(link_in(email))

    assert response.status_code == 200
    assert confirmed_at(app) is not None


def test_a_changed_link_confirms_nothing(app: Application, client: TestClient, mailer: FakeMailer) -> None:
    client.post("/subscribers", json={"email": "ada@example.com"})
    [email] = mailer.assert_queued(to="ada@example.com")

    response = client.get(link_in(email).replace("token=", "token=x"))  # il token cambiato

    assert response.status_code == 400
    assert confirmed_at(app) is None


def test_subscribing_again_sends_no_other_email(client: TestClient, mailer: FakeMailer) -> None:
    client.post("/subscribers", json={"email": "ada@example.com"})
    client.post("/subscribers", json={"email": "ada@example.com"})

    mailer.assert_queued(to="ada@example.com", times=1)


def test_whoever_confirms_is_welcomed(client: TestClient, mailer: FakeMailer) -> None:
    client.post("/subscribers", json={"email": "ada@example.com", "name": "Ada"})
    [email] = mailer.assert_queued(subject="Confirm your subscription")

    client.get(link_in(email))

    [welcome] = mailer.assert_queued(to="ada@example.com", subject="Welcome to the newsletter")
    assert welcome.text is not None and welcome.text.startswith("Hi Ada,")


def test_the_link_opened_twice_welcomes_once(client: TestClient, mailer: FakeMailer) -> None:
    client.post("/subscribers", json={"email": "ada@example.com"})
    [email] = mailer.assert_queued(subject="Confirm your subscription")

    client.get(link_in(email))
    client.get(link_in(email))

    mailer.assert_queued(subject="Welcome to the newsletter", times=1)
```

I test nuovi: quando parte il riepilogo, e cosa dice.

<!-- test: file tests/test_weekly_summary.py -->
```python title="tests/test_weekly_summary.py"
from datetime import UTC, datetime, timedelta

from remige import Application
from remige.modules.database import Connection, Migrator
from remige.modules.mail import FakeMailer
from remige.modules.schedule import Schedule

MONDAY_8 = datetime(2026, 12, 14, 8, 0)


def test_the_summary_leaves_on_monday_at_8(app: Application) -> None:
    schedule = app.resolve(Schedule)

    assert [task.title for task in schedule.due(MONDAY_8)] == ["SendWeeklySummary"]  # (1)
    assert schedule.due(MONDAY_8.replace(hour=9)) == []
    assert schedule.due(MONDAY_8 + timedelta(days=1)) == []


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

    [task] = app.resolve(Schedule).due(MONDAY_8)
    task.run(app)  # (2)

    [email] = mailer.assert_queued(to="team@example.com", subject="The newsletter this week")
    assert (email.text or "").splitlines() == [
        "New subscribers this week: 1",
        "Confirmed subscribers in all: 2",
        "Still to confirm: 1",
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
| `app/tasks/send_weekly_summary.py` | conta gli iscritti della settimana e mette in coda l'email |
| `providers/app_provider.py` | dice quando: ogni lunedì alle 8, mai due volte |
| `database/migrations/..._create_scheduled_tasks_table.py` | la tabella dello scheduler: le ultime esecuzioni e i lucchetti |
| `tests/conftest.py` | il mailer finto, ora per ogni test, e `TEAM_EMAIL` |
| `.env` | `TEAM_EMAIL` |

La newsletter ora gira come tre processi: l'API, il worker e lo scheduler. Come tenere acceso lo
scheduler in produzione è nel capitolo sul deploy, e in
[Far girare lo scheduler](../digging-deeper/scheduling.md#6-far-girare-lo-scheduler-schedulerun-o-schedulework).
Tutto sullo scheduler è in [Attività pianificate](../digging-deeper/scheduling.md).

Prossimo passo: [il numero degli iscritti](cache.md), tenuto nella cache.
