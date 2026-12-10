"""Fixture condivise da tutti i test.

Struttura: le cartelle rispecchiano i pacchetti di ``src/remige``, quindi si può
testare un'area alla volta::

    pytest                                  # tutti i test unitari
    pytest tests/container                  # container, scope, autowiring
    pytest tests/modules/database           # database, pool e migrazioni
    pytest -k migrate                       # per nome
    pytest --cov                            # con la copertura
    pytest -m integration tests/integration # contro servizi veri (PostgreSQL), a parte

I test unitari non usano servizi veri: SQLite in un file temporaneo, psycopg e
psycopg_pool simulati. I test in ``tests/integration`` sì, e per questo non partono
con ``pytest``: vanno chiesti con ``-m integration``.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from remige import Application

from .helpers import FakeResource


@pytest.fixture
def app() -> Application:
    """Un'``Application`` vuota, senza provider."""
    return Application()


@pytest.fixture(autouse=True)
def _azzera_fake_resource() -> Iterator[None]:
    """Ogni test parte con i contatori di ``FakeResource`` azzerati."""
    FakeResource.reset()
    yield
