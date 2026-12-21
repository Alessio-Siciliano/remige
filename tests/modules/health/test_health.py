"""Health, Result and Report: registering the checks, running them together, time limits and errors."""

from __future__ import annotations

import threading
import time

import pytest

from remige import Application, Config, ConfigError, HealthProvider, ServiceProvider
from remige.modules.health import CheckResult, Health, Report, Result
from remige.modules.health.health import FAIL, OK, WARN


class Greetings:
    """Any service, to ask for in the checks."""

    name = "Ada"


class CheckWithService:
    def __init__(self, greetings: Greetings) -> None:
        self.greetings = greetings

    def check(self) -> Result:
        return Result.ok(f"{self.greetings.name} is here")


class AsyncCheck:
    async def check(self, greetings: Greetings) -> Result:
        return Result.warn(f"async, {greetings.name}")


def function_check(greetings: Greetings) -> Result:
    return Result.ok(greetings.name)


def no_result() -> None:
    return None


def wrong_result() -> str:
    return "all good"


def explodes() -> Result:
    raise ConnectionError("connection refused\nsecond line")


def explodes_silently() -> Result:
    raise TimeoutError


def health(timeout: float = 5.0) -> Health:
    app = Application()
    app.singleton(Greetings)
    return Health(app, timeout=timeout)


def results(report: Report) -> dict[str, tuple[str, str]]:
    return {check.name: (check.status, check.detail) for check in report.checks}


def test_result() -> None:
    assert Result.ok() == Result(OK, "")
    assert Result.warn("slow") == Result(WARN, "slow")
    assert Result.fail("down") == Result(FAIL, "down")


def test_classes_functions_async_and_errors() -> None:
    checks = health()
    checks.check("class", CheckWithService)
    checks.check("async", AsyncCheck)
    checks.check("function", function_check, critical=True)
    checks.check("nothing", no_result)
    checks.check("wrong", wrong_result)
    checks.check("exception", explodes)
    checks.check("silent", explodes_silently)
    assert results(checks.run()) == {
        "class": (OK, "Ada is here"),
        "async": (WARN, "async, Ada"),
        "function": (OK, "Ada"),
        "nothing": (OK, ""),  # None counts as ok
        "wrong": (FAIL, "the check returned 'all good': it must return a Result"),
        "exception": (FAIL, "ConnectionError: connection refused"),
        "silent": (FAIL, "TimeoutError"),
    }


def test_registering_wrong() -> None:
    checks = health().check("one", no_result)
    with pytest.raises(ValueError, match="The check 'one' already exists: choose another name."):
        checks.check("one", no_result)
    with pytest.raises(TypeError, match="Greetings must have a check\\(\\) method"):
        checks.check("two", Greetings)
    with pytest.raises(TypeError, match="wants a class with check\\(\\) or a function"):
        checks.check("three", "not callable")  # type: ignore[arg-type]


def test_all_together_with_a_time_limit() -> None:
    go = threading.Event()

    def slow() -> Result:
        go.wait(5)
        return Result.ok()

    def a_bit_slow() -> Result:
        time.sleep(0.05)
        return Result.ok()

    checks = health(timeout=0.2)
    checks.check("stuck", slow)
    for number in range(5):
        checks.check(f"slow-{number}", a_bit_slow)
    start = time.monotonic()
    report = checks.run()
    go.set()
    assert time.monotonic() - start < 0.6  # together: not 0.2 + 5 x 0.05
    stuck = report.checks[0]
    assert (stuck.status, stuck.detail) == (FAIL, "no answer in 0.2 s")
    assert stuck.duration_ms >= 200
    assert all(check.status == OK for check in report.checks[1:])


def test_the_time_limit_of_a_check() -> None:
    go = threading.Event()
    checks = health(timeout=5).check("lazy", lambda: go.wait(5), timeout=0.05)
    assert checks.checks["lazy"].timeout == 0.05
    assert results(checks.run()) == {"lazy": (FAIL, "no answer in 0.05 s")}
    go.set()


def test_only_and_only_the_critical_ones() -> None:
    checks = health()
    checks.check("database", no_result, critical=True)
    checks.check("cache", no_result)
    checks.check("queue", no_result)
    assert [c.name for c in checks.run(["queue", "database"]).checks] == ["database", "queue"]
    assert [c.name for c in checks.run(critical_only=True).checks] == ["database"]
    with pytest.raises(ValueError, match="Unknown checks: disk. The checks are: database, cache, queue."):
        checks.run(["disk"])
    with pytest.raises(ValueError, match="The checks are: none."):
        health().run(["disk"])


def test_the_report() -> None:
    def report(*statuses: tuple[str, bool]) -> Report:
        return Report(
            [CheckResult(f"c{n}", status, "", 1, critical) for n, (status, critical) in enumerate(statuses)]
        )

    assert (report().status, report().ready) == (OK, True)
    assert (report((OK, True), (WARN, False)).status, report((WARN, True)).ready) == (WARN, True)
    non_critical = report((OK, True), (FAIL, False), (WARN, False))
    assert (non_critical.status, non_critical.ready) == (FAIL, True)
    assert non_critical.named(FAIL) == ["c1"] and non_critical.named(WARN) == ["c2"]
    assert (report((FAIL, True)).status, report((FAIL, True)).ready) == (FAIL, False)
    assert non_critical.to_dict(details=False) == {"status": FAIL}
    assert non_critical.to_dict()["checks"]["c1"] == {
        "status": FAIL,
        "detail": "",
        "duration_ms": 1,
        "critical": False,
    }


def test_drain() -> None:
    checks = health()
    assert not checks.draining
    checks.drain()
    assert checks.draining


class MyChecks(ServiceProvider):
    def register(self) -> None:
        self.app.singleton(Greetings)

    def health(self, health: Health) -> None:
        health.check("greetings", CheckWithService, critical=True, timeout=1)


def test_the_provider_collects_the_checks_of_the_providers() -> None:
    app = Application(providers=[HealthProvider, MyChecks], config=Config({"HEALTH_TIMEOUT": "2.5"}))
    checks = app.resolve(Health)
    assert app.resolve(Health) is checks
    assert checks.timeout == 2.5
    assert list(checks.checks) == ["greetings"]  # no Remige module: none of its checks
    assert results(checks.run()) == {"greetings": (OK, "Ada is here")}
    assert "health" in app.console.commands


@pytest.mark.parametrize(
    ("setting", "value", "error"),
    [
        ("HEALTH_TIMEOUT", "x", "'HEALTH_TIMEOUT' must be a number, not 'x'."),
        ("HEALTH_QUEUE_MAX_WAIT", "5m", "'HEALTH_QUEUE_MAX_WAIT' must be an integer, not '5m'."),
        (
            "HEALTH_SCHEDULE_MAX_DELAY",
            "x",
            "'HEALTH_SCHEDULE_MAX_DELAY' must be an integer, not 'x'.",
        ),
        ("HEALTH_MAIL", "maybe", "'HEALTH_MAIL' must be true or false (true/false, 1/0), not 'maybe'."),
    ],
)
def test_a_wrong_setting_stops_the_startup(setting: str, value: str, error: str) -> None:
    # at startup, like the other modules: not at the first health check, maybe in production.
    # Even if the check that uses it isn't there (here no queue and no scheduler)
    with pytest.raises(ConfigError) as exc_info:
        Application(providers=[HealthProvider], config=Config({setting: value}))
    assert str(exc_info.value) == error
