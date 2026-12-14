---
title: Reacting to a confirmation
---

# Reacting to a confirmation

**At the end of this chapter** whoever confirms receives a welcome email, and the log says
that a new subscriber has arrived. The confirmation service knows nothing about either.

## One action, several consequences

When someone confirms, more than one thing should happen: today a welcome email and a line in
the log, tomorrow perhaps a message to the team or a counter to update. Writing them all in
`Confirmations.confirm` would make it grow with every new idea, and mix things that have
nothing to do with confirming an address.

With an **event** the service only says what happened: "subscription confirmed". Whoever is
interested reacts, each in its own class, called a **listener**. The service doesn't know who
they are, nor how many.

## Turning on the events

One more module in `bootstrap/app.py`:

<!-- test: file bootstrap/app.py -->
```python title="bootstrap/app.py" hl_lines="7 23"
"""Qui nasce l'applicazione: il comando remige, il server web e i worker usano questa `app`."""

from providers.app_provider import AppProvider
from remige import (
    Application,
    DatabaseProvider,
    EventsProvider,
    LogProvider,
    MailProvider,
    QueueProvider,
    SecurityProvider,
)

# I moduli attivi. Nessun modulo di Remige è acceso da solo: per usarne uno (database, mail,
# cache, coda, scheduler...) aggiungi qui il suo provider, come spiega la guida del modulo:
# https://alessio-siciliano.github.io/remige/it/digging-deeper/modules/
# I provider dei moduli vanno prima di AppProvider: se due registrano lo stesso servizio vince
# l'ultimo, così AppProvider può sostituirne uno con il tuo.
ENABLED_PROVIDERS = [
    LogProvider,  # the log: in development the emails are written here
    DatabaseProvider,  # il database di DATABASE_URL (SQLite)
    SecurityProvider,  # the signed links
    EventsProvider,  # the events, and who reacts to them
    MailProvider,  # the emails
    QueueProvider,  # the queue the emails leave from
    AppProvider,  # il tuo: i servizi e i comandi del progetto
]

app = Application(providers=ENABLED_PROVIDERS)
```

## The event

`remige make:event` writes the file, in `app/events/` (the folder is created with its
`__init__.py`):

```text
$ remige make:event SubscriptionConfirmed
Creato: app/events/subscription_confirmed.py
```

An event is a small class with the data of what happened. Fill in its field:

<!-- test: file app/events/subscription_confirmed.py -->
```python title="app/events/subscription_confirmed.py"
"""Evento: SubscriptionConfirmed."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SubscriptionConfirmed:
    """A subscriber opened the link in the confirmation email."""

    subscriber_id: int  # (1)!
```

1.  Only the id: whoever needs the email or the name reads them from the database. An event
    with few data stays the same even when the table changes.

The name is in the past tense, because the event tells something that has already happened.

## The two listeners

`remige make:listener` writes them in `app/listeners/`, already linked to the event's type:

```text
$ remige make:listener SendWelcomeEmail --event SubscriptionConfirmed
Creato: app/listeners/send_welcome_email.py
Collegalo nel `listen` di un provider: SubscriptionConfirmed: [SendWelcomeEmail]
$ remige make:listener LogNewSubscriber --event SubscriptionConfirmed
Creato: app/listeners/log_new_subscriber.py
Collegalo nel `listen` di un provider: SubscriptionConfirmed: [LogNewSubscriber]
```

("Collegalo nel `listen` di un provider" means "link it in a provider's `listen`": it's the
next step.) A listener is a class like a service: its dependencies in the constructor, and a
`handle` method that receives the event.

<!-- test: file app/listeners/send_welcome_email.py -->
```python title="app/listeners/send_welcome_email.py"
"""Listener: SendWelcomeEmail."""

from app.events.subscription_confirmed import SubscriptionConfirmed
from remige.modules.database import Connection
from remige.modules.mail import Mailer, Message


class SendWelcomeEmail:
    def __init__(self, db: Connection, mailer: Mailer) -> None:
        self.db = db
        self.mailer = mailer

    def handle(self, event: SubscriptionConfirmed) -> None:
        subscriber = self.db.table("subscribers").where("id", event.subscriber_id).first()
        if subscriber is None:
            return  # deleted in the meantime: nobody to welcome
        greeting = f"Hi {subscriber['name']}," if subscriber["name"] else "Hi,"
        self.mailer.queue(
            Message(
                to=subscriber["email"],
                subject="Welcome to the newsletter",
                text=f"{greeting}\n\nthe first issue arrives on Monday.",
            )
        )
```

The email goes in the queue, like the confirmation one: the worker of chapter 6 sends it.

<!-- test: file app/listeners/log_new_subscriber.py -->
```python title="app/listeners/log_new_subscriber.py"
"""Listener: LogNewSubscriber."""

import logging

from app.events.subscription_confirmed import SubscriptionConfirmed


class LogNewSubscriber:
    def __init__(self, log: logging.Logger) -> None:
        self.log = log

    def handle(self, event: SubscriptionConfirmed) -> None:
        self.log.info("New confirmed subscriber: %s", event.subscriber_id)
```

`logging.Logger` is the application log, the one of `LogProvider`: the line ends up where the
emails of chapter 5 ended up.

## Linking them

The links between events and listeners are written in the provider, in a dictionary called
`listen`:

<!-- test: file providers/app_provider.py -->
```python title="providers/app_provider.py" hl_lines="3-5 10-13"
"""Il provider dell'applicazione: i servizi e i comandi del progetto."""

from app.events.subscription_confirmed import SubscriptionConfirmed
from app.listeners.log_new_subscriber import LogNewSubscriber
from app.listeners.send_welcome_email import SendWelcomeEmail
from remige import ServiceProvider


class AppProvider(ServiceProvider):
    # what happens after an event: the event, and its listeners in order
    listen = {
        SubscriptionConfirmed: [SendWelcomeEmail, LogNewSubscriber],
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
```

The listeners are called in the order of the list. To see all the links:

```text
$ remige event:list
SubscriptionConfirmed
  → SendWelcomeEmail
  → LogNewSubscriber
```

## Launching the event

`Confirmations` asks for `Events` and launches the event after the update:

<!-- test: file app/services/confirmations.py -->
```python title="app/services/confirmations.py" hl_lines="5 8 20-22 26 48-52 54-55"
"""The confirmation email, and the link that confirms."""

from datetime import UTC, datetime, timedelta

from app.events.subscription_confirmed import SubscriptionConfirmed
from remige import Config, transactional
from remige.modules.database import Connection
from remige.modules.events import Events
from remige.modules.mail import Mailer, Message
from remige.modules.security import BadSignature, Signer

PURPOSE = "confirm-subscription"


class InvalidLink(Exception):
    """The link was changed, or it has expired."""


class Confirmations:
    def __init__(
        self, db: Connection, signer: Signer, mailer: Mailer, events: Events, config: Config
    ) -> None:
        self.db = db
        self.signer = signer
        self.mailer = mailer
        self.events = events
        self.app_url = config.get_str("APP_URL", "http://127.0.0.1:8000")

    def send(self, subscriber_id: int, email: str) -> None:
        """Queues the email with the link, valid for seven days."""
        token = self.signer.dumps({"id": subscriber_id}, purpose=PURPOSE, expires_in=timedelta(days=7))
        link = f"{self.app_url}/subscribers/confirm?token={token}"
        self.mailer.queue(
            Message(
                to=email,
                subject="Confirm your subscription",
                text=f"To confirm, open this link:\n\n{link}\n\nIf you didn't subscribe, ignore this email.",
            )
        )

    @transactional(Connection)
    def confirm(self, token: str) -> None:
        """Confirms the subscriber of the link; confirming twice changes nothing."""
        try:
            subscriber_id = self.signer.loads(token, purpose=PURPOSE)["id"]
        except BadSignature as error:
            raise InvalidLink from error
        changed = (
            self.db.table("subscribers")
            .where("id", subscriber_id)
            .where_null("confirmed_at")
            .update({"confirmed_at": datetime.now(UTC)})
        )
        if changed:  # (1)!
            self.events.dispatch(SubscriptionConfirmed(subscriber_id))
```

1.  `update` returns how many rows it changed: one the first time, zero when the link is opened
    again. The event says "confirmed" once only, so the welcome email doesn't arrive twice.

`dispatch` calls the listeners at once, inside the transaction. The welcome email still leaves
only after the commit, because `mailer.queue` waits for it, as in chapter 5. If a listener
raised an exception, the transaction would be rolled back: the confirmation and the reactions
go together.

## The tests

Two more tests, at the end of the file of chapter 5:

<!-- test: file tests/test_confirmations.py -->
```python title="tests/test_confirmations.py" hl_lines="54-71"
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from remige import Application
from remige.modules.database import Connection
from remige.modules.mail import FakeMailer, Mailer, Message


@pytest.fixture
def mailer(app: Application) -> Iterator[FakeMailer]:
    """The emails stay here, instead of leaving."""
    with app.override(Mailer, FakeMailer(sender="newsletter@example.com")) as fake:
        yield fake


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

    response = client.get(link_in(email).replace("token=", "token=x"))  # the token changed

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

The tests check what the user sees, the emails, not how they are produced: they would stay
the same if tomorrow the welcome email were sent in another way.

```bash
pytest
```

## What you have

| File | What it does |
|---|---|
| `app/events/subscription_confirmed.py` | the event: a subscriber has confirmed |
| `app/listeners/send_welcome_email.py` | reacts with the welcome email |
| `app/listeners/log_new_subscriber.py` | reacts with a line in the log |
| `providers/app_provider.py` | links the event to its listeners |
| `app/services/confirmations.py` | launches the event, the first time only |

A new reaction tomorrow is a new listener and a line in `listen`: `Confirmations` doesn't
change. Everything about events is in [Events](../digging-deeper/events.md).

Next: [a weekly summary](schedule.md), with the scheduler.
