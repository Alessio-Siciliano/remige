"""Tests for ``@transactional``: commit/rollback around service methods."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable

import pytest

from remige import Application, NoActiveScopeError, ScopeMismatchError, transactional
from remige.container import get_active_scope

from .helpers import FakeResource


class Connection(FakeResource):
    pass


class AccountService:
    def __init__(self, db: Connection) -> None:
        self.db = db
        self.movements: list[str] = []

    @transactional(Connection)
    def transfer(self, amount: int) -> int:
        self.movements.append(f"transfer {amount}")
        return amount

    @transactional(Connection)
    def fail(self) -> None:
        raise ValueError("insufficient balance")

    @transactional(Connection)
    def compound_operation(self) -> None:
        self.transfer(10)  # nested transaction: it joins the outer one
        self.transfer(20)


class AsyncService:
    def __init__(self, db: Connection) -> None:
        self.db = db

    @transactional(Connection)
    async def outer(self) -> None:
        await self.inner()  # nested transaction: it joins the outer one

    @transactional(Connection)
    async def inner(self) -> None:
        await asyncio.sleep(0)


class NoCommit:
    """A connection without commit/rollback: @transactional must not fail."""


class NoCommitService:
    @transactional(NoCommit)
    def run(self) -> str:
        return "ok"

    @transactional(NoCommit)
    async def run_async(self) -> str:
        return "ok"


class CommitReturningCoroutine:
    """``commit`` is not ``async def`` but still returns a coroutine."""

    def commit(self) -> Awaitable[None]:
        return asyncio.sleep(0)

    def rollback(self) -> None:
        pass


class CommitReturningFuture:
    """``commit`` returns an awaitable that is not a coroutine (a ``Future``)."""

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()

    def commit(self) -> Awaitable[None]:
        return self.loop.create_future()

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        self.loop.close()


class CoroutineCommitService:
    @transactional(CommitReturningCoroutine)
    def run(self) -> None:
        pass


class FutureCommitService:
    @transactional(CommitReturningFuture)
    def run(self) -> None:
        pass


@pytest.fixture
def app_db(app: Application) -> Application:
    """The ``Application`` with ``Connection`` registered as ``scoped``."""
    app.scoped(Connection)
    return app


def test_commit_on_success(app_db: Application) -> None:
    with app_db.scope():
        accounts = app_db.resolve(AccountService)
        assert accounts.transfer(100) == 100
    assert (accounts.db.commits, accounts.db.rollbacks) == (1, 0)


def test_rollback_on_exception(app_db: Application) -> None:
    with app_db.scope():
        accounts = app_db.resolve(AccountService)
        with pytest.raises(ValueError, match="insufficient balance"):
            accounts.fail()
    assert (accounts.db.commits, accounts.db.rollbacks) == (0, 1)


def test_nested_transactions_commit_only_once(app_db: Application) -> None:
    with app_db.scope():
        accounts = app_db.resolve(AccountService)
        accounts.compound_operation()
    assert accounts.db.commits == 1
    assert len(accounts.movements) == 2


def test_after_a_transaction_the_next_one_commits_again(app_db: Application) -> None:
    with app_db.scope():
        accounts = app_db.resolve(AccountService)
        accounts.transfer(1)
        with pytest.raises(ValueError, match="insufficient balance"):
            accounts.fail()
        accounts.transfer(2)
    assert (accounts.db.commits, accounts.db.rollbacks) == (2, 1)


def test_uses_the_same_connection_as_the_service(app_db: Application) -> None:
    with app_db.scope():
        accounts = app_db.resolve(AccountService)
        accounts.transfer(1)
        assert app_db.resolve(Connection) is accounts.db


def test_non_scoped_connection_raises_an_error(app: Application) -> None:
    app.transient(Connection)  # every resolution would give a different connection
    with (
        app.scope(),
        pytest.raises(ScopeMismatchError, match="needs 'Connection' to be registered as scoped"),
    ):
        app.resolve(AccountService).transfer(1)


def test_outside_a_scope_raises_an_error() -> None:
    accounts = AccountService(Connection())
    with pytest.raises(NoActiveScopeError):
        accounts.transfer(1)


async def test_nested_async_transactions_commit_only_once(app_db: Application) -> None:
    async with app_db.scope_async():
        service = app_db.resolve(AsyncService)
        await service.outer()
    assert service.db.commits == 1


def test_connection_without_commit(app_db: Application) -> None:
    app_db.scoped(NoCommit)
    with app_db.scope():
        assert app_db.resolve(NoCommitService).run() == "ok"


async def test_connection_without_commit_async(app_db: Application) -> None:
    app_db.scoped(NoCommit)
    async with app_db.scope_async():
        assert await app_db.resolve(NoCommitService).run_async() == "ok"


def test_commit_returning_a_coroutine_in_a_sync_method(app_db: Application) -> None:
    app_db.scoped(CommitReturningCoroutine)
    with app_db.scope(), pytest.raises(TypeError, match="cannot be awaited in a synchronous function"):
        app_db.resolve(CoroutineCommitService).run()


def test_commit_returning_a_future_in_a_sync_method(app_db: Application) -> None:
    app_db.scoped(CommitReturningFuture)
    with app_db.scope(), pytest.raises(TypeError):
        app_db.resolve(FutureCommitService).run()


# -- actions after the commit (after_commit listeners, queued jobs) --------------------------


class Ledger(FakeResource):
    """A second connection, for nested transactions on two resources."""


class TwoResources:
    def __init__(self, db: Connection, ledger: Ledger) -> None:
        self.db = db
        self.ledger = ledger
        self.done: list[str] = []

    @transactional(Connection)
    def outer(self) -> None:
        self.inner()
        assert self.done == []  # the outer transaction is still open

    @transactional(Ledger)
    def inner(self) -> None:
        get_active_scope().after_commit(lambda: self.done.append("after"))

    @transactional(Connection)
    async def outer_async(self) -> None:
        await self.inner_async()
        assert self.done == []

    @transactional(Ledger)
    async def inner_async(self) -> None:
        get_active_scope().after_commit(lambda: self.done.append("after async"))


def test_after_commit_waits_for_the_outermost_transaction(app_db: Application) -> None:
    app_db.scoped(Ledger)
    with app_db.scope():
        service = app_db.resolve(TwoResources)
        service.outer()
        assert service.done == ["after"]
        get_active_scope().after_commit(lambda: service.done.append("now"))  # outside: right away
        assert service.done == ["after", "now"]


async def test_async_after_commit_with_sync_actions(app_db: Application) -> None:
    app_db.scoped(Ledger)
    async with app_db.scope_async():
        service = app_db.resolve(TwoResources)
        await service.outer_async()
        assert service.done == ["after async"]
