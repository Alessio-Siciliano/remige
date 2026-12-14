---
title: Confermare l'indirizzo
---

# Confermare l'indirizzo

**Alla fine di questo capitolo** chi si iscrive riceve un'email con un link, e aprire il link
conferma l'iscrizione. Nessuno può confermare un indirizzo che non è il suo.

## Come funziona

1. `POST /subscribers` salva l'iscritto, come nel capitolo 4, e mette in coda un'email.
2. L'email contiene un link con un **token firmato**: l'id dell'iscritto, più una firma fatta
   con `APP_KEY`. Chi ne cambia anche una sola lettera rompe la firma.
3. Aprendo il link, `GET /subscribers/confirm` controlla la firma e scrive `confirmed_at`.

Nessuna tabella per i token: la firma basta a sapere che il link l'ha fatto l'applicazione, e
si porta dietro la sua scadenza.

## Accendere i moduli

Il capitolo usa quattro moduli in più. Aggiungili a `ENABLED_PROVIDERS`, in `bootstrap/app.py`:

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
    LogProvider,  # il log: in sviluppo le email si scrivono qui
    DatabaseProvider,  # il database di DATABASE_URL (SQLite)
    SecurityProvider,  # i link firmati
    MailProvider,  # le email
    QueueProvider,  # la coda da cui partono le email
    AppProvider,  # il tuo: i servizi e i comandi del progetto
]

app = Application(providers=ENABLED_PROVIDERS)
```

| Modulo | Cosa dà |
|---|---|
| `LogProvider` | il log dell'applicazione. In sviluppo le email non partono: si scrivono lì |
| `SecurityProvider` | `Signer`, che firma e controlla i link, con l'`APP_KEY` che `remige new` ha scritto in `.env` |
| `MailProvider` | `Mailer`, che spedisce le email |
| `QueueProvider` | la coda: la richiesta non aspetta il server di posta |

Poi due righe in `.env`:

```text title=".env"
MAIL_FROM="Newsletter <newsletter@example.com>"
APP_URL=http://127.0.0.1:8000
```

- `MAIL_FROM` è il mittente delle email.
- `APP_URL` è l'indirizzo dell'API, quello a cui punta il link. Non è un'impostazione di Remige:
  è tua, e il codice la legge con `Config`. In produzione sarà l'indirizzo vero.

`MAIL_DRIVER` non c'è, quindi vale `log`: le email si scrivono nel terminale invece di partire.
La coda è `sync`: l'email "parte" subito, nello stesso processo. Nel prossimo capitolo passa a
un worker.

## Il servizio di conferma

Un servizio nuovo, accanto a quello del capitolo 4:

<!-- test: file app/services/confirmations.py -->
```python title="app/services/confirmations.py"
"""L'email di conferma, e il link che conferma."""

from datetime import UTC, datetime, timedelta

from remige import Config, transactional
from remige.modules.database import Connection
from remige.modules.mail import Mailer, Message
from remige.modules.security import BadSignature, Signer

PURPOSE = "confirm-subscription"  # (2)!


class InvalidLink(Exception):
    """Il link è stato cambiato, o è scaduto."""


class Confirmations:
    def __init__(self, db: Connection, signer: Signer, mailer: Mailer, config: Config) -> None:  # (1)!
        self.db = db
        self.signer = signer
        self.mailer = mailer
        self.app_url = config.get_str("APP_URL", "http://127.0.0.1:8000")

    def send(self, subscriber_id: int, email: str) -> None:
        """Mette in coda l'email con il link, valido sette giorni."""
        token = self.signer.dumps({"id": subscriber_id}, purpose=PURPOSE, expires_in=timedelta(days=7))
        link = f"{self.app_url}/subscribers/confirm?token={token}"
        self.mailer.queue(  # (3)!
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
        except BadSignature as error:  # (4)!
            raise InvalidLink from error
        self.db.table("subscribers").where("id", subscriber_id).where_null("confirmed_at").update(  # (5)!
            {"confirmed_at": datetime.now(UTC)}
        )
```

1.  Quattro dipendenze, tutte di Remige: la connessione della richiesta, `Signer`, `Mailer` e
    le impostazioni.
2.  `purpose` dice a cosa serve il token: un token fatto per confermare un indirizzo non vale
    per nient'altro, anche se un giorno l'applicazione firmerà altre cose.
3.  `queue`, non `send`: l'email va in coda, e dentro una transazione parte solo **dopo il
    commit**. Se l'iscrizione venisse annullata, nessuna email partirebbe.
4.  `BadSignature` copre ogni link sbagliato: cambiato, inventato, scaduto (`SignatureExpired`
    ne è un caso particolare). Per chi usa il servizio c'è un errore solo, `InvalidLink`.
5.  Solo se `confirmed_at` è ancora vuoto: aprire il link due volte non cambia niente, e la data
    resta quella della prima volta.

Sette giorni sono una scelta: abbastanza per chi legge l'email in ritardo, abbastanza pochi
perché un vecchio link trovato in una casella non funzioni più.

## Spedirla all'iscrizione

`Subscriptions` chiede `Confirmations` nel costruttore, e la chiama dopo l'inserimento:

<!-- test: file app/services/subscriptions.py -->
```python title="app/services/subscriptions.py" hl_lines="8 16 18 25 32-33"
"""L'iscrizione alla newsletter."""

from datetime import UTC, datetime

from remige import transactional
from remige.modules.database import Connection, UniqueViolation

from .confirmations import Confirmations


class AlreadySubscribed(Exception):
    """L'indirizzo è già nella lista."""


class Subscriptions:
    def __init__(self, db: Connection, confirmations: Confirmations) -> None:
        self.db = db
        self.confirmations = confirmations

    @transactional(Connection)
    def subscribe(self, email: str, name: str | None = None) -> int:
        """Aggiunge un iscritto, in attesa di conferma, e ne restituisce l'id."""
        email = email.strip().lower()
        try:
            subscriber_id = int(
                self.db.table("subscribers").insert_get_id(
                    {"email": email, "name": name, "created_at": datetime.now(UTC)}
                )
            )
        except UniqueViolation as error:
            raise AlreadySubscribed(email) from error
        self.confirmations.send(subscriber_id, email)  # parte dopo il commit
        return subscriber_id
```

Non registri niente: Remige costruisce `Confirmations` con le sue quattro dipendenze, poi
`Subscriptions` con lei. Un indirizzo già presente solleva `AlreadySubscribed` prima
dell'email: non ne riceve una seconda.

## L'endpoint del link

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


def create_api(application: Application) -> FastAPI:
    """L'API, con uno scope Remige per richiesta: i test la creano con la loro applicazione."""
    api = FastAPI(title="Newsletter")
    api.add_middleware(RemigeMiddleware, application=application)
    api.include_router(router)
    return api


api = create_api(app)
```

Il link si apre in un browser, quindi è una `GET`, con il token nell'indirizzo. Un link
sbagliato riceve `400` e un messaggio, senza dire perché: chi falsifica i link non impara
niente.

## Provalo

Avvia l'API e iscriviti, come nel capitolo 4:

```bash
uvicorn main:api --reload
```

```bash
curl -X POST http://127.0.0.1:8000/subscribers \
  -H "Content-Type: application/json" \
  -d '{"email": "ada@example.com"}'
```

Nel terminale di `uvicorn` compare l'email:

```text
2026-12-14 12:52:44,293 INFO     Newsletter: Email (non inviata, MAIL_DRIVER=log)
  Da:         Newsletter <newsletter@example.com>
  A:          ada@example.com
  Oggetto:    Conferma l'iscrizione
  Message-ID: <084bd3498cb641f1859257a161c336a2@example.com>

Per confermare, apri questo link:

http://127.0.0.1:8000/subscribers/confirm?token=eyJpZCI6MX0.1797853964.2s0Hi7YF5b4v286HjSxX16NswK8cAxR8pXKcm-1_mxE

Se non ti sei iscritto, ignora questa email.
```

Apri il link nel browser: `{"message": "Iscrizione confermata: benvenuto!"}`. Cambia una
lettera del token e aprilo di nuovo: `400`.

## I test

I test non guardano il terminale: `FakeMailer` tiene le email, e il test apre il link che
trova nel testo, come farebbe una persona.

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
```

- `app.override(Mailer, ...)` sostituisce il `Mailer` solo per il test: chiunque lo chieda,
  `Confirmations` compreso, riceve quello finto. Vedi
  [Sostituire un servizio](../testing/index.md#sostituire-un-servizio-override).
- `assert_queued` controlla che l'email sia in coda, e la restituisce.

```bash
pytest
```

## Cosa hai

| File | Cosa fa |
|---|---|
| `bootstrap/app.py` | i moduli per log, link firmati, email e coda |
| `app/services/confirmations.py` | l'email con il link firmato, e la conferma |
| `app/services/subscriptions.py` | spedisce l'email a ogni nuovo iscritto |
| `main.py` | `GET /subscribers/confirm` |
| `tests/test_confirmations.py` | il link che conferma, quello cambiato che non conferma |

Prossimo passo: [le email partono da un worker](worker.md), senza far aspettare nessuno.
