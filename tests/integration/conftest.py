"""Integration tests: against a real PostgreSQL and a real SMTP server, not fakes.

They don't run with ``pytest``: ask for them with ``pytest -m integration tests/integration``.
PostgreSQL needs the ``remige[postgres]`` extra and a server in ``REMIGE_TEST_POSTGRES_URL``::

    docker run -d --name remige-pg -e POSTGRES_PASSWORD=remige -p 55432:5432 postgres:17
    REMIGE_TEST_POSTGRES_URL=postgresql://postgres:remige@localhost:55432/postgres \
        pytest -m integration tests/integration

For mail, Mailpit: how to start it is in ``test_smtp_mailpit.py``. A test without its
server is skipped.

They check what unit tests can't: that the SQL and the drivers really work on PostgreSQL,
and that a real SMTP server accepts and reads the emails. In CI they run in a separate job,
with the PostgreSQL and Mailpit containers.
"""

from __future__ import annotations

import os

import pytest


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Every test in this folder is marked ``integration``."""
    for item in items:
        if "tests/integration/" in item.nodeid.replace("\\", "/"):
            item.add_marker(pytest.mark.integration)


@pytest.fixture
def postgres_url() -> str:
    """The URL of the test PostgreSQL; skips the test if it isn't set."""
    url = os.environ.get("REMIGE_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("set REMIGE_TEST_POSTGRES_URL for the tests on a real PostgreSQL")
    return url
