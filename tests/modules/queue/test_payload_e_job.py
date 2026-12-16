"""I job in coda come JSON (e ritorno) e la classe Job: tentativi, attese, dipendenze."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest

from remige import Application, Config, DatabaseProvider
from remige.modules._classpath import class_path, load_class
from remige.modules.queue import Job, PayloadError
from remige.modules.queue.job import backoff_delay
from remige.modules.queue.payload import TAG, decode, dumps, encode, loads

from .sample import ConDefault, ContaUtenti, Fallisce, Indirizzo, Livello, Saluta, SenzaTipo, TuttiITipi


def test_andata_e_ritorno_di_tutti_i_tipi() -> None:
    job = TuttiITipi(date(2026, 12, 11), Livello.ALTO, Indirizzo("Roma", "00100"), ["a", "b"])
    assert loads(dumps(job)) == job
    valori = [
        None,
        True,
        3,
        2.5,
        "testo",
        [1, [2]],
        (1, "due"),
        {"chiave": {"annidata": [1]}},
        datetime(2026, 12, 11, 9, 30),
        date(2026, 12, 11),
        time(9, 30),
        timedelta(minutes=5),
        Decimal("12.50"),
        UUID("12345678-1234-5678-1234-567812345678"),
        b"\x00\x01",
    ]
    for valore in valori:
        assert decode(json.loads(json.dumps(encode(valore, "x")))) == valore


def test_il_json_e_leggibile() -> None:
    data = json.loads(dumps(Saluta("Ada")))
    assert data == {TAG: "dataclass", "class": "tests.modules.queue.sample:Saluta", "fields": {"nome": "Ada"}}


def test_valori_che_non_vanno_in_coda() -> None:
    with pytest.raises(PayloadError, match=r"job\.nome: un valore di tipo object"):
        dumps(Saluta(object()))  # type: ignore[arg-type]
    with pytest.raises(PayloadError, match="chiavi"):
        encode({1: "uno"}, "job")
    with pytest.raises(PayloadError, match="chiavi"):
        encode({TAG: "x"}, "job")

    @dataclass
    class Locale:
        x: int

    with pytest.raises(PayloadError, match="inside a function"):
        encode(Locale(1), "job")


def test_testi_non_validi() -> None:
    with pytest.raises(PayloadError, match="JSON valido"):
        loads("{rotto")
    with pytest.raises(PayloadError, match="sconosciuto"):
        loads(json.dumps({TAG: "marziano"}))
    with pytest.raises(PayloadError, match="doesn't exist in the module"):
        loads(json.dumps({TAG: "dataclass", "class": "tests.modules.queue.sample:Sparita", "fields": {}}))
    with pytest.raises(PayloadError, match="non è una dataclass"):
        loads(json.dumps({TAG: "dataclass", "class": "tests.modules.queue.sample:Livello", "fields": {}}))
    with pytest.raises(PayloadError, match="non è un Enum"):
        loads(json.dumps({TAG: "enum", "class": "tests.modules.queue.sample:Saluta", "value": 1}))


def test_percorsi_delle_classi() -> None:
    assert class_path(Saluta) == "tests.modules.queue.sample:Saluta"
    assert load_class("tests.modules.queue.sample:Saluta") is Saluta
    assert load_class("tests.modules.queue.sample:Livello.ALTO".replace(".ALTO", "")) is Livello
    with pytest.raises(ImportError, match="is not a class path"):
        load_class("senza_due_punti")
    with pytest.raises(ImportError, match="is not a class"):
        load_class("tests.modules.queue.sample:LOG")
    with pytest.raises(ModuleNotFoundError):
        load_class("modulo.che.non.esiste:Classe")

    principale = type("Principale", (), {"__module__": "__main__"})
    with pytest.raises(TypeError, match="__main__"):
        class_path(principale)


def test_tentativi_e_attese() -> None:
    assert Saluta("x").max_tries() == 1
    assert Fallisce("x").max_tries() == 3
    assert [Fallisce("x").retry_delay(n) for n in (1, 2, 3)] == [5, 30, 30]
    assert Saluta("x").retry_delay(1) == 0
    assert backoff_delay(-5, 1) == 0
    assert backoff_delay([], 1) == 0
    assert backoff_delay([10], 0) == 10
    assert ContaUtenti("x").queue_name() == "report"
    assert Saluta("x").queue_name() is None
    assert Saluta("x").description() == "Saluta"
    assert Saluta("x").failed(RuntimeError()) is None


def test_le_dipendenze_di_handle(tmp_path: object) -> None:
    app = Application(providers=[DatabaseProvider], config=Config({"DATABASE_URL": "sqlite:///:memory:"}))
    with app.scope() as scope:
        ConDefault().call(scope)
        with pytest.raises(TypeError, match="non ha un tipo"):
            SenzaTipo().call(scope)

    class SenzaHandle(Job):
        pass

    with pytest.raises(TypeError, match="metodo handle"):
        SenzaHandle().handler()


def test_parametri_variabili_e_senza_tipo_con_default() -> None:
    from .sample import LOG, ParametriVari

    app = Application()
    with app.scope() as scope:
        ParametriVari().call(scope)
    assert LOG[-1] == "vari 4"
    LOG.clear()


def test_classi_dello_script_avviato_solo_nello_stesso_processo() -> None:
    principale: Any = dataclass(
        type("Principale", (), {"__module__": "__main__", "__annotations__": {"x": int}})
    )
    with pytest.raises(PayloadError, match="__main__"):
        dumps(principale(1))
    assert json.loads(dumps(principale(1), same_process=True))["class"] == "__main__:Principale"
