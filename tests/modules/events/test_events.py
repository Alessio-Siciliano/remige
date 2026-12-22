"""Events and listeners: dispatch, after_commit, queued listeners, event families, FakeEvents."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from remige import (
    Application,
    AsyncResourceError,
    Config,
    DatabaseProvider,
    EventsProvider,
    QueueProvider,
    ServiceProvider,
    transactional,
)
from remige.modules.database import AsyncConnection, Connection
from remige.modules.events import Events, FakeEvents
from remige.modules.events.events import CallQueuedListener
from remige.modules.queue import FakeQueue, Queue
from remige.modules.queue.worker import Worker, WorkerOptions

from ...helpers import TEST_APP_KEY, log_lines
from ..queue.sample import (
    LOG,
    Audit,
    Queued,
    QueuedAsync,
    QueuedPlain,
    RecordStat,
    SendEmail,
    SendEmailAsync,
    UserDeleted,
    UserEvent,
    UserRegistered,
)


@pytest.fixture(autouse=True)
def _empty_log() -> Iterator[None]:
    LOG.clear()
    yield
    LOG.clear()


class AppProvider(ServiceProvider):
    listen = {
        UserRegistered: [RecordStat, SendEmail],
        UserEvent: Audit,  # a single listener, even without a list
    }


def make_app(tmp_path: Path, *providers: type[ServiceProvider], **config: str) -> Application:
    settings = {
        "DATABASE_URL": f"sqlite:///{tmp_path / 'db.sqlite3'}",
        "APP_KEY": TEST_APP_KEY,
        "QUEUE_DRIVER": "sync",
        **config,
    }
    app = Application(
        providers=[DatabaseProvider, EventsProvider, QueueProvider, *providers], config=Config(settings)
    )
    with app.scope():
        db = app.resolve(Connection)
        db.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, email TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS stats (id INTEGER PRIMARY KEY, name TEXT)")
        db.commit()
    return app


class Signup:
    def __init__(self, db: Connection, events: Events) -> None:
        self.db = db
        self.events = events

    @transactional(Connection)
    def register(self, email: str, fail: bool = False) -> int:
        user_id = int(self.db.table("users").insert_get_id({"email": email}))
        self.events.dispatch(UserRegistered(user_id, email))
        assert f"mail to {email}" not in LOG  # after_commit: the mail waits for the commit
        if fail:
            raise ValueError("rollback")
        return user_id


def test_dispatch_runs_the_listeners_in_order(tmp_path: Path) -> None:
    app = make_app(tmp_path, AppProvider)
    with app.scope():
        app.resolve(Events).dispatch(UserRegistered(1, "ada@example.com"))
    assert LOG == ["stat 1", "mail to ada@example.com", "audit UserRegistered"]
    LOG.clear()
    with app.scope():
        app.resolve(Events).dispatch(UserDeleted(1))  # only the listener of the family
    assert LOG == ["audit UserDeleted"]


def test_after_commit_and_rollback(tmp_path: Path) -> None:
    app = make_app(tmp_path, AppProvider)
    with app.scope():
        app.resolve(Signup).register("ada@example.com")
    assert LOG == ["stat 1", "audit UserRegistered", "mail to ada@example.com"]

    LOG.clear()
    with app.scope(), pytest.raises(ValueError):
        app.resolve(Signup).register("bob@example.com", fail=True)
    # the stat was in the transaction: undone; the mail never went out
    assert LOG == ["stat 2", "audit UserRegistered"]
    with app.scope():
        db = app.resolve(Connection)
        assert db.table("users").pluck("email") == ["ada@example.com"]
        assert db.table("stats").pluck("name") == ["registered 1"]


def test_function_listener_and_outside_a_scope(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    events = app.resolve(Events)
    events.listen(UserDeleted, lambda event: LOG.append(f"function {event.user_id}"))
    events.listen(UserDeleted, Audit)
    events.listen(UserDeleted, Audit)  # twice: counts once
    events.dispatch(UserDeleted(5))  # no scope: the container creates the listeners anyway
    assert LOG == ["function 5", "audit UserDeleted"]
    events.listen(UserRegistered, SendEmail)
    with app.scope():  # after_commit outside a transaction: right away
        events.dispatch(UserRegistered(6, "eva@example.com"))
    assert LOG[-1] == "mail to eva@example.com"


def test_async_listener(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    events = app.resolve(Events)
    events.listen(UserRegistered, SendEmailAsync)
    with pytest.raises(AsyncResourceError, match="dispatch_async"):
        events.dispatch(UserRegistered(1, "ada@example.com"))


class SignupAsync:
    def __init__(self, db: AsyncConnection, events: Events) -> None:
        self.db = db
        self.events = events

    @transactional(AsyncConnection)
    async def register(self, email: str) -> None:
        await self.db.execute("INSERT INTO users (email) VALUES (?)", (email,))
        await self.events.dispatch_async(UserRegistered(1, email))
        assert LOG == ["audit UserRegistered"]


async def test_dispatch_async_and_async_after_commit(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    events = app.resolve(Events)
    events.listen(UserRegistered, Audit)
    events.listen(UserRegistered, SendEmailAsync)
    async with app.scope_async():
        await app.resolve(SignupAsync).register("ada@example.com")
    assert LOG == ["audit UserRegistered", "mail async to ada@example.com"]

    LOG.clear()
    await events.dispatch_async(UserRegistered(2, "bob@example.com"))  # outside transactions: right away
    assert LOG == ["audit UserRegistered", "mail async to bob@example.com"]


def test_an_async_action_after_a_sync_commit_is_an_error(tmp_path: Path) -> None:
    app = make_app(tmp_path)

    async def action() -> None:  # pragma: no cover - never runs
        LOG.append("never")

    class Service:
        def __init__(self, db: Connection) -> None:
            self.db = db

        @transactional(Connection)
        def work(self) -> None:
            from remige.container import get_active_scope

            get_active_scope().after_commit(action)

    with app.scope(), pytest.raises(AsyncResourceError, match="async def"):
        app.resolve(Service).work()
    assert LOG == []


def test_queued_listener(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    events = app.resolve(Events)
    events.listen(UserRegistered, Queued)
    with app.override(Queue, FakeQueue()) as queue:
        events.dispatch(UserRegistered(1, "ada@example.com"))
    job = queue.jobs(CallQueuedListener)[0]
    assert queue.pushed[0].queue == "mail"
    assert job.listener == "tests.modules.queue.sample:Queued"
    assert job.event == UserRegistered(1, "ada@example.com")
    assert (job._max_tries(), job._retry_delay(1), job._description()) == (2, 7, "Queued (UserRegistered)")
    assert LOG == []

    # with QUEUE_DRIVER=sync it runs right away, through the queue
    events.dispatch(UserRegistered(2, "bob@example.com"))
    assert LOG == ["queued bob@example.com"]


async def test_queued_listener_with_dispatch_async(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    events = app.resolve(Events)
    events.listen(UserRegistered, Queued)
    await events.dispatch_async(UserRegistered(3, "eva@example.com"))
    assert LOG == ["queued eva@example.com"]


def test_queued_listener_in_the_worker(tmp_path: Path) -> None:
    app = make_app(tmp_path, QUEUE_DRIVER="database", MIGRATIONS_PATH=str(tmp_path / "migrations"))
    assert app.console.run(["queue:table"]) == 0
    assert app.console.run(["migrate"]) == 0
    events = app.resolve(Events)
    for listener in (Queued, QueuedAsync, QueuedPlain):
        events.listen(UserRegistered, listener)
    events.dispatch(UserRegistered(1, "ada@example.com"))

    queue = app.resolve(Queue)
    worker = Worker(app, queue)  # type: ignore[arg-type]
    with log_lines("remige.queue") as lines:
        assert worker.run(WorkerOptions(queues=["mail", "default"], stop_when_empty=True)) == 3
    assert LOG == ["queued ada@example.com", "queued async failed: async listener broken"]
    assert any(line.startswith("ERROR Job QueuedPlain (UserRegistered): failed") for line in lines)


def test_a_queued_job_runs_only_a_listener_of_its_event(tmp_path: Path) -> None:
    app = make_app(tmp_path)  # Queued isn't a listener of UserRegistered here
    job = CallQueuedListener("tests.modules.queue.sample:Queued", UserRegistered(1, "ada@example.com"))
    with app.scope() as scope, pytest.raises(TypeError, match="Queued isn't a listener of UserRegistered"):
        job._call(scope)
    assert LOG == []


def test_binding_errors(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    events = app.resolve(Events)
    with pytest.raises(TypeError, match="the event class"):
        events.listen(UserRegistered(1, "x"), Audit)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="handle\\(event\\) method"):
        events.listen(UserRegistered, int)
    with pytest.raises(TypeError, match="not 42"):
        events.listen(UserRegistered, 42)  # type: ignore[arg-type]

    class WrongListen(ServiceProvider):
        listen = [UserRegistered]

    with pytest.raises(TypeError, match="must be a dictionary"):
        make_app(tmp_path / "b", WrongListen)


def test_queued_listener_without_queue_or_function(tmp_path: Path) -> None:
    app = Application(providers=[EventsProvider], config=Config({}))
    events = app.resolve(Events)
    events.listen(UserRegistered, Queued)
    with pytest.raises(TypeError, match="QueueProvider"):
        events.dispatch(UserRegistered(1, "x"))

    def function(event: object) -> None:  # pragma: no cover - never runs
        pass

    function.queued = True  # type: ignore[attr-defined]
    with pytest.raises(TypeError, match="Only a class listener"):
        events._queue(function, UserRegistered(1, "x"))


def test_providers_registered_after_startup(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    events = app.resolve(Events)
    assert events.listeners() == {}
    app.register_provider(AppProvider)
    assert events.listeners()[UserRegistered] == [RecordStat, SendEmail]
    assert events.listeners_for(UserDeleted) == [Audit]


def test_fake_events(tmp_path: Path) -> None:
    app = make_app(tmp_path, AppProvider)
    with app.override(Events, FakeEvents()) as events:
        with app.scope():
            app.resolve(Signup).register("ada@example.com")
    assert LOG == []  # no listener ran
    events.assert_dispatched(UserRegistered)
    events.assert_dispatched(UserRegistered, lambda e: e.email == "ada@example.com")
    events.assert_dispatched(UserEvent)
    events.assert_dispatched_times(UserRegistered, 1)
    events.assert_not_dispatched(UserDeleted)
    assert events.listeners() == {} and events.listeners_for(UserRegistered) == []
    with pytest.raises(AssertionError, match="matching the given condition"):
        events.assert_dispatched(UserRegistered, lambda e: e.email == "bob@example.com")
    with pytest.raises(AssertionError, match="No UserDeleted event dispatched."):
        events.assert_dispatched(UserDeleted)
    with pytest.raises(AssertionError, match="Expected 2 UserRegistered events, dispatched 1."):
        events.assert_dispatched_times(UserRegistered, 2)
    with pytest.raises(AssertionError, match="was dispatched"):
        events.assert_not_dispatched(UserRegistered)
    with pytest.raises(AssertionError, match="UserRegistered"):
        events.assert_nothing_dispatched()
    FakeEvents().assert_nothing_dispatched()


async def test_fake_events_async() -> None:
    events = FakeEvents()
    await events.dispatch_async(UserDeleted(1))
    assert events.events(UserDeleted) == [UserDeleted(1)]


def test_a_listener_on_event_and_family_runs_once(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    events = app.resolve(Events)
    events.listen(UserDeleted, Audit)
    events.listen(UserEvent, Audit)
    assert events.listeners_for(UserDeleted) == [Audit]
