"""Trace id e span id: legano tra loro le righe del log dello stesso lavoro.

Ogni **unità di lavoro** gira dentro :func:`traced`: una richiesta web (``RemigeMiddleware``),
un tentativo di un job, un'attività pianificata, un comando ``remige``. Tutte le righe scritte
lì dentro portano lo stesso ``trace_id`` e lo stesso ``span_id``; nel log in JSON sono due
campi della riga.

- ``trace_id`` (32 caratteri esadecimali) è **tutta la storia**: un job messo in coda durante
  una richiesta si porta dietro il trace id della richiesta, e lo tiene a ogni tentativo.
- ``span_id`` (16 caratteri) è **il pezzo** della storia: la richiesta ha il suo, ogni
  tentativo del job il suo.

Il formato è quello di W3C Trace Context (https://www.w3.org/TR/trace-context/), lo standard di
OpenTelemetry: una richiesta che arriva con l'intestazione ``traceparent`` (da un load
balancer, un API gateway, un altro servizio) continua quella storia.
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
    """Il pezzo di lavoro in corso: la storia (``trace_id``) e il pezzo (``span_id``)."""

    trace_id: str
    span_id: str


_current: ContextVar[Trace | None] = ContextVar("remige_trace", default=None)

#: ``versione-traceid-spanid-flag``, es. ``00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01``.
_TRACEPARENT = re.compile(r"([0-9a-f]{2})-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})(-.*)?")
_TRACE_ID = re.compile(r"[0-9a-f]{32}")


def current() -> Trace | None:
    """Il trace dell'unità di lavoro in corso, o ``None`` fuori da un'unità di lavoro."""
    return _current.get()


def current_trace_id() -> str | None:
    """Il ``trace_id`` della richiesta, del job, dell'attività o del comando in corso.

    Lo stesso delle righe del log in JSON: mostrato all'utente (es. in una pagina d'errore,
    "codice dell'errore: 4bf92f35..."), ti porta dritto alle righe di quella storia. ``None``
    fuori da un'unità di lavoro (uno script, l'avvio).
    """
    trace = _current.get()
    return trace.trace_id if trace else None


@contextmanager
def traced(trace_id: str | None = None) -> Iterator[Trace]:
    """Un pezzo di lavoro nuovo, per la durata del blocco ``with``.

    Con ``trace_id`` continua quella storia (un job, una richiesta con ``traceparent``);
    senza, ne inizia una nuova. Lo ``span_id`` è sempre nuovo.
    """
    trace = Trace(trace_id or _random_id(16), _random_id(8))
    token = _current.set(trace)
    try:
        yield trace
    finally:
        _current.reset(token)


def from_traceparent(header: str | None) -> str | None:
    """Il trace id di un'intestazione ``traceparent`` valida; ``None`` se manca o non è valida.

    Un'intestazione sbagliata non è un errore: la richiesta inizia una storia nuova, come
    chiede lo standard.
    """
    found = _TRACEPARENT.fullmatch(header.strip()) if header else None
    if found is None:
        return None
    version, trace_id, span_id, _flags, rest = found.groups()
    if version == "ff" or (version == "00" and rest) or not trace_id.strip("0") or not span_id.strip("0"):
        return None
    return trace_id


def from_payload(payload: str) -> str | None:
    """Il trace id salvato nel payload di un job (vedi ``Queue.push``); ``None`` se non c'è."""
    try:
        data = json.loads(payload)
    except ValueError:
        return None
    trace_id = data.get("trace_id") if isinstance(data, dict) else None
    return trace_id if isinstance(trace_id, str) and _TRACE_ID.fullmatch(trace_id) else None


def _random_id(size: int) -> str:
    """``size`` byte casuali in esadecimale; mai tutti zero, che lo standard vieta."""
    while True:
        value = secrets.token_hex(size)
        if value.strip("0"):
            return value
