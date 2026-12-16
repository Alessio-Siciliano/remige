"""``app.override()``: replacing a service inside a block."""

from __future__ import annotations

from abc import ABC, abstractmethod

import pytest

from remige import Application, ScopeMismatchError, transactional

from ..helpers import FakeResource


class Mailer(ABC):
    @abstractmethod
    def send(self, to: str) -> str: ...


class SmtpMailer(Mailer):
    def send(self, to: str) -> str:
        return f"smtp:{to}"


class FakeMailer(Mailer):
    def __init__(self) -> None:
        self.sent: list[str] = []

    def send(self, to: str) -> str:
        self.sent.append(to)
        return f"fake:{to}"


class Signup:
    def __init__(self, mailer: Mailer) -> None:
        self.mailer = mailer


class Connection(FakeResource):
    pass


class Accounts:
    def __init__(self, db: Connection) -> None:
        self.db = db

    @transactional(Connection)
    def deposit(self) -> None:
        pass


class Cache:
    def __init__(self, db: Connection) -> None:
        self.db = db


@pytest.fixture
def app() -> Application:
    app = Application()
    app.singleton(Mailer, SmtpMailer)
    app.scoped(Connection)
    return app


def test_replaces_inside_the_block_and_restores_after(app: Application) -> None:
    real = app.resolve(Mailer)
    with app.override(Mailer, FakeMailer()) as fake:
        assert app.resolve(Signup).mailer is fake
        app.resolve(Signup).mailer.send("ada@example.com")
    assert fake.sent == ["ada@example.com"]
    assert app.resolve(Mailer) is real


def test_nested_overrides(app: Application) -> None:
    with app.override(Mailer, FakeMailer()) as outer:
        with app.override(Mailer, FakeMailer()) as inner:
            assert app.resolve(Mailer) is inner
        assert app.resolve(Mailer) is outer
    assert isinstance(app.resolve(Mailer), SmtpMailer)


def test_unregistered_service_goes_back_to_unregistered(app: Application) -> None:
    class Clock:
        pass

    with app.override(Clock, Clock()):
        assert app.container.is_registered(Clock)
    assert not app.container.is_registered(Clock)


def test_applies_at_once_in_the_open_scope_and_is_not_closed(app: Application) -> None:
    fake = Connection()
    with app.scope():
        real = app.resolve(Connection)
        with app.override(Connection, fake):
            assert app.resolve(Connection) is fake
            app.resolve(Accounts).deposit()  # @transactional works: it stays scoped
        assert app.resolve(Connection) is real
    assert fake.commits == 1
    assert not fake.is_closed  # the test owns it, not Remige
    assert real.is_closed


def test_keeps_the_scope_checks(app: Application) -> None:
    app.singleton(Cache)
    with app.override(Connection, Connection()), pytest.raises(ScopeMismatchError):
        app.resolve(Cache)


def test_rejects_an_object_of_the_wrong_type(app: Application) -> None:
    with pytest.raises(TypeError, match="is not an instance"), app.override(Mailer, object()):
        pass
    assert isinstance(app.resolve(Mailer), SmtpMailer)
