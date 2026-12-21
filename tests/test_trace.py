"""Trace id and span id: the lines of the same piece of work, tied together in the log (W3C Trace Context)."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from remige import Application, Config, DatabaseProvider, QueueProvider, _trace, current_trace_id
from remige.asgi import RemigeMiddleware, _ASGIScope, _Message, _Receive, _Send
from remige.console import main
from remige.modules.log import _configure_logging
from remige.modules.queue import Job, Queue
from remige.modules.queue.queues import DatabaseQueue
from remige.modules.queue.worker import Worker, WorkerOptions
from remige.modules.schedule import Schedule
from remige.modules.schedule.runner import Scheduler

from .helpers import TEST_APP_KEY, unconfigured_logging
from .modules.queue.sample import Fails, Greet

TRACEPARENT = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"


@pytest.fixture(autouse=True)
def restore_logging() -> Iterator[None]:
    yield
    _configure_logging(Config({}))


class Traces(list[tuple[str, str, str]]):
    """The log lines with their trace: ``(message, trace_id, span_id)``."""


@pytest.fixture
def traces() -> Iterator[Traces]:
    """The lines of ``remige`` and of the application, with the trace their writer had."""
    import logging

    lines = Traces()

    class Collect(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            trace = _trace.current()
            lines.append(
                (record.getMessage(), trace.trace_id if trace else "", trace.span_id if trace else "")
            )

    handler = Collect()
    loggers = [logging.getLogger("remige"), logging.getLogger("app")]
    levels = [logger.level for logger in loggers]
    for logger in loggers:
        logger.addHandler(handler)
        logger.setLevel(logging.DEBUG)
    yield lines
    for logger, level in zip(loggers, levels, strict=True):
        logger.removeHandler(handler)
        logger.setLevel(level)


# -- the ids -----------------------------------------------------------------------------------


def test_no_trace_outside_a_unit_of_work() -> None:
    assert _trace.current() is None


def test_traced_creates_the_ids_and_removes_them_at_the_end() -> None:
    with _trace.traced() as outer:
        assert re.fullmatch(r"[0-9a-f]{32}", outer.trace_id)
        assert re.fullmatch(r"[0-9a-f]{16}", outer.span_id)
        with _trace.traced(outer.trace_id) as inner:  # a new piece of the same story
            assert _trace.current() == inner
            assert inner.trace_id == outer.trace_id and inner.span_id != outer.span_id
        assert _trace.current() == outer
    assert _trace.current() is None


def test_current_trace_id() -> None:
    assert current_trace_id() is None
    with _trace.traced() as trace:
        assert current_trace_id() == trace.trace_id
    assert current_trace_id() is None


def test_ids_are_never_all_zeros(monkeypatch: pytest.MonkeyPatch) -> None:
    outputs = iter(["00000000", "0000000a"])
    monkeypatch.setattr("remige._trace.secrets.token_hex", lambda size: next(outputs))
    assert _trace._random_id(4) == "0000000a"


@pytest.mark.parametrize(
    ("header", "trace_id"),
    [
        (TRACEPARENT, "4bf92f3577b34da6a3ce929d0e0e4736"),
        (f" {TRACEPARENT} ", "4bf92f3577b34da6a3ce929d0e0e4736"),
        ("01-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01-extra", "4bf92f3577b34da6a3ce929d0e0e4736"),
        (None, None),
        ("", None),
        ("not a traceparent", None),
        ("00-4BF92F3577B34DA6A3CE929D0E0E4736-00f067aa0ba902b7-01", None),  # uppercase: invalid
        ("ff-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01", None),  # forbidden version
        (f"{TRACEPARENT}-extra", None),  # version 00 has four parts
        ("00-00000000000000000000000000000000-00f067aa0ba902b7-01", None),
        ("00-4bf92f3577b34da6a3ce929d0e0e4736-0000000000000000-01", None),
    ],
)
def test_traceparent(header: str | None, trace_id: str | None) -> None:
    assert _trace.from_traceparent(header) == trace_id


@pytest.mark.parametrize(
    ("payload", "trace_id"),
    [
        (
            '{"class": "x", "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736"}',
            "4bf92f3577b34da6a3ce929d0e0e4736",
        ),
        ('{"class": "x"}', None),  # a job queued before this version
        ('{"trace_id": "short"}', None),
        ('{"trace_id": 42}', None),
        ("[1, 2]", None),
        ('{"broken"', None),
    ],
)
def test_the_trace_in_a_job_payload(payload: str, trace_id: str | None) -> None:
    assert _trace.from_payload(payload) == trace_id


# -- in the log --------------------------------------------------------------------------------


def test_in_json_the_line_has_trace_id_and_span_id(capsys: pytest.CaptureFixture[str]) -> None:
    with unconfigured_logging():
        app = Application(config=Config({"LOG_FORMAT": "json"}))
        app.resolve(__import__("logging").Logger).info("outside")
        with _trace.traced() as trace:
            app.resolve(__import__("logging").Logger).info("inside", extra={"order": 1})

    outside, inside = (json.loads(line) for line in capsys.readouterr().out.splitlines())
    assert "trace_id" not in outside and "span_id" not in outside  # a script, startup: no trace
    assert (inside["trace_id"], inside["span_id"]) == (trace.trace_id, trace.span_id)
    assert "trace_id" not in inside["attributes"]  # at the top of the line, not in the attributes
    assert inside["attributes"]["order"] == 1


def test_your_own_format_can_show_the_trace(capsys: pytest.CaptureFixture[str]) -> None:
    with unconfigured_logging():
        app = Application(config=Config({"LOG_FORMAT": "[%(trace_id)s] %(message)s"}))
        app.resolve(__import__("logging").Logger).info("outside")
        with _trace.traced() as trace:
            app.resolve(__import__("logging").Logger).info("inside")
    assert capsys.readouterr().out == f"[] outside\n[{trace.trace_id}] inside\n"


# -- the units of work ------------------------------------------------------------------------


def app_with_queue(tmp_path: Path) -> Application:
    config = {
        "DATABASE_URL": f"sqlite:///{tmp_path / 'db.sqlite3'}",
        "APP_KEY": TEST_APP_KEY,
        "QUEUE_DRIVER": "database",
        "MIGRATIONS_PATH": str(tmp_path / "migrations"),
    }
    app = Application(providers=[DatabaseProvider, QueueProvider], config=Config(config))
    assert app.console.run(["queue:table"]) == 0
    assert app.console.run(["migrate"]) == 0
    return app


NOW = [10**10]  # the worker's clock: far in the future, so every job is ready


def work(app: Application) -> None:
    """One round of the worker; then the clock moves on by a minute, and a job to retry is ready."""
    queue = app.resolve(Queue)
    assert isinstance(queue, DatabaseQueue)
    Worker(app, queue, clock=lambda: NOW[0], sleeper=lambda seconds: None).run(
        WorkerOptions(stop_when_empty=True)
    )
    NOW[0] += 60


def test_a_job_continues_the_story_of_whoever_queued_it(tmp_path: Path, traces: Traces) -> None:
    app = app_with_queue(tmp_path)
    with _trace.traced() as request:
        app.resolve(Queue).push(Greet("Ada"))
    app.resolve(Queue).push(Greet("Bob"))  # outside a unit of work
    work(app)

    ada = [t for m, *t in traces if m.startswith("Job Greet")][:2]
    bob = [t for m, *t in traces if m.startswith("Job Greet")][2:]
    assert {trace_id for trace_id, _ in ada} == {request.trace_id}  # the request's story
    assert {span_id for _, span_id in ada} - {request.span_id} == {ada[0][1]}  # a piece of its own
    assert bob[0][0] not in ("", request.trace_id)  # a new story


def test_every_attempt_is_a_new_piece_of_the_same_story(tmp_path: Path, traces: Traces) -> None:
    app = app_with_queue(tmp_path)
    with _trace.traced() as request:
        app.resolve(Queue).push(Fails("broken"))
    work(app)
    work(app)
    work(app)

    attempts = [t for m, *t in traces if m.startswith("Job Fails: running")]
    assert len(attempts) == 3
    assert {trace_id for trace_id, _ in attempts} == {request.trace_id}
    assert len({span_id for _, span_id in attempts}) == 3


SEEN: list[_trace.Trace | None] = []


@dataclass
class WatchTrace(Job):
    def handle(self) -> None:
        SEEN.append(_trace.current())


@dataclass
class WatchTraceAsync(Job):
    async def handle(self) -> None:
        SEEN.append(_trace.current())


@pytest.mark.parametrize("is_async", [False, True])
async def test_with_the_sync_queue_the_job_has_its_own_piece(is_async: bool) -> None:
    SEEN.clear()
    app = Application(providers=[QueueProvider], config=Config({"QUEUE_DRIVER": "sync"}))
    with _trace.traced() as request:
        if is_async:
            await app.resolve(Queue).push_async(WatchTraceAsync())
        else:
            app.resolve(Queue).push(WatchTrace())
        assert _trace.current() == request  # once the job is done, the caller has its own trace
    [in_job] = SEEN
    assert in_job is not None
    assert in_job.trace_id == request.trace_id and in_job.span_id != request.span_id


def test_every_task_is_a_new_story(traces: Traces) -> None:
    from datetime import datetime

    schedule = Schedule()
    schedule.call(lambda: None).every_minute().name("first")
    schedule.call(lambda: None).every_minute().name("second")
    Scheduler(Application(), schedule, None, clock=lambda: datetime(2026, 12, 14, 8, 0)).run()

    first = {tuple(t) for m, *t in traces if m.startswith("Task first")}
    second = {tuple(t) for m, *t in traces if m.startswith("Task second")}
    assert len(first) == 1 and len(second) == 1  # running and done: same piece
    assert first != second and "" not in next(iter(first))


FAILING_APP = """
from remige import Application, Command, Config


class Break(Command):
    name = "break"

    def handle(self, args):
        raise RuntimeError("broken")


app = Application(config=Config({}))
app.console.add(Break)
"""


def test_a_remige_command_is_a_story(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, traces: Traces) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(tmp_path))
    (tmp_path / "app.py").write_text(FAILING_APP)
    assert main(["break"]) == 1
    [(_, trace_id, span_id)] = [line for line in traces if line[0].startswith("Command break failed")]
    assert trace_id and span_id


# -- web requests -----------------------------------------------------------------------------


async def _receive() -> _Message:
    return {"type": "http.request", "body": b"", "more_body": False}


async def _send(message: _Message) -> None:
    pass


def _request(**headers: str) -> _ASGIScope:
    encoded = [(name.encode(), value.encode("latin-1")) for name, value in headers.items()]
    return {"type": "http", "method": "GET", "path": "/", "headers": [(b"accept", b"*/*"), *encoded]}


async def _send_request(app: Application, asgi_scope: _ASGIScope) -> _trace.Trace | None:
    seen: list[_trace.Trace | None] = []

    async def endpoint(asgi_scope: _ASGIScope, receive: _Receive, send: _Send) -> None:
        seen.append(_trace.current())

    await RemigeMiddleware(endpoint, application=app)(asgi_scope, _receive, _send)
    return seen[0]


async def test_a_request_continues_the_traceparent_story() -> None:
    trace = await _send_request(Application(), _request(traceparent=TRACEPARENT))
    assert trace is not None
    assert trace.trace_id == "4bf92f3577b34da6a3ce929d0e0e4736"
    assert trace.span_id != "00f067aa0ba902b7"  # the request is a piece of its own
    assert _trace.current() is None  # once the request is over, no trace


@pytest.mark.parametrize("asgi_scope", [_request(), _request(traceparent="broken"), {"type": "http"}])
async def test_without_a_valid_traceparent_a_new_story(asgi_scope: dict[str, Any]) -> None:
    trace = await _send_request(Application(), asgi_scope)
    assert trace is not None and trace.trace_id != "4bf92f3577b34da6a3ce929d0e0e4736"
