"""I job in coda come testo JSON, e ritorno: :func:`dumps` e :func:`loads`.

Si salvano i **dati** del job (i campi della dataclass), non l'oggetto Python: niente
``pickle``, che eseguirebbe codice arbitrario se qualcuno scrivesse nella tabella della coda.

Tipi ammessi nei campi: ``None``, ``bool``, ``int``, ``float``, ``str``, liste, tuple,
dizionari con chiavi di testo, ``datetime``, ``date``, ``time``, ``timedelta``, ``Decimal``,
``UUID``, ``bytes``, gli ``Enum`` e altre dataclass con campi di questi tipi. Una connessione,
un servizio o un file aperto no: nel job va l'``id``, e il resto si chiede in ``handle()``.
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

#: la chiave che segna un valore con un tipo che JSON non ha.
TAG = "__remige__"


class PayloadError(TypeError):
    """Un valore che non si può mettere in coda, o un testo che non è un job valido."""


class UnsupportedValue(PayloadError):
    """Un valore di un tipo che non si può scrivere come testo (una connessione, un client...)."""

    def __init__(self, message: str, where: str, kind: str) -> None:
        super().__init__(message)
        #: dove si trova il valore, es. ``job.cliente``.
        self.where = where
        #: il nome del suo tipo.
        self.kind = kind


def dumps(value: Any, same_process: bool = False, trace_id: str | None = None) -> str:
    """Il valore come testo JSON. Solleva :class:`PayloadError` per un tipo non ammesso.

    ``same_process``: il testo sarà letto dallo stesso processo (vedi :func:`class_path`).
    ``trace_id``: la storia a cui appartiene il job, salvata accanto ai suoi campi: il worker
    la continua (vedi ``remige._trace``). :func:`loads` la ignora.
    """
    encoded = encode(value, "job", same_process)
    if trace_id and isinstance(encoded, dict):
        encoded["trace_id"] = trace_id
    return json.dumps(encoded, ensure_ascii=False, separators=(",", ":"))


def loads(text: str) -> Any:
    """Il valore salvato con :func:`dumps`."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise PayloadError(f"Il job in coda non è JSON valido: {exc}.") from None
    return decode(data)


def encode(value: Any, where: str, same_process: bool = False) -> Any:
    """Il valore in una forma che JSON sa scrivere; ``where`` dice dov'è, per gli errori."""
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
                raise PayloadError(f"{where}: le chiavi dei dizionari devono essere testi, non {key!r}.")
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
        f"{where}: un valore di tipo {type(value).__qualname__} non si può mettere in coda. "
        "Usa tipi semplici (id, testi, numeri, date): i servizi si chiedono in handle().",
        where,
        type(value).__qualname__,
    )


def decode(value: Any) -> Any:
    """Il contrario di :func:`encode`."""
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
        raise PayloadError(f"Tipo '{kind}' sconosciuto nel job in coda.") from None
    except ImportError as exc:
        raise PayloadError(str(exc)) from exc


def _dataclass(value: dict[str, Any]) -> Any:
    cls = load_class(value["class"])
    if not dataclasses.is_dataclass(cls):
        raise PayloadError(f"'{value['class']}' non è una dataclass.")
    return cls(**{key: decode(item) for key, item in value["fields"].items()})


def _enum(value: dict[str, Any]) -> Any:
    cls = load_class(value["class"])
    if not issubclass(cls, Enum):
        raise PayloadError(f"'{value['class']}' non è un Enum.")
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
