---
title: Confirming the address
---

# Confirming the address

**At the end of this chapter** whoever subscribes receives an email with a link, and opening
the link confirms the subscription. Nobody can confirm an address that isn't theirs.

## How it works

1. `POST /subscribers` saves the subscriber, as in chapter 4, and queues an email.
2. The email contains a link with a **signed token**: the subscriber's id, plus a signature made
   with `APP_KEY`. Whoever changes even one letter of it breaks the signature.
3. Opening the link, `GET /subscribers/confirm` checks the signature and writes `confirmed_at`.

No table for the tokens: the signature is enough to know that the link was made by the
application, and it carries its own expiry.

## Turning on the modules

The chapter uses four more modules. Add them to `ENABLED_PROVIDERS`, in `bootstrap/app.py`:

<!-- test: file bootstrap/app.py -->
```python title="bootstrap/app.py" hl_lines="7-10 19 21-23"
"""Qui nasce l'applicazione: il comando remige, il server web e i worker usano questa `app`."""

from providers.app_provider import AppProvider
from remige import (
    Application,
    DatabaseProvider,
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
    MailProvider,  # the emails
    QueueProvider,  # the queue the emails leave from
    AppProvider,  # il tuo: i servizi e i comandi del progetto
]

app = Application(providers=ENABLED_PROVIDERS)
```

| Module | What it gives |
|---|---|
| `LogProvider` | the application log. In development the emails don't leave: they are written there |
| `SecurityProvider` | `Signer`, which signs and checks the links, with the `APP_KEY` that `remige new` wrote in `.env` |
| `MailProvider` | `Mailer`, which sends the emails |
| `QueueProvider` | the queue: the request doesn't wait for the mail server |

Then two lines in `.env`:

```text title=".env"
MAIL_FROM="Newsletter <newsletter@example.com>"
APP_URL=http://127.0.0.1:8000
```

- `MAIL_FROM` is the sender of the emails.
- `APP_URL` is the address of the API, the one the link points to. It isn't a Remige setting:
  it's yours, and the code reads it with `Config`. In production it will be the real address.

`MAIL_DRIVER` isn't there, so it is `log`: the emails are written in the terminal instead of
leaving. The queue is `sync`: the email "leaves" at once, in the same process. In the next
chapter it moves to a worker.

## The confirmation service

A new service, next to the one of chapter 4:

<!-- test: file app/services/confirmations.py -->
```python title="app/services/confirmations.py"
"""The confirmation email, and the link that confirms."""

from datetime import UTC, datetime, timedelta

from remige import Config, transactional
from remige.modules.database import Connection
from remige.modules.mail import Mailer, Message
from remige.modules.security import BadSignature, Signer

PURPOSE = "confirm-subscription"  # (2)!


class InvalidLink(Exception):
    """The link was changed, or it has expired."""


class Confirmations:
    def __init__(self, db: Connection, signer: Signer, mailer: Mailer, config: Config) -> None:  # (1)!
        self.db = db
        self.signer = signer
        self.mailer = mailer
        self.app_url = config.get_str("APP_URL", "http://127.0.0.1:8000")

    def send(self, subscriber_id: int, email: str) -> None:
        """Queues the email with the link, valid for seven days."""
        token = self.signer.dumps({"id": subscriber_id}, purpose=PURPOSE, expires_in=timedelta(days=7))
        link = f"{self.app_url}/subscribers/confirm?token={token}"
        self.mailer.queue(  # (3)!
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
        except BadSignature as error:  # (4)!
            raise InvalidLink from error
        self.db.table("subscribers").where("id", subscriber_id).where_null("confirmed_at").update(  # (5)!
            {"confirmed_at": datetime.now(UTC)}
        )
```

1.  Four dependencies, all from Remige: the request's connection, `Signer`, `Mailer`, and the
    settings.
2.  `purpose` says what the token is for: a token made to confirm an address isn't valid for
    anything else, even if one day the application signs other things.
3.  `queue`, not `send`: the email goes in the queue, and inside a transaction it leaves only
    **after the commit**. If the subscription were rolled back, no email would leave.
4.  `BadSignature` covers every bad link: changed, made up, expired (`SignatureExpired` is a
    special case of it). For whoever uses the service there is one error, `InvalidLink`.
5.  Only if `confirmed_at` is still empty: opening the link twice changes nothing, and the date
    stays the one of the first time.

Seven days is a choice: long enough for whoever reads the email late, short enough that an
old link found in a mailbox no longer works.

## Sending it on subscription

`Subscriptions` asks for `Confirmations` in its constructor, and calls it after the insert:

<!-- test: file app/services/subscriptions.py -->
```python title="app/services/subscriptions.py" hl_lines="8 16 18 25 32-33"
"""Subscribing to the newsletter."""

from datetime import UTC, datetime

from remige import transactional
from remige.modules.database import Connection, UniqueViolation

from .confirmations import Confirmations


class AlreadySubscribed(Exception):
    """The address is already on the list."""


class Subscriptions:
    def __init__(self, db: Connection, confirmations: Confirmations) -> None:
        self.db = db
        self.confirmations = confirmations

    @transactional(Connection)
    def subscribe(self, email: str, name: str | None = None) -> int:
        """Adds a subscriber, waiting for confirmation, and returns their id."""
        email = email.strip().lower()
        try:
            subscriber_id = int(
                self.db.table("subscribers").insert_get_id(
                    {"email": email, "name": name, "created_at": datetime.now(UTC)}
                )
            )
        except UniqueViolation as error:
            raise AlreadySubscribed(email) from error
        self.confirmations.send(subscriber_id, email)  # leaves after the commit
        return subscriber_id
```

You don't register anything: Remige builds `Confirmations` with its four dependencies, then
`Subscriptions` with it. An address that is already there raises `AlreadySubscribed` before
the email: it doesn't receive a second one.

## The link's endpoint

<!-- test: file main.py -->
```python title="main.py" hl_lines="5 8 18 44-50"
"""L'avvio web, con FastAPI: uvicorn main:api --reload"""

from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException
from pydantic import BaseModel

from app.services.confirmations import Confirmations, InvalidLink
from app.services.subscriptions import AlreadySubscribed, Subscriptions
from bootstrap.app import app
from remige import Application, Config, resolve
from remige.asgi import RemigeMiddleware

# Il ponte tra FastAPI e Remige: "per questo parametro, chiedi Config al container".
# Allo stesso modo si chiedono i servizi dell'applicazione.
Impostazioni = Annotated[Config, Depends(lambda: resolve(Config))]
SubscriptionsService = Annotated[Subscriptions, Depends(lambda: resolve(Subscriptions))]
ConfirmationsService = Annotated[Confirmations, Depends(lambda: resolve(Confirmations))]

router = APIRouter()  # gli endpoint dell'API


class SubscribeRequest(BaseModel):
    """What the API receives to subscribe."""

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
        pass  # the same answer: who is on the list stays private
    return {"message": "Check your inbox to confirm the subscription."}


@router.get("/subscribers/confirm")
def confirm(token: str, confirmations: ConfirmationsService) -> dict[str, str]:
    try:
        confirmations.confirm(token)
    except InvalidLink:
        raise HTTPException(400, "The link isn't valid, or it has expired.") from None
    return {"message": "Subscription confirmed: welcome!"}


def create_api(application: Application) -> FastAPI:
    """L'API, con uno scope Remige per richiesta: i test la creano con la loro applicazione."""
    api = FastAPI(title="Newsletter")
    api.add_middleware(RemigeMiddleware, application=application)
    api.include_router(router)
    return api


api = create_api(app)
```

The link is opened in a browser, so it's a `GET`, with the token in the address. A bad link
gets `400` and a message, without saying why: whoever forges links learns nothing.

## Try it

Start the API and subscribe, as in chapter 4:

```bash
uvicorn main:api --reload
```

```bash
curl -X POST http://127.0.0.1:8000/subscribers \
  -H "Content-Type: application/json" \
  -d '{"email": "ada@example.com"}'
```

In the terminal of `uvicorn` the email appears ("non inviata" means "not sent"):

```text
2026-12-14 12:52:44,293 INFO     Newsletter: Email (non inviata, MAIL_DRIVER=log)
  Da:         Newsletter <newsletter@example.com>
  A:          ada@example.com
  Oggetto:    Confirm your subscription
  Message-ID: <084bd3498cb641f1859257a161c336a2@example.com>

To confirm, open this link:

http://127.0.0.1:8000/subscribers/confirm?token=eyJpZCI6MX0.1797853964.2s0Hi7YF5b4v286HjSxX16NswK8cAxR8pXKcm-1_mxE

If you didn't subscribe, ignore this email.
```

Open the link in the browser: `{"message": "Subscription confirmed: welcome!"}`. Change one
letter of the token and open it again: `400`.

## The tests

The tests don't look at the terminal: `FakeMailer` keeps the emails, and the test opens the
link it finds in the text, as a person would.

<!-- test: file tests/test_confirmations.py -->
```python title="tests/test_confirmations.py"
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
```

- `app.override(Mailer, ...)` replaces the `Mailer` only for the test: whoever asks for it,
  `Confirmations` included, receives the fake one. See
  [Replacing a service](../testing/index.md#replacing-a-service-override).
- `assert_queued` checks that the email is in the queue, and returns it.

```bash
pytest
```

## What you have

| File | What it does |
|---|---|
| `bootstrap/app.py` | the modules for log, signed links, email and queue |
| `app/services/confirmations.py` | the email with the signed link, and the confirmation |
| `app/services/subscriptions.py` | sends the email to every new subscriber |
| `main.py` | `GET /subscribers/confirm` |
| `tests/test_confirmations.py` | the link that confirms, the changed one that doesn't |

Next: [the emails leave from a worker](worker.md), without making anyone wait.
