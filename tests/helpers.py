"""Utility condivise dai test: finte risorse con id univoco, flag di stato e chiusure particolari."""

from __future__ import annotations

import itertools
import logging
from collections.abc import Iterator
from contextlib import contextmanager


class FakeResource:
    """Risorsa fittizia con id progressivo, usata per tracciare creazione/chiusura."""

    _counter = itertools.count(1)
    created: list[int] = []
    closed: list[int] = []

    def __init__(self) -> None:
        self.uid = next(FakeResource._counter)
        self.commits = 0
        self.rollbacks = 0
        self.is_closed = False
        FakeResource.created.append(self.uid)

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1

    def close(self) -> None:
        self.is_closed = True
        FakeResource.closed.append(self.uid)

    @classmethod
    def reset(cls) -> None:
        cls._counter = itertools.count(1)
        cls.created = []
        cls.closed = []


class SenzaChiusura:
    """Servizio senza ``close()``: lo scope deve semplicemente ignorarlo."""


class SoloAclose:
    """Servizio con solo ``aclose()``: uno scope sincrono non può chiuderlo."""

    def __init__(self) -> None:
        self.chiuso = False

    async def aclose(self) -> None:
        self.chiuso = True


class ChiusuraRotta:
    """Servizio il cui ``close()`` fallisce: lo scope deve registrarlo e andare avanti."""

    def close(self) -> None:
        raise RuntimeError("chiusura fallita")


@contextmanager
def righe_del_log(nome: str) -> Iterator[list[str]]:
    """Le righe scritte nel logger ``nome`` durante il blocco, come ``"LIVELLO messaggio"``.

    Prende anche le righe ``DEBUG``, qualunque sia il livello configurato.
    """
    righe: list[str] = []

    class Raccogli(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            righe.append(f"{record.levelname} {record.getMessage()}")

    logger = logging.getLogger(nome)
    gestore, livello = Raccogli(), logger.level
    logger.addHandler(gestore)
    logger.setLevel(logging.DEBUG)
    try:
        yield righe
    finally:
        logger.removeHandler(gestore)
        logger.setLevel(livello)


@contextmanager
def campi_del_log(nome: str) -> Iterator[list[dict[str, object]]]:
    """I campi di Remige delle righe scritte in ``nome`` durante il blocco: ``event.name`` e
    ``remige.*``, quelli che in JSON finiscono in ``attributes``. Anche le righe ``DEBUG``."""
    campi: list[dict[str, object]] = []

    class Raccogli(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            campi.append(
                {k: v for k, v in record.__dict__.items() if k == "event.name" or k.startswith("remige.")}
            )

    logger = logging.getLogger(nome)
    gestore, livello = Raccogli(), logger.level
    logger.addHandler(gestore)
    logger.setLevel(logging.DEBUG)
    try:
        yield campi
    finally:
        logger.removeHandler(gestore)
        logger.setLevel(livello)


@contextmanager
def senza_configurazione() -> Iterator[None]:
    """Il logging di Python come in un progetto nuovo o con uvicorn: nessuno ha configurato il
    logger radice. Pytest invece lo configura all'inizio di ogni test, per catturare le righe:
    per questo è un ``with`` nel test, non una fixture."""
    radice = logging.getLogger()
    gestori, radice.handlers = radice.handlers, []
    try:
        yield
    finally:
        radice.handlers = gestori
