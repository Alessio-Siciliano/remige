"""Gli orari dei test: un server in Italia, su ogni macchina (anche la CI, che è in UTC)."""

from __future__ import annotations

import time
from collections.abc import Iterator

import pytest


@pytest.fixture(autouse=True)
def server_a_roma(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """``TZ`` è la variabile del sistema con il fuso del processo: qui Europe/Rome."""
    monkeypatch.setenv("TZ", "Europe/Rome")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()
