"""The queued jobs as JSON text, and back: :func:`dumps` and :func:`loads`.

What is saved is the job's **data** (the fields of the dataclass), not the Python object: no
``pickle``, which would run arbitrary code if someone wrote into the queue table.

Types allowed in the fields: ``None``, ``bool``, ``int``, ``float``, ``str``, lists, tuples,
dicts with string keys, ``datetime``, ``date``, ``time``, ``timedelta``, ``Decimal``,
``UUID``, ``bytes``, ``Enum`` members and other dataclasses with fields of these types. Not a
connection, a service or an open file: the job gets the ``id``, and the rest is asked for in
``handle()``.
"""

from __future__ import annotations

import base64
import dataclasses
import json
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from enum import Enum
from typing import Any
from uuid import UUID

from .._classpath import class_path, load_class

#: the key that marks a value with a type JSON doesn't have.
TAG = "__remige__"


class PayloadError(TypeError):
    """A value that can't be put on the queue, or a text that isn't a valid job."""


class UnsupportedValue(PayloadError):
    """A value of a type that can't be written as text (a connection, a client...)."""

    def __init__(self, message: str, where: str, kind: str) -> None:
        super().__init__(message)
        #: where the value is, e.g. ``job.customer``.
        self.where = where
        #: the name of its type.
        self.kind = kind


def dumps(value: Any, same_process: bool = False, trace_id: str | None = None) -> str:
    """The value as JSON text. Raises :class:`PayloadError` for a type that isn't allowed.

    ``same_process``: the text will be read by the same process (see :func:`class_path`).
    ``trace_id``: the story the job belongs to, saved next to its fields: the worker
    continues it (see ``remige._trace``). :func:`loads` ignores it.
    """
    encoded = encode(value, "job", same_process)
    if trace_id and isinstance(encoded, dict):
        encoded["trace_id"] = trace_id
    return json.dumps(encoded, ensure_ascii=False, separators=(",", ":"))


def loads(text: str, base: type[Any] | None = None) -> Any:
    """The value saved with :func:`dumps`.

    ``base``: the class the value must be (``Job``), checked **before** building it.
    """
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise PayloadError(f"The queued job isn't valid JSON: {exc}.") from None
    if base is not None:
        kind = data.get(TAG) if isinstance(data, dict) else None
        try:
            cls = load_class(str(data.get("class"))) if kind == "dataclass" else None
        except ImportError as exc:
            raise PayloadError(str(exc)) from exc
        if cls is None or not issubclass(cls, base):
            raise PayloadError(f"the queued text isn't a {base.__name__}.")
    return decode(data)


def encode(value: Any, where: str, same_process: bool = False) -> Any:
    """The value in a form JSON can write; ``where`` says where it is, for the errors."""
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, Enum):
        return {
            TAG: "enum",
            "class": _path(type(value), where, same_process),
            "value": encode(value.value, where, same_process),
        }
    if isinstance(value, datetime):
        return {TAG: "datetime", "value": value.isoformat()}
    if isinstance(value, date):
        return {TAG: "date", "value": value.isoformat()}
    if isinstance(value, time):
        return {TAG: "time", "value": value.isoformat()}
    if isinstance(value, timedelta):
        return {TAG: "timedelta", "value": value.total_seconds()}
    if isinstance(value, Decimal):
        return {TAG: "decimal", "value": str(value)}
    if isinstance(value, UUID):
        return {TAG: "uuid", "value": str(value)}
    if isinstance(value, bytes):
        return {TAG: "bytes", "value": base64.b64encode(value).decode("ascii")}
    if isinstance(value, list):
        return [encode(item, f"{where}[{index}]", same_process) for index, item in enumerate(value)]
    if isinstance(value, tuple):
        return {
            TAG: "tuple",
            "items": [encode(item, f"{where}[{i}]", same_process) for i, item in enumerate(value)],
        }
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str) or key == TAG:
                raise PayloadError(f"{where}: dict keys must be strings, not {key!r}.")
            out[key] = encode(item, f"{where}[{key!r}]", same_process)
        return out
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        fields = {
            field.name: encode(getattr(value, field.name), f"{where}.{field.name}", same_process)
            for field in dataclasses.fields(value)
            if field.init
        }
        return {TAG: "dataclass", "class": _path(type(value), where, same_process), "fields": fields}
    raise UnsupportedValue(
        f"{where}: a value of type {type(value).__qualname__} can't be put on the queue. "
        "Use simple types (ids, strings, numbers, dates): ask for the services in handle().",
        where,
        type(value).__qualname__,
    )


def decode(value: Any) -> Any:
    """The opposite of :func:`encode`."""
    if isinstance(value, list):
        return [decode(item) for item in value]
    if not isinstance(value, dict):
        return value
    kind = value.get(TAG)
    if kind is None:
        return {key: decode(item) for key, item in value.items()}
    try:
        return _DECODERS[kind](value)
    except KeyError:
        raise PayloadError(f"Unknown type '{kind}' in the queued job.") from None
    except ImportError as exc:
        raise PayloadError(str(exc)) from exc


def _dataclass(value: dict[str, Any]) -> Any:
    cls = load_class(value["class"])
    if not dataclasses.is_dataclass(cls):
        raise PayloadError(f"'{value['class']}' isn't a dataclass.")
    return cls(**{key: decode(item) for key, item in value["fields"].items()})


def _enum(value: dict[str, Any]) -> Any:
    cls = load_class(value["class"])
    if not issubclass(cls, Enum):
        raise PayloadError(f"'{value['class']}' isn't an Enum.")
    return cls(decode(value["value"]))


_DECODERS: dict[str, Any] = {
    "datetime": lambda v: datetime.fromisoformat(v["value"]),
    "date": lambda v: date.fromisoformat(v["value"]),
    "time": lambda v: time.fromisoformat(v["value"]),
    "timedelta": lambda v: timedelta(seconds=v["value"]),
    "decimal": lambda v: Decimal(v["value"]),
    "uuid": lambda v: UUID(v["value"]),
    "bytes": lambda v: base64.b64decode(v["value"]),
    "tuple": lambda v: tuple(decode(item) for item in v["items"]),
    "dataclass": _dataclass,
    "enum": _enum,
}


def _path(cls: type[Any], where: str, same_process: bool) -> str:
    try:
        return class_path(cls, same_process)
    except TypeError as exc:
        raise PayloadError(f"{where}: {exc}") from None
