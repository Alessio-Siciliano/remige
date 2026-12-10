"""Utility condivise dai test: una finta risorsa con id univoco e flag di stato."""

from __future__ import annotations

import itertools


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
