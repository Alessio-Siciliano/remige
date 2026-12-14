---
title: Reagire a una conferma
---

# Reagire a una conferma

**Alla fine di questo capitolo** chi conferma riceve un'email di benvenuto, e il log dice che è
arrivato un nuovo iscritto. Il servizio di conferma non sa niente di nessuna delle due cose.

## Un'azione, più conseguenze

Quando qualcuno conferma, dovrebbe succedere più di una cosa: oggi un'email di benvenuto e una
riga nel log, domani forse un messaggio al team o un contatore da aggiornare. Scriverle tutte in
`Confirmations.confirm` lo farebbe crescere a ogni nuova idea, e mescolerebbe cose che non
c'entrano con il confermare un indirizzo.

Con un **evento** il servizio dice solo cosa è successo: "iscrizione confermata". Chi è
interessato reagisce, ognuno nella sua classe, chiamata **listener**. Il servizio non sa chi
sono, né quanti.

## Accendere gli eventi

Un modulo in più in `bootstrap/app.py`:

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
    LogProvider,  # il log: in sviluppo le email si scrivono qui
    DatabaseProvider,  # il database di DATABASE_URL (SQLite)
    SecurityProvider,  # i link firmati
    EventsProvider,  # gli eventi, e chi ci reagisce
    MailProvider,  # le email
    QueueProvider,  # la coda da cui partono le email
    AppProvider,  # il tuo: i servizi e i comandi del progetto
]

app = Application(providers=ENABLED_PROVIDERS)
```

## L'evento

`remige make:event` scrive il file, in `app/events/` (la cartella nasce con il suo
`__init__.py`):

```text
$ remige make:event SubscriptionConfirmed
Creato: app/events/subscription_confirmed.py
```

Un evento è una piccola classe con i dati di quello che è successo. Riempi il suo campo:

<!-- test: file app/events/subscription_confirmed.py -->
```python title="app/events/subscription_confirmed.py"
"""Evento: SubscriptionConfirmed."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SubscriptionConfirmed:
    """Un iscritto ha aperto il link dell'email di conferma."""

    subscriber_id: int  # (1)!
```

1.  Solo l'id: chi ha bisogno dell'email o del nome li legge dal database. Un evento con pochi
    dati resta uguale anche quando la tabella cambia.

Il nome è al passato, perché l'evento racconta una cosa già successa.

## I due listener

`remige make:listener` li scrive in `app/listeners/`, già legati al tipo dell'evento:

```text
$ remige make:listener SendWelcomeEmail --event SubscriptionConfirmed
Creato: app/listeners/send_welcome_email.py
Collegalo nel `listen` di un provider: SubscriptionConfirmed: [SendWelcomeEmail]
$ remige make:listener LogNewSubscriber --event SubscriptionConfirmed
Creato: app/listeners/log_new_subscriber.py
Collegalo nel `listen` di un provider: SubscriptionConfirmed: [LogNewSubscriber]
```

Collegarli è il passo successivo. Un listener è una classe come un servizio: le dipendenze nel
costruttore, e un metodo `handle` che riceve l'evento.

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
            return  # cancellato nel frattempo: nessuno da accogliere
        greeting = f"Ciao {subscriber['name']}," if subscriber["name"] else "Ciao,"
        self.mailer.queue(
            Message(
                to=subscriber["email"],
                subject="Benvenuto nella newsletter",
                text=f"{greeting}\n\nil primo numero arriva lunedì.",
            )
        )
```

L'email va in coda, come quella di conferma: la spedisce il worker del capitolo 6.

<!-- test: file app/listeners/log_new_subscriber.py -->
```python title="app/listeners/log_new_subscriber.py"
"""Listener: LogNewSubscriber."""

import logging

from app.events.subscription_confirmed import SubscriptionConfirmed


class LogNewSubscriber:
    def __init__(self, log: logging.Logger) -> None:
        self.log = log

    def handle(self, event: SubscriptionConfirmed) -> None:
        self.log.info("Nuovo iscritto confermato: %s", event.subscriber_id)
```

`logging.Logger` è il log dell'applicazione, quello di `LogProvider`: la riga finisce dove
finivano le email del capitolo 5.

## Collegarli

I legami tra eventi e listener si scrivono nel provider, in un dizionario che si chiama
`listen`:

<!-- test: file providers/app_provider.py -->
```python title="providers/app_provider.py" hl_lines="3-5 10-13"
"""Il provider dell'applicazione: i servizi e i comandi del progetto."""

from app.events.subscription_confirmed import SubscriptionConfirmed
from app.listeners.log_new_subscriber import LogNewSubscriber
from app.listeners.send_welcome_email import SendWelcomeEmail
from remige import ServiceProvider


class AppProvider(ServiceProvider):
    # cosa succede dopo un evento: l'evento, e i suoi listener in ordine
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

I listener vengono chiamati nell'ordine della lista. Per vedere tutti i legami:

```text
$ remige event:list
SubscriptionConfirmed
  → SendWelcomeEmail
  → LogNewSubscriber
```

## Lanciare l'evento

`Confirmations` chiede `Events` e lancia l'evento dopo l'aggiornamento:

<!-- test: file app/services/confirmations.py -->
```python title="app/services/confirmations.py" hl_lines="5 8 20-22 26 48-52 54-55"
"""L'email di conferma, e il link che conferma."""

from datetime import UTC, datetime, timedelta

from app.events.subscription_confirmed import SubscriptionConfirmed
from remige import Config, transactional
from remige.modules.database import Connection
from remige.modules.events import Events
from remige.modules.mail import Mailer, Message
from remige.modules.security import BadSignature, Signer

PURPOSE = "confirm-subscription"


class InvalidLink(Exception):
    """Il link è stato cambiato, o è scaduto."""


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
        """Mette in coda l'email con il link, valido sette giorni."""
        token = self.signer.dumps({"id": subscriber_id}, purpose=PURPOSE, expires_in=timedelta(days=7))
        link = f"{self.app_url}/subscribers/confirm?token={token}"
        self.mailer.queue(
            Message(
                to=email,
                subject="Conferma l'iscrizione",
                text=f"Per confermare, apri questo link:\n\n{link}\n\nSe non ti sei iscritto, ignora questa email.",
            )
        )

    @transactional(Connection)
    def confirm(self, token: str) -> None:
        """Conferma l'iscritto del link: confermare due volte non cambia niente."""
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

1.  `update` restituisce quante righe ha cambiato: una la prima volta, zero quando il link
    viene riaperto. L'evento dice "confermato" una volta sola, così l'email di benvenuto non
    arriva due volte.

`dispatch` chiama i listener subito, dentro la transazione. L'email di benvenuto parte
comunque solo dopo il commit, perché `mailer.queue` lo aspetta, come nel capitolo 5. Se un
listener sollevasse un'eccezione, la transazione verrebbe annullata: la conferma e le reazioni
vanno insieme.

## I test

Due test in più, in fondo al file del capitolo 5:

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
    """Le email restano qui, invece di partire."""
    with app.override(Mailer, FakeMailer(sender="newsletter@example.com")) as fake:
        yield fake


def link_in(email: Message) -> str:
    return next(word for word in (email.text or "").split() if word.startswith("http"))


def confirmed_at(app: Application) -> object:
    with app.scope():
        return app.resolve(Connection).table("subscribers").value("confirmed_at")


def test_the_link_in_the_email_confirms(app: Application, client: TestClient, mailer: FakeMailer) -> None:
    client.post("/subscribers", json={"email": "ada@example.com"})

    [email] = mailer.assert_queued(to="ada@example.com", subject="Conferma l'iscrizione")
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
    [email] = mailer.assert_queued(subject="Conferma l'iscrizione")

    client.get(link_in(email))

    [welcome] = mailer.assert_queued(to="ada@example.com", subject="Benvenuto nella newsletter")
    assert welcome.text is not None and welcome.text.startswith("Ciao Ada,")


def test_the_link_opened_twice_welcomes_once(client: TestClient, mailer: FakeMailer) -> None:
    client.post("/subscribers", json={"email": "ada@example.com"})
    [email] = mailer.assert_queued(subject="Conferma l'iscrizione")

    client.get(link_in(email))
    client.get(link_in(email))

    mailer.assert_queued(subject="Benvenuto nella newsletter", times=1)
```

I test controllano quello che vede l'utente, le email, non come vengono prodotte: resterebbero
uguali se domani l'email di benvenuto partisse in un altro modo.

```bash
pytest
```

## Cosa hai

| File | Cosa fa |
|---|---|
| `app/events/subscription_confirmed.py` | l'evento: un iscritto ha confermato |
| `app/listeners/send_welcome_email.py` | reagisce con l'email di benvenuto |
| `app/listeners/log_new_subscriber.py` | reagisce con una riga nel log |
| `providers/app_provider.py` | lega l'evento ai suoi listener |
| `app/services/confirmations.py` | lancia l'evento, solo la prima volta |

Una nuova reazione domani è un nuovo listener e una riga in `listen`: `Confirmations` non
cambia. Tutto sugli eventi è in [Eventi](../digging-deeper/events.md).

Prossimo passo: [un riepilogo ogni settimana](schedule.md), con lo scheduler.
