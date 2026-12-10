"""``app.override()``: sostituire un servizio dentro un blocco."""

from __future__ import annotations

from abc import ABC, abstractmethod

import pytest

from remige import Application, ScopeMismatchError, transactional

from ..helpers import FakeResource


class Mailer(ABC):
    @abstractmethod
    def invia(self, a: str) -> str: ...


class SmtpMailer(Mailer):
    def invia(self, a: str) -> str:
        return f"smtp:{a}"


class FakeMailer(Mailer):
    def __init__(self) -> None:
        self.inviate: list[str] = []

    def invia(self, a: str) -> str:
        self.inviate.append(a)
        return f"finto:{a}"


class Registrazione:
    def __init__(self, mailer: Mailer) -> None:
        self.mailer = mailer


class Connessione(FakeResource):
    pass


class Conti:
    def __init__(self, db: Connessione) -> None:
        self.db = db

    @transactional(Connessione)
    def versa(self) -> None:
        pass


class Cache:
    def __init__(self, db: Connessione) -> None:
        self.db = db


@pytest.fixture
def app() -> Application:
    app = Application()
    app.singleton(Mailer, SmtpMailer)
    app.scoped(Connessione)
    return app


def test_sostituisce_dentro_il_blocco_e_ripristina_dopo(app: Application) -> None:
    vero = app.resolve(Mailer)
    with app.override(Mailer, FakeMailer()) as finto:
        assert app.resolve(Registrazione).mailer is finto
        app.resolve(Registrazione).mailer.invia("ada@example.com")
    assert finto.inviate == ["ada@example.com"]
    assert app.resolve(Mailer) is vero


def test_override_annidati(app: Application) -> None:
    with app.override(Mailer, FakeMailer()) as esterno:
        with app.override(Mailer, FakeMailer()) as interno:
            assert app.resolve(Mailer) is interno
        assert app.resolve(Mailer) is esterno
    assert isinstance(app.resolve(Mailer), SmtpMailer)


def test_servizio_non_registrato_torna_non_registrato(app: Application) -> None:
    class Orologio:
        pass

    with app.override(Orologio, Orologio()):
        assert app.container.is_registered(Orologio)
    assert not app.container.is_registered(Orologio)


def test_vale_subito_anche_nello_scope_aperto_e_non_viene_chiuso(app: Application) -> None:
    finta = Connessione()
    with app.scope():
        vera = app.resolve(Connessione)
        with app.override(Connessione, finta):
            assert app.resolve(Connessione) is finta
            app.resolve(Conti).versa()  # @transactional funziona: resta scoped
        assert app.resolve(Connessione) is vera
    assert finta.commits == 1
    assert not finta.is_closed  # la possiede il test, non Remige
    assert vera.is_closed


def test_mantiene_il_controllo_sugli_scope(app: Application) -> None:
    app.singleton(Cache)
    with app.override(Connessione, Connessione()), pytest.raises(ScopeMismatchError):
        app.resolve(Cache)


def test_rifiuta_un_oggetto_del_tipo_sbagliato(app: Application) -> None:
    with pytest.raises(TypeError, match="non è un'istanza"), app.override(Mailer, object()):
        pass
    assert isinstance(app.resolve(Mailer), SmtpMailer)
