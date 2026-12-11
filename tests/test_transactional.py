"""Test di ``@transactional``: commit/rollback attorno ai metodi dei servizi."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable

import pytest

from remige import Application, NoActiveScopeError, ScopeMismatchError, get_active_scope, transactional

from .helpers import FakeResource


class Connessione(FakeResource):
    pass


class ContiService:
    def __init__(self, db: Connessione) -> None:
        self.db = db
        self.movimenti: list[str] = []

    @transactional(Connessione)
    def trasferisci(self, importo: int) -> int:
        self.movimenti.append(f"trasferimento {importo}")
        return importo

    @transactional(Connessione)
    def fallisce(self) -> None:
        raise ValueError("saldo insufficiente")

    @transactional(Connessione)
    def operazione_composta(self) -> None:
        self.trasferisci(10)  # transazione annidata: si unisce a quella esterna
        self.trasferisci(20)


class ServizioAsync:
    def __init__(self, db: Connessione) -> None:
        self.db = db

    @transactional(Connessione)
    async def esterna(self) -> None:
        await self.interna()  # transazione annidata: si unisce a quella esterna

    @transactional(Connessione)
    async def interna(self) -> None:
        await asyncio.sleep(0)


class SenzaCommit:
    """Connessione senza commit/rollback: @transactional non deve fallire."""


class ServizioSenzaCommit:
    @transactional(SenzaCommit)
    def esegui(self) -> str:
        return "ok"

    @transactional(SenzaCommit)
    async def esegui_async(self) -> str:
        return "ok"


class CommitCheRestituisceCoroutine:
    """``commit`` non è ``async def`` ma restituisce comunque una coroutine."""

    def commit(self) -> Awaitable[None]:
        return asyncio.sleep(0)

    def rollback(self) -> None:
        pass


class CommitCheRestituisceFuture:
    """``commit`` restituisce un awaitable che non è una coroutine (un ``Future``)."""

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()

    def commit(self) -> Awaitable[None]:
        return self.loop.create_future()

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        self.loop.close()


class ServizioCommitCoroutine:
    @transactional(CommitCheRestituisceCoroutine)
    def esegui(self) -> None:
        pass


class ServizioCommitFuture:
    @transactional(CommitCheRestituisceFuture)
    def esegui(self) -> None:
        pass


@pytest.fixture
def app_db(app: Application) -> Application:
    """L'``Application`` con ``Connessione`` registrata come ``scoped``."""
    app.scoped(Connessione)
    return app


def test_commit_su_successo(app_db: Application) -> None:
    with app_db.scope():
        conti = app_db.resolve(ContiService)
        assert conti.trasferisci(100) == 100
    assert (conti.db.commits, conti.db.rollbacks) == (1, 0)


def test_rollback_su_eccezione(app_db: Application) -> None:
    with app_db.scope():
        conti = app_db.resolve(ContiService)
        with pytest.raises(ValueError, match="saldo insufficiente"):
            conti.fallisce()
    assert (conti.db.commits, conti.db.rollbacks) == (0, 1)


def test_transazioni_annidate_fanno_un_solo_commit(app_db: Application) -> None:
    with app_db.scope():
        conti = app_db.resolve(ContiService)
        conti.operazione_composta()
    assert conti.db.commits == 1
    assert len(conti.movimenti) == 2


def test_dopo_una_transazione_la_successiva_fa_di_nuovo_commit(app_db: Application) -> None:
    with app_db.scope():
        conti = app_db.resolve(ContiService)
        conti.trasferisci(1)
        with pytest.raises(ValueError, match="saldo insufficiente"):
            conti.fallisce()
        conti.trasferisci(2)
    assert (conti.db.commits, conti.db.rollbacks) == (2, 1)


def test_usa_la_stessa_connessione_del_servizio(app_db: Application) -> None:
    with app_db.scope():
        conti = app_db.resolve(ContiService)
        conti.trasferisci(1)
        assert app_db.resolve(Connessione) is conti.db


def test_connessione_non_scoped_solleva_errore(app: Application) -> None:
    app.transient(Connessione)  # ogni risoluzione darebbe una connessione diversa
    with app.scope(), pytest.raises(ScopeMismatchError):
        app.resolve(ContiService).trasferisci(1)


def test_fuori_da_uno_scope_solleva_errore() -> None:
    conti = ContiService(Connessione())
    with pytest.raises(NoActiveScopeError):
        conti.trasferisci(1)


async def test_transazioni_async_annidate_fanno_un_solo_commit(app_db: Application) -> None:
    async with app_db.scope_async():
        servizio = app_db.resolve(ServizioAsync)
        await servizio.esterna()
    assert servizio.db.commits == 1


def test_connessione_senza_commit(app_db: Application) -> None:
    app_db.scoped(SenzaCommit)
    with app_db.scope():
        assert app_db.resolve(ServizioSenzaCommit).esegui() == "ok"


async def test_connessione_senza_commit_async(app_db: Application) -> None:
    app_db.scoped(SenzaCommit)
    async with app_db.scope_async():
        assert await app_db.resolve(ServizioSenzaCommit).esegui_async() == "ok"


def test_commit_che_restituisce_una_coroutine_in_metodo_sync(app_db: Application) -> None:
    app_db.scoped(CommitCheRestituisceCoroutine)
    with app_db.scope(), pytest.raises(TypeError):
        app_db.resolve(ServizioCommitCoroutine).esegui()


def test_commit_che_restituisce_un_future_in_metodo_sync(app_db: Application) -> None:
    app_db.scoped(CommitCheRestituisceFuture)
    with app_db.scope(), pytest.raises(TypeError):
        app_db.resolve(ServizioCommitFuture).esegui()


# -- azioni dopo il commit (listener after_commit, job in coda) ------------------------------


class Registro(FakeResource):
    """Una seconda connessione, per le transazioni annidate su due risorse."""


class DueRisorse:
    def __init__(self, db: Connessione, registro: Registro) -> None:
        self.db = db
        self.registro = registro
        self.fatto: list[str] = []

    @transactional(Connessione)
    def esterna(self) -> None:
        self.interna()
        assert self.fatto == []  # la transazione esterna è ancora aperta

    @transactional(Registro)
    def interna(self) -> None:
        get_active_scope().after_commit(lambda: self.fatto.append("dopo"))

    @transactional(Connessione)
    async def esterna_async(self) -> None:
        await self.interna_async()
        assert self.fatto == []

    @transactional(Registro)
    async def interna_async(self) -> None:
        get_active_scope().after_commit(lambda: self.fatto.append("dopo async"))


def test_after_commit_aspetta_la_transazione_piu_esterna(app_db: Application) -> None:
    app_db.scoped(Registro)
    with app_db.scope():
        servizio = app_db.resolve(DueRisorse)
        servizio.esterna()
        assert servizio.fatto == ["dopo"]
        get_active_scope().after_commit(lambda: servizio.fatto.append("subito"))  # fuori: subito
        assert servizio.fatto == ["dopo", "subito"]


async def test_after_commit_async_con_azioni_sincrone(app_db: Application) -> None:
    app_db.scoped(Registro)
    async with app_db.scope_async():
        servizio = app_db.resolve(DueRisorse)
        await servizio.esterna_async()
        assert servizio.fatto == ["dopo async"]
