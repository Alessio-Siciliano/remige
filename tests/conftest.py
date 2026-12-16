"""Fixtures shared by all the tests.

Layout: the folders mirror the packages of ``src/remige``, so you can test one area at a
time::

    pytest                                  # all the unit tests
    pytest tests/container                  # container, scopes, autowiring
    pytest tests/modules/database           # database, pool and migrations
    pytest -k migrate                       # by name
    pytest --cov                            # with coverage
    pytest -m integration tests/integration # against real services (PostgreSQL), separately

The unit tests use no real services: SQLite in a temporary file, psycopg and psycopg_pool
faked. The tests in ``tests/integration`` do, and that's why ``pytest`` doesn't run them: ask
for them with ``-m integration``.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from remige import Application

from .helpers import FakeResource


@pytest.fixture
def app() -> Application:
    """An empty ``Application``, without providers."""
    return Application()


@pytest.fixture(autouse=True)
def _reset_fake_resource() -> Iterator[None]:
    """Every test starts with the ``FakeResource`` counters at zero."""
    FakeResource.reset()
    yield
