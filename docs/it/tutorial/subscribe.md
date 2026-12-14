---
title: Iscriversi
---

# Iscriversi

**Alla fine di questo capitolo** chiunque può iscriversi con una `POST` all'API. L'iscritto
viene salvato in attesa di conferma, e iscriversi due volte con lo stesso indirizzo non fa
danni.

## Il servizio

La logica non va nell'endpoint: va in un **servizio**, una classe che riceve quello che le
serve nel costruttore. Oggi la usa l'API; in un capitolo successivo la stessa la userà un
comando di importazione.

I servizi stanno in `app/services/`. Crea la cartella, con il suo `__init__.py`:

<!-- test: file app/services/__init__.py -->
```python title="app/services/__init__.py"
"""I servizi dell'applicazione: la logica, con le dipendenze nel costruttore."""
```

e il servizio:

<!-- test: file app/services/subscriptions.py -->
```python title="app/services/subscriptions.py"
"""L'iscrizione alla newsletter."""

from datetime import UTC, datetime

from remige import transactional
from remige.modules.database import Connection, UniqueViolation


class AlreadySubscribed(Exception):
    """L'indirizzo è già nella lista."""


class Subscriptions:
    def __init__(self, db: Connection) -> None:  # (1)!
        self.db = db

    @transactional(Connection)  # (2)!
    def subscribe(self, email: str, name: str | None = None) -> int:
        """Aggiunge un iscritto, in attesa di conferma, e ne restituisce l'id."""
        email = email.strip().lower()  # (3)!
        try:
            return int(
                self.db.table("subscribers").insert_get_id(
                    {"email": email, "name": name, "created_at": datetime.now(UTC)}
                )
            )
        except UniqueViolation as error:  # (4)!
            raise AlreadySubscribed(email) from error
```

1.  La connessione dello scope corrente: quella della richiesta, nell'API. Remige la passa
    quando costruisce il servizio.
2.  `commit` alla fine del metodo, `rollback` se solleva un'eccezione. Vedi
    [Transazioni](../database/transactions.md).
3.  ` Ada@Example.com` e `ada@example.com` sono la stessa persona: l'indirizzo si salva in una
    forma sola.
4.  La colonna `email` è `unique` (capitolo 3): il database rifiuta la seconda riga, e Remige
    solleva `UniqueViolation`, uguale su SQLite e su PostgreSQL. Vedi
    [Quando il database dice di no](../database/getting-started.md#quando-il-database-dice-di-no).

!!! question "Perché non cercare prima l'indirizzo?"

    Una `SELECT` prima della `INSERT` non ti protegge: tra le due, un'altra richiesta può
    inserire lo stesso indirizzo. Il vincolo `unique` sì, perché il database lo controlla in
    modo atomico. Lasciar decidere a lui e intercettare l'errore è più breve, ed è corretto.

Il servizio trasforma `UniqueViolation` in un errore **suo**, `AlreadySubscribed`: chi lo usa
ragiona in termini di iscritti, non di vincoli del database. E siccome l'eccezione esce dal
metodo, `@transactional` fa rollback. Su PostgreSQL conta: dopo un'istruzione fallita la
transazione non accetta più niente finché non viene chiusa.

### Nessuna registrazione

`Subscriptions` è una classe concreta, quindi nessuno deve registrarla: quando qualcuno la
chiede, Remige la costruisce e le passa una `Connection`. `providers/app_provider.py` serve per i
casi in cui Remige non può indovinare da solo, come un'interfaccia con più implementazioni.
Vedi [Container dei servizi](../architecture/container.md).

## L'endpoint

L'API riceve l'indirizzo e chiama il servizio. Aggiungi a `main.py` le righe evidenziate:

<!-- test: file main.py -->
```python title="main.py" hl_lines="6 8 16 21-25 33-39"
"""L'avvio web, con FastAPI: uvicorn main:api --reload"""

from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel

from app.services.subscriptions import AlreadySubscribed, Subscriptions
from bootstrap.app import app
from remige import Application, Config, resolve
from remige.asgi import RemigeMiddleware

# Il ponte tra FastAPI e Remige: "per questo parametro, chiedi Config al container".
# Allo stesso modo si chiedono i servizi dell'applicazione.
Impostazioni = Annotated[Config, Depends(lambda: resolve(Config))]
SubscriptionsService = Annotated[Subscriptions, Depends(lambda: resolve(Subscriptions))]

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


def create_api(application: Application) -> FastAPI:
    """L'API, con uno scope Remige per richiesta: i test la creano con la loro applicazione."""
    api = FastAPI(title="Newsletter")
    api.add_middleware(RemigeMiddleware, application=application)
    api.include_router(router)
    return api


api = create_api(app)
```

- `SubscriptionsService` è il ponte, come `Impostazioni` sopra di lui: "per questo parametro,
  chiedi `Subscriptions` a Remige". Viene costruito nello scope della richiesta, con la
  connessione della richiesta.
- `SubscribeRequest` descrive il corpo della richiesta: FastAPI lo legge dal JSON e risponde
  `422` da solo se manca `email`.
- La risposta è **la stessa** che l'indirizzo sia nuovo o già presente. Una risposta diversa
  ("già iscritto") permetterebbe a chiunque di scoprire chi è nella lista.
- `202 Accepted`: l'iscrizione non è completa finché non viene confermata. L'email di
  conferma arriva nel prossimo capitolo, ed è anche quella che dimostra che l'indirizzo esiste.

Provalo, dopo il `remige migrate` del capitolo 3:

```bash
uvicorn main:api --reload
```

```bash
curl -X POST http://127.0.0.1:8000/subscribers \
  -H "Content-Type: application/json" \
  -d '{"email": "ada@example.com", "name": "Ada"}'
```

```text
{"message":"Controlla la tua casella per confermare l'iscrizione."}
```

Lancialo due volte: la risposta non cambia, e nella tabella c'è sempre una riga sola.

## I test

Il servizio si prova da solo, dentro uno scope. L'API con la fixture `client`, che
`remige new` ha messo in `tests/conftest.py`: costruisce l'API con l'applicazione del test, e
ogni richiesta usa il database del test.

<!-- test: file tests/test_subscriptions.py -->
```python title="tests/test_subscriptions.py"
import pytest
from fastapi.testclient import TestClient

from app.services.subscriptions import AlreadySubscribed, Subscriptions
from remige import Application
from remige.modules.database import Connection, Migrator


def test_the_address_is_saved_in_one_form(app: Application) -> None:
    with app.scope():
        app.resolve(Migrator).migrate()
        app.resolve(Subscriptions).subscribe(" Ada@Example.com", "Ada")

        assert app.resolve(Connection).table("subscribers").value("email") == "ada@example.com"


def test_the_same_address_twice_is_already_subscribed(app: Application) -> None:
    with app.scope():
        app.resolve(Migrator).migrate()
        subscriptions = app.resolve(Subscriptions)
        subscriptions.subscribe("ada@example.com")

        with pytest.raises(AlreadySubscribed):
            subscriptions.subscribe("ADA@example.com")


def test_the_api_answers_the_same_way_twice(app: Application, client: TestClient) -> None:
    first = client.post("/subscribers", json={"email": "ada@example.com", "name": "Ada"})
    second = client.post("/subscribers", json={"email": "ada@example.com"})

    assert first.status_code == second.status_code == 202
    assert first.json() == second.json()  # niente rivela che Ada c'era già
    with app.scope():  # quello che l'API ha salvato, letto direttamente dal database
        assert app.resolve(Connection).table("subscribers").count() == 1
```

```bash
pytest
```

## Cosa hai

| File | Cosa fa |
|---|---|
| `app/services/subscriptions.py` | iscrive un indirizzo, una volta sola |
| `main.py` | `POST /subscribers`, la stessa risposta per tutti |
| `tests/test_subscriptions.py` | il servizio e l'API, sul database del test |

Prossimo passo: [confermare l'indirizzo](confirm.md), con un'email e un link firmato.
