"""Fixture dei test della mail: il server SMTP finto."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from .smtp_server import FakeSmtpServer


@pytest.fixture
def smtp_server() -> Iterator[FakeSmtpServer]:
    server = FakeSmtpServer().start()
    yield server
    server.stop()
