---
title: "Events"
---

A user signs up. Then a welcome email has to go out, the statistics have to be updated and the
sales team wants a notification. Without events, `register()` does all of it itself, and
every new "and then also..." means changing it again.

With events, `register()` only says **what happened** ("a user has registered") and moves on.
Whoever is interested reacts, each in its own class. `register()` doesn't know them, and
adding a reaction doesn't touch it.

```python
self.events.dispatch(UserRegistered(user_id=user_id, email=email))
```

## Enabling it

The module is **off** until you add `EventsProvider` to the application's providers. In a project
created with `remige new` the list is `ENABLED_PROVIDERS`, in `bootstrap/app.py`:

```python title="bootstrap/app.py"
from providers.app_provider import AppProvider
from remige import Application, EventsProvider

ENABLED_PROVIDERS = [
    EventsProvider,
    AppProvider,
]

app = Application(providers=ENABLED_PROVIDERS)
```

With `EventsProvider` you can ask for `Events`, providers can have the `listen` dict, and
`remige` gets `event:list`, `make:event` and `make:listener`. Without it, a provider with a
non-empty `listen` dict stops `Application(...)` at startup with a message saying to add
`EventsProvider` (otherwise the listeners would listen to nothing, silently). Listeners with
`queued = True` also need `QueueProvider`.

## Functions

| Function | Async | What it does |
|---|---|---|
| `Events(app)` | — | the service: ask for it in the constructor, the container creates it once (singleton) |
| `listen(event, listener)` | — | links `listener` (a class with `handle(event)`, or a function) to the `event` class and its subclasses; the same link twice counts once |
| `listeners()` | — | every link, event by event: `{Event: [listener, ...]}` (`remige event:list` shows them) |
| `listeners_for(event)` | — | the listeners of the `event` class: its own first, then those of its parents, each once |
| `dispatch(event)` | `dispatch_async` | delivers `event` to its listeners, one after another (`after_commit` ones wait for the commit, `queued` ones go on the queue); an exception reaches the caller. `dispatch` raises `AsyncResourceError` with an `async def handle` listener, `dispatch_async` awaits it |
| `FakeEvents()` | — | for tests: records the events in the `dispatched` list instead of running the listeners (both `dispatch` and `dispatch_async`) |
| `FakeEvents.events(event_class)` | — | the recorded events of that class (or its subclasses), to inspect them |
| `FakeEvents.assert_dispatched(event_class, where=None)` | — | checks that at least one was dispatched (with `where`, one for which it returns `True`) |
| `FakeEvents.assert_dispatched_times(event_class, times)` | — | checks that exactly `times` were dispatched |
| `FakeEvents.assert_not_dispatched(event_class)` | — | checks that none was dispatched |
| `FakeEvents.assert_nothing_dispatched()` | — | checks that no event at all was dispatched |

## The words, in plain terms

If you have never used events, these are the five words you will meet on this page:

| Word | What it is | Example |
|---|---|---|
| **event** | a small class with the data of **something that has happened**. The name is in the past tense | `UserRegistered(user_id=7, email="ada@example.com")` |
| **listener** | a class with a `handle(event)` method that **reacts** to an event | `SendWelcomeEmail`, `UpdateStatistics` |
| **dispatch** | "launch" an event: Remige hands it to every listener linked to it, one after another | `events.dispatch(UserRegistered(...))` |
| **listen** | the dictionary that **links** each event to its listeners | `listen = {UserRegistered: [SendWelcomeEmail]}` |
| **`Events`** | the service that does all this: ask for it in the constructor, like any other | `def __init__(self, events: Events)` |

An everyday comparison: a newspaper prints the news (the **event**) without knowing who will
read it; the subscribers (the **listeners**) each read it and do something different. Printing
the paper is the **dispatch**; the list of subscribers is **`listen`**.

## A complete example

An online shop. Creating an order launches `OrderCreated`; one listener reserves the goods in
the warehouse (in the same transaction as the order), another sends the confirmation email,
but **only once the order is really saved**. The second order fails at payment: its
transaction is rolled back, and no email goes out.

Copy the code into `app.py` and run it with `python app.py`: it uses a SQLite file, nothing
else is needed.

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

1.  The **event**: just data, in a frozen dataclass (it describes something that has already
    happened, nobody should change it).
2.  A **listener**: its dependencies arrive in the constructor, as in any service. It gets the
    **same connection** as `Orders`, so its insert is part of the order's transaction.
3.  `after_commit = True`: inside a `@transactional` method this listener waits for the
    commit, and does not run at all if there is a rollback.
4.  The links: `OrderCreated` has two listeners, called in this order.
5.  The **dispatch**. `Orders` knows nothing about warehouses or emails.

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

Reading the output:

- for Ada, the warehouse reacts **right away** (inside the transaction), the email **at the
  end**, after the commit;
- for Bob, the warehouse reacts too, but the rollback cancels both the order and the stock
  move. The email, which was waiting for the commit, is **never sent**: Bob doesn't receive a
  confirmation for an order that doesn't exist.

## When to use them

Events are worth it when **one action has several consequences**, and those consequences are
not the action's job:

- after a sign-up: welcome email, statistics, notification to the team;
- after a payment: invoice, stock update, audit log;
- after an import: clear the cache, notify whoever started it.

When there is only one consequence and it is part of the action itself (saving the order's
rows, checking the stock before accepting it), an ordinary method call is simpler and
clearer. Events are not a goal in themselves.

## 1. Writing an event

An event is a class with data: a dataclass, preferably `frozen=True` (nobody changes it after
it has been launched). The name says what happened, in the **past tense**:
`UserRegistered`, `OrderShipped`, `PasswordChanged`.

```python title="app/events/user_registered.py"
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class UserRegistered:
    user_id: int
    email: str
```

`remige make:event` creates the file for you, in `app/events/` (setting `EVENTS_PATH`):

```text
$ remige make:event UserRegistered
Created: app/events/user_registered.py
```

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Ids, not objects</span>


Put in the event the **ids** and the few data the listeners need, not whole objects or
connections. A listener that needs more reads it from the database. This is also what
allows a listener to run [in the queue](#6-in-the-background-queued), where the event is
saved as JSON.

</div>
</div>

## 2. Writing a listener

A listener is a class with a `handle(event)` method. It asks for its dependencies in the
constructor: the container creates it **at the moment of the event**, in the current scope, so
it receives the same `scoped` instances (the same connection, for example) as the code that
launched the event.

```python title="app/listeners/send_welcome_email.py"
from app.events.user_registered import UserRegistered
from remige.modules.mail import Mailer, Message


class SendWelcomeEmail:
    def __init__(self, mailer: Mailer) -> None:
        self.mailer = mailer

    def handle(self, event: UserRegistered) -> None:
        self.mailer.send(Message(to=event.email, subject="Welcome!", text="Glad to have you."))
```

`remige make:listener` creates it in `app/listeners/` (setting `LISTENERS_PATH`); with
`--event` the file already imports the event and has `handle` typed:

```text
$ remige make:listener SendWelcomeEmail --event UserRegistered
Created: app/listeners/send_welcome_email.py
Next: add it to the `listen` dictionary of a provider: UserRegistered: [SendWelcomeEmail]
```

For a very small reaction, a plain **function** works too (no dependencies, no options):

```python
def log_sign_up(event: UserRegistered) -> None:
    print(f"new user: {event.email}")
```

## 3. Linking them: the `listen` dictionary

The links are written in a dictionary called `listen`, on **any** of your providers: event →
list of listeners, called in that order.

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

1.  The same listener can listen to several events: `handle` receives whichever was
    launched (type it as `UserRegistered | OrderPaid`).

- Several providers can each have their own `listen`: the links add up. In a large project
  each area (users, orders, billing) keeps its own.
- The dictionary is checked when the application starts: a listener without `handle`
  stops `Application(...)` straight away, not at the first event.
- `EventsProvider` must be among the providers ([Enabling it](#enabling-it)): if a provider has
  `listen` and it's missing, `Application(...)` stops right away instead of ignoring the listeners.

You can also link by hand, for example in a provider's `boot()`:

```python
def boot(self) -> None:
    events = self.app.resolve(Events)
    events.listen(UserRegistered, log_sign_up)
```

## 4. Dispatching an event

Ask for `Events` in the constructor and call `dispatch` with an **instance** of the event:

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

What `dispatch` does:

- it calls the listeners **one after another, right away** (unless they are `after_commit` or
  `queued`, see below), and returns when they have finished;
- if a listener raises an exception, the exception reaches whoever called `dispatch`. Inside
  `@transactional` this means rollback: the user is not saved;
- an event with no listeners is not an error: nothing happens.

## 5. After the commit: `after_commit`

Some reactions must happen **only if the data has really been saved**: an email, a call to
another service, a message on a chat. If the transaction ends in a rollback, the email would
announce something that doesn't exist.

```python title="app/listeners/send_welcome_email.py"
class SendWelcomeEmail:
    after_commit = True

    def handle(self, event: UserRegistered) -> None:
        ...
```

| Where `dispatch` is called | Listener without `after_commit` | Listener with `after_commit = True` |
|---|---|---|
| outside a transaction | runs right away | runs right away |
| inside `@transactional` | runs right away, **inside** the transaction | waits for the **commit**, then runs |
| inside `@transactional` that ends in a rollback | has run, and its database changes are cancelled | **never runs** |

With nested `@transactional` methods, it waits for the commit of the **outermost** one, the
one that really writes to the database.

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">Why on the listener and not on `dispatch`?</span>


Whether to wait for the commit depends on what the listener does (an email: yes; a row in
the same transaction: no), not on who launches the event. Written on the listener, it is
decided once and holds everywhere the event is launched.

</div>
</div>

## 6. In the background: `queued`

A listener that is slow (an email through a slow server, a PDF, a call to an external API)
shouldn't keep the user waiting. With `queued = True` the listener doesn't run during the
`dispatch`: it becomes a **job in the queue**, and a separate process, the worker, runs it.

```python title="app/listeners/send_welcome_email.py"
class SendWelcomeEmail:
    queued = True
    tries = 3          # up to 3 attempts
    backoff = [10, 60] # wait 10 s before the 2nd, 60 s before the 3rd
    queue = "emails"   # a queue of its own (optional)

    def __init__(self, mailer: Mailer) -> None:
        self.mailer = mailer

    def handle(self, event: UserRegistered) -> None:
        ...

    def failed(self, event: UserRegistered, error: BaseException) -> None:
        ...  # all the attempts have failed: warn someone
```

- It also needs `QueueProvider` among the providers (without it, the event's first `dispatch`
  stops and says to add it) and, in production, `QUEUE_DRIVER=database` with
  `remige queue:work` running. Everything about queues is in
  [Queues and jobs](queues.md).
- Inside a transaction it is queued **after the commit**, like any job: `after_commit` is
  implicit.
- The event is saved in the queue as JSON, so its fields must be
  [types that can be saved](queues.md#3-what-can-go-in-a-job): ids, text, numbers, dates.
- The listener class must be importable (in a module, not defined inside a function), because
  the worker is another process and finds it by name.
- The worker runs it only if it is **still a listener of that event** in `listen`: a job can't
  call the `handle()` of any other class. If you remove a listener from `listen`, its jobs
  still in the queue fail ("isn't a listener of UserRegistered") and go among the
  [failed jobs](queues.md#6-failed-jobs).

## 7. Families of events

A listener linked to a class also receives the events of its **subclasses**. This is useful
for a reaction common to a whole family:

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
        UserEvent: [WriteAuditLog],         # receives UserRegistered AND UserDeleted
        UserRegistered: [SendWelcomeEmail], # only UserRegistered
    }
```

The listeners of the event's own class come first, then those of its parents. A listener is
never called twice for the same event.

## 8. Async code

In `async` code use `await events.dispatch_async(...)`: listeners with `async def handle` are
awaited, the others are called normally.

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

A plain `dispatch` with an async listener raises `AsyncResourceError`, which tells you to
use `dispatch_async`: an `async` listener is never silently skipped.

## 9. Seeing all the links: `event:list`

`remige event:list` shows every event and its listeners, with their options:

```text
$ remige event:list
OrderPaid
  → SendInvoice   (queued)
  → UpdateStatistics
UserRegistered
  → SendWelcomeEmail   (after_commit)
  → UpdateStatistics
```

## 10. In tests: `FakeEvents`

To check that an action launches the right event, without running the listeners, replace
`Events` with `FakeEvents`: it records the events instead of delivering them.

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

The assertions are in [the table of functions](#functions).

A listener, on the other hand, is tested like any class: create it with fake dependencies and
call `handle` with an event.

```python
def test_welcome_email() -> None:
    mailer = FakeMailer()
    SendWelcomeEmail(mailer).handle(UserRegistered(user_id=1, email="ada@example.com"))
    assert mailer.sent_to("ada@example.com")
```

## Commands

| Command | What it does |
|---|---|
| `remige make:event NAME [--path FOLDER]` | creates the event in `EVENTS_PATH` (default `app/events`) |
| `remige make:listener NAME [--event EVENT] [--path FOLDER]` | creates the listener in `LISTENERS_PATH` (default `app/listeners`); with `--event` it imports the event from `EVENTS_PATH` |
| `remige event:list` | shows every event and its listeners |

The names are in `CamelCase`; the file is in `snake_case` (`SendWelcomeEmail` →
`send_welcome_email.py`). An existing file is never overwritten. The generated files come
from templates you can replace with your own in `stubs/` (`event.stub`, `listener.stub`).
