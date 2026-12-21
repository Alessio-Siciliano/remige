"""Trace id and span id: they tie together the log lines of the same piece of work.

Every **unit of work** runs inside :func:`traced`: a web request (``RemigeMiddleware``),
an attempt of a job, a scheduled task, a ``remige`` command. All the lines written
inside it carry the same ``trace_id`` and the same ``span_id``; in the JSON log they are two
fields of the line.

- ``trace_id`` (32 hex characters) is **the whole story**: a job queued during a
  request carries the request's trace id with it, and keeps it on every attempt.
- ``span_id`` (16 characters) is **one piece** of the story: the request has its own, and
  so does each attempt of the job.

The format is W3C Trace Context (https://www.w3.org/TR/trace-context/), the OpenTelemetry
standard: a request that arrives with a ``traceparent`` header (from a load balancer, an
API gateway, another service) continues that story.
"""

from __future__ import annotations

import json
import re
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True)
class Trace:
    """The piece of work in progress: the story (``trace_id``) and the piece (``span_id``)."""

    trace_id: str
    span_id: str


_current: ContextVar[Trace | None] = ContextVar("remige_trace", default=None)

#: ``version-traceid-spanid-flags``, e.g. ``00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01``.
_TRACEPARENT = re.compile(r"([0-9a-f]{2})-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})(-.*)?")
_TRACE_ID = re.compile(r"[0-9a-f]{32}")


def current() -> Trace | None:
    """The trace of the unit of work in progress, or ``None`` outside a unit of work."""
    return _current.get()


def current_trace_id() -> str | None:
    """The ``trace_id`` of the request, job, task or command in progress.

    The same as in the JSON log lines: shown to the user (e.g. on an error page,
    "error code: 4bf92f35..."), it takes you straight to the lines of that story. ``None``
    outside a unit of work (a script, startup).
    """
    trace = _current.get()
    return trace.trace_id if trace else None


@contextmanager
def traced(trace_id: str | None = None) -> Iterator[Trace]:
    """A new piece of work, for the duration of the ``with`` block.

    With ``trace_id`` it continues that story (a job, a request with ``traceparent``);
    without it, a new one starts. The ``span_id`` is always new.
    """
    trace = Trace(trace_id or _random_id(16), _random_id(8))
    token = _current.set(trace)
    try:
        yield trace
    finally:
        _current.reset(token)


def from_traceparent(header: str | None) -> str | None:
    """The trace id of a valid ``traceparent`` header; ``None`` if it is missing or invalid.

    A bad header is not an error: the request starts a new story, as the
    standard requires.
    """
    found = _TRACEPARENT.fullmatch(header.strip()) if header else None
    if found is None:
        return None
    version, trace_id, span_id, _flags, rest = found.groups()
    if version == "ff" or (version == "00" and rest) or not trace_id.strip("0") or not span_id.strip("0"):
        return None
    return trace_id


def from_payload(payload: str) -> str | None:
    """The trace id saved in a job's payload (see ``Queue.push``); ``None`` if there is none."""
    try:
        data = json.loads(payload)
    except (ValueError, RecursionError):  # not JSON, or nested too deep: the job fails later
        return None
    trace_id = data.get("trace_id") if isinstance(data, dict) else None
    return trace_id if isinstance(trace_id, str) and _TRACE_ID.fullmatch(trace_id) else None


def _random_id(size: int) -> str:
    """``size`` random bytes in hex; never all zeros, which the standard forbids."""
    while True:
        value = secrets.token_hex(size)
        if value.strip("0"):
            return value
