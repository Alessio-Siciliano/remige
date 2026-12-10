"""Test di integrazione: contro un PostgreSQL vero, non simulato.

Non partono con ``pytest``: si chiedono con ``pytest -m integration tests/integration`` e
servono l'extra ``remige[postgres]`` e un server in ``REMIGE_TEST_POSTGRES_URL``::

    docker run -d --name remige-pg -e POSTGRES_PASSWORD=remige -p 55432:5432 postgres:17
    REMIGE_TEST_POSTGRES_URL=postgresql://postgres:remige@localhost:55432/postgres \
        pytest -m integration tests/integration

Verificano quello che i test unitari non possono: che l'SQL e i driver funzionino davvero
su PostgreSQL. In CI girano in un job a parte, con un container di PostgreSQL.
"""

from __future__ import annotations

import os

import pytest


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Ogni test di questa cartella è marcato ``integration``."""
    for item in items:
        if "tests/integration/" in item.nodeid.replace("\\", "/"):
            item.add_marker(pytest.mark.integration)


@pytest.fixture
def postgres_url() -> str:
    """L'URL del PostgreSQL di prova; salta il test se non è configurato."""
    url = os.environ.get("REMIGE_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("imposta REMIGE_TEST_POSTGRES_URL per i test su un PostgreSQL vero")
    return url
