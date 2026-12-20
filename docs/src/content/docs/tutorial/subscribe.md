---
title: Subscribing
---

**At the end of this chapter** anyone can subscribe with a `POST` to the API. The subscriber is
saved waiting for confirmation, and subscribing twice with the same address is harmless.

## The service

The logic doesn't go in the endpoint: it goes in a **service**, a class that receives what it
needs in its constructor. Today the API uses it; in a later chapter an import command will use
the same one.

Services live in `app/services/`. Create the folder, with its `__init__.py`:

<!-- test: file app/services/__init__.py -->
```python title="app/services/__init__.py"
"""The application's services: the logic, with their dependencies in the constructor."""
```

and the service:

<!-- test: file app/services/subscriptions.py -->
```python title="app/services/subscriptions.py"
"""Subscribing to the newsletter."""

from datetime import UTC, datetime

from remige import transactional
from remige.modules.database import Connection, UniqueViolation


class AlreadySubscribed(Exception):
    """The address is already on the list."""


class Subscriptions:
    def __init__(self, db: Connection) -> None:  # (1)
        self.db = db

    @transactional(Connection)  # (2)
    def subscribe(self, email: str, name: str | None = None) -> int:
        """Adds a subscriber, waiting for confirmation, and returns their id."""
        email = email.strip().lower()  # (3)
        try:
            return int(
                self.db.table("subscribers").insert_get_id(
                    {"email": email, "name": name, "created_at": datetime.now(UTC)}
                )
            )
        except UniqueViolation as error:  # (4)
            raise AlreadySubscribed(email) from error
```

1.  The connection of the current scope: the request's, in the API. Remige passes it in when
    it builds the service.
2.  `commit` when the method ends, `rollback` if it raises an exception. See
    [Transactions](../database/transactions.md).
3.  ` Ada@Example.com` and `ada@example.com` are the same person: the address is saved in one
    form only.
4.  The `email` column is `unique` (chapter 3): the database refuses the second row, and
    Remige raises `UniqueViolation`, the same on SQLite and on PostgreSQL. See
    [When the database says no](../database/getting-started.md#when-the-database-says-no).

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">Why not look for the address first?</span>


A `SELECT` before the `INSERT` doesn't protect you: between the two, another request can
insert the same address. The `unique` constraint does, because the database checks it
atomically. Letting it decide and catching the error is both shorter and correct.

</div>
</div>

The service turns `UniqueViolation` into **its own** error, `AlreadySubscribed`: whoever uses
it reasons in terms of subscribers, not of database constraints. And since the exception
leaves the method, `@transactional` rolls back. On PostgreSQL that matters: after a failed
statement the transaction accepts nothing more until it is closed.

### No registration

`Subscriptions` is a concrete class, so nobody needs to register it: when someone asks for it,
Remige builds it and passes it a `Connection`. `providers/app_provider.py` is for the cases
where Remige can't guess on its own, such as an interface with more than one implementation.
See [Service container](../under-the-hood/container.md).

## The endpoint

The API receives the address and calls the service. Add the highlighted lines to `main.py`:

<!-- test: file main.py -->
```python title="main.py" hl_lines="6 8 16 21-25 33-39"
"""The web entry point, with FastAPI: uvicorn main:api --reload"""

from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel

from app.services.subscriptions import AlreadySubscribed, Subscriptions
from bootstrap.app import app
from remige import Application, Config, resolve
from remige.asgi import RemigeMiddleware

# The bridge between FastAPI and Remige: "for this parameter, ask the container for Config".
# You ask for the application's services the same way.
Settings = Annotated[Config, Depends(lambda: resolve(Config))]
SubscriptionsService = Annotated[Subscriptions, Depends(lambda: resolve(Subscriptions))]

router = APIRouter()  # the API endpoints


class SubscribeRequest(BaseModel):
    """What the API receives to subscribe."""

    email: str
    name: str | None = None


@router.get("/")
def index(config: Settings) -> dict[str, str]:
    return {"app": config.get_str("APP_NAME", "Newsletter"), "status": "ok"}


@router.post("/subscribers", status_code=202)
def subscribe(request: SubscribeRequest, subscriptions: SubscriptionsService) -> dict[str, str]:
    try:
        subscriptions.subscribe(request.email, request.name)
    except AlreadySubscribed:
        pass  # the same answer: who is on the list stays private
    return {"message": "Check your inbox to confirm the subscription."}


def create_api(application: Application) -> FastAPI:
    """The API, with a Remige scope per request: the tests create it with their own application."""
    api = FastAPI(title="Newsletter")
    api.add_middleware(RemigeMiddleware, application=application)
    api.include_router(router)
    return api


api = create_api(app)
```

- `SubscriptionsService` is the bridge, like `Settings` above it: "for this parameter, ask
  Remige for `Subscriptions`". It's built in the request's scope, with the request's
  connection.
- `SubscribeRequest` describes the body of the request: FastAPI reads it from the JSON and
  answers `422` on its own if `email` is missing.
- The answer is **the same** whether the address is new or already there. A different answer
  ("already subscribed") would let anyone find out who is on the list.
- `202 Accepted`: the subscription isn't complete until it's confirmed. The confirmation email
  arrives in the next chapter, and it's also what proves that the address exists.

Try it, after the `remige migrate` of chapter 3:

```bash
uvicorn main:api --reload
```

```bash
curl -X POST http://127.0.0.1:8000/subscribers \
  -H "Content-Type: application/json" \
  -d '{"email": "ada@example.com", "name": "Ada"}'
```

```text
{"message":"Check your inbox to confirm the subscription."}
```

Launch it twice: the answer doesn't change, and in the table there is still one row.

## The tests

The service is tested on its own, inside a scope. The API through the `client` fixture, which
`remige new` put in `tests/conftest.py`: it builds the API with the test's application, and
every request uses the test's database.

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
    assert first.json() == second.json()  # nothing reveals that Ada was already there
    with app.scope():  # what the API saved, read straight from the database
        assert app.resolve(Connection).table("subscribers").count() == 1
```

```bash
pytest
```

## What you have

| File | What it does |
|---|---|
| `app/services/subscriptions.py` | subscribes an address, once only |
| `main.py` | `POST /subscribers`, the same answer for everyone |
| `tests/test_subscriptions.py` | the service and the API, on the test's database |

Next: [confirming the address](confirm.md), with an email and a signed link.
