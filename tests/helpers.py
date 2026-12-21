"""Helpers shared by the tests: fake resources with a unique id, state flags and unusual closes."""

from __future__ import annotations

import itertools
import logging
from collections.abc import Iterator
from contextlib import contextmanager


class FakeResource:
    """A fake resource with an increasing id, to track when it is created and closed."""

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


class NoClose:
    """A service without ``close()``: the scope must just ignore it."""


class OnlyAclose:
    """A service with only ``aclose()``: a sync scope can't close it."""

    def __init__(self) -> None:
        self.closed = False

    async def aclose(self) -> None:
        self.closed = True


class BrokenClose:
    """A service whose ``close()`` fails: the scope must log it and go on."""

    def close(self) -> None:
        raise RuntimeError("close failed")


@contextmanager
def log_lines(name: str) -> Iterator[list[str]]:
    """The lines written to the logger ``name`` during the block, as ``"LEVEL message"``.

    ``DEBUG`` lines too, whatever the configured level.
    """
    lines: list[str] = []

    class Collect(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            lines.append(f"{record.levelname} {record.getMessage()}")

    logger = logging.getLogger(name)
    handler, level = Collect(), logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    try:
        yield lines
    finally:
        logger.removeHandler(handler)
        logger.setLevel(level)


@contextmanager
def log_fields(name: str) -> Iterator[list[dict[str, object]]]:
    """Remige's fields of the lines written to ``name`` during the block: ``event.name`` and
    ``remige.*``, the ones that end up in ``attributes`` in JSON. ``DEBUG`` lines too."""
    fields: list[dict[str, object]] = []

    class Collect(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            fields.append(
                {k: v for k, v in record.__dict__.items() if k == "event.name" or k.startswith("remige.")}
            )

    logger = logging.getLogger(name)
    handler, level = Collect(), logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    try:
        yield fields
    finally:
        logger.removeHandler(handler)
        logger.setLevel(level)


@contextmanager
def unconfigured_logging() -> Iterator[None]:
    """Python's logging as in a new project or under uvicorn: nobody has configured the root
    logger. Pytest instead configures it at the start of every test, to capture the lines: that's
    why this is a ``with`` in the test, not a fixture."""
    root = logging.getLogger()
    handlers, root.handlers = root.handlers, []
    try:
        yield
    finally:
        root.handlers = handlers


#: the APP_KEY of the tests: the database queue and cache sign what they save with it.
TEST_APP_KEY = "test-key-test-key-test-key-test-key-1234"
