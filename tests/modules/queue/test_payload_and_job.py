"""The queued jobs as JSON (and back) and the Job class: attempts, delays, dependencies."""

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

from .sample import Address, AllTypes, CountUsers, Fails, Greet, Level, Untyped, WithDefault


def test_round_trip_of_all_the_types() -> None:
    job = AllTypes(date(2026, 12, 11), Level.HIGH, Address("Rome", "00100"), ["a", "b"])
    assert loads(dumps(job)) == job
    values = [
        None,
        True,
        3,
        2.5,
        "text",
        [1, [2]],
        (1, "two"),
        {"key": {"nested": [1]}},
        datetime(2026, 12, 11, 9, 30),
        date(2026, 12, 11),
        time(9, 30),
        timedelta(minutes=5),
        Decimal("12.50"),
        UUID("12345678-1234-5678-1234-567812345678"),
        b"\x00\x01",
    ]
    for value in values:
        assert decode(json.loads(json.dumps(encode(value, "x")))) == value


def test_the_json_is_readable() -> None:
    data = json.loads(dumps(Greet("Ada")))
    assert data == {TAG: "dataclass", "class": "tests.modules.queue.sample:Greet", "fields": {"name": "Ada"}}


def test_values_that_cannot_be_queued() -> None:
    with pytest.raises(PayloadError, match=r"job\.name: a value of type object"):
        dumps(Greet(object()))  # type: ignore[arg-type]
    with pytest.raises(PayloadError, match="keys"):
        encode({1: "one"}, "job")
    with pytest.raises(PayloadError, match="keys"):
        encode({TAG: "x"}, "job")

    @dataclass
    class Local:
        x: int

    with pytest.raises(PayloadError, match="inside a function"):
        encode(Local(1), "job")


def test_invalid_texts() -> None:
    with pytest.raises(PayloadError, match="valid JSON"):
        loads("{broken")
    with pytest.raises(PayloadError, match="Unknown type"):
        loads(json.dumps({TAG: "martian"}))
    with pytest.raises(PayloadError, match="doesn't exist in the module"):
        loads(json.dumps({TAG: "dataclass", "class": "tests.modules.queue.sample:Gone", "fields": {}}))
    with pytest.raises(PayloadError, match="isn't a dataclass"):
        loads(json.dumps({TAG: "dataclass", "class": "tests.modules.queue.sample:Level", "fields": {}}))
    with pytest.raises(PayloadError, match="isn't an Enum"):
        loads(json.dumps({TAG: "enum", "class": "tests.modules.queue.sample:Greet", "value": 1}))


def test_only_a_job_is_read_as_a_job() -> None:
    assert loads(dumps(Greet("Ada")), Job) == Greet("Ada")
    with pytest.raises(PayloadError, match="isn't a Job"):
        loads(json.dumps([1, 2]), Job)
    with pytest.raises(PayloadError, match="isn't a Job"):
        loads(
            json.dumps({TAG: "dataclass", "class": "tests.modules.queue.sample:Address", "fields": {}}), Job
        )
    with pytest.raises(PayloadError, match="Gone"):
        loads(json.dumps({TAG: "dataclass", "class": "tests.modules.queue.sample:Gone", "fields": {}}), Job)


def test_class_paths() -> None:
    assert class_path(Greet) == "tests.modules.queue.sample:Greet"
    assert load_class("tests.modules.queue.sample:Greet") is Greet
    assert load_class("tests.modules.queue.sample:Level") is Level
    with pytest.raises(ImportError, match="is not a class path"):
        load_class("no_colon")
    with pytest.raises(ImportError, match="is not a class"):
        load_class("tests.modules.queue.sample:LOG")
    with pytest.raises(ModuleNotFoundError):
        load_class("module.that.does.not.exist:Class")

    main = type("Main", (), {"__module__": "__main__"})
    with pytest.raises(TypeError, match="__main__"):
        class_path(main)


def test_attempts_and_delays() -> None:
    assert Greet("x")._max_tries() == 1
    assert Fails("x")._max_tries() == 3
    assert [Fails("x")._retry_delay(n) for n in (1, 2, 3)] == [5, 30, 30]
    assert Greet("x")._retry_delay(1) == 0
    assert backoff_delay(-5, 1) == 0
    assert backoff_delay([], 1) == 0
    assert backoff_delay([10], 0) == 10
    assert CountUsers("x")._queue_name() == "report"
    assert Greet("x")._queue_name() is None
    assert Greet("x")._description() == "Greet"
    assert Greet("x").failed(RuntimeError()) is None


def test_the_dependencies_of_handle(tmp_path: object) -> None:
    app = Application(providers=[DatabaseProvider], config=Config({"DATABASE_URL": "sqlite:///:memory:"}))
    with app.scope() as scope:
        WithDefault()._call(scope)
        with pytest.raises(TypeError, match="has no type"):
            Untyped()._call(scope)

    class NoHandle(Job):
        pass

    with pytest.raises(TypeError, match="handle\\(\\) method"):
        NoHandle()._handler()


def test_variable_parameters_and_untyped_with_default() -> None:
    from .sample import LOG, VariousParameters

    app = Application()
    with app.scope() as scope:
        VariousParameters()._call(scope)
    assert LOG[-1] == "various 4"
    LOG.clear()


def test_classes_of_the_started_script_only_in_the_same_process() -> None:
    main: Any = dataclass(type("Main", (), {"__module__": "__main__", "__annotations__": {"x": int}}))
    with pytest.raises(PayloadError, match="__main__"):
        dumps(main(1))
    assert json.loads(dumps(main(1), same_process=True))["class"] == "__main__:Main"
