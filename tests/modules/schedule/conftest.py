"""The test times: a server in Italy, on every machine (CI too, which is in UTC)."""

from __future__ import annotations

import time
from collections.abc import Iterator

import pytest


@pytest.fixture(autouse=True)
def server_in_rome(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """``TZ`` is the system variable with the time zone of the process: here Europe/Rome."""
    monkeypatch.setenv("TZ", "Europe/Rome")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()
