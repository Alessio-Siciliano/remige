"""remige health, and the --health-port of queue:work and schedule:work."""

from __future__ import annotations

import json
import re
import signal
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from remige import (
    Application,
    Config,
    DatabaseProvider,
    HealthProvider,
    QueueProvider,
    ScheduleProvider,
    ServiceProvider,
)
from remige.modules.health import Health, Result
from remige.modules.queue import Queue
from remige.modules.queue import commands as queue_commands
from remige.modules.queue.queues import DatabaseQueue
from remige.modules.queue.worker import Worker
from remige.modules.schedule import Schedule
from remige.modules.schedule import commands as schedule_commands
from remige.modules.schedule.runner import Scheduler, ScheduleWorker

from ...helpers import TEST_APP_KEY, log_fields, log_lines


def works() -> Result:
    return Result.ok("answers")


def slow() -> Result:
    return Result.warn("3 jobs failed: remige queue:failed")


def broken() -> Result:
    raise ConnectionError("connection refused")


class Healthy(ServiceProvider):
    def health(self, health: Health) -> None:
        health.check("database", works, critical=True)
        health.check("queue", slow)


class BrokenCache(ServiceProvider):
    def health(self, health: Health) -> None:
        health.check("cache", broken)


class BrokenDatabase(ServiceProvider):
    def health(self, health: Health) -> None:
        health.check("db", broken, critical=True)


def run(
    capsys: pytest.CaptureFixture[str], *providers: type[ServiceProvider], args: list[str]
) -> tuple[int, str]:
    app = Application(providers=[HealthProvider, *providers], config=Config({}))
    code = app.console.run(["health", *args])
    return code, capsys.readouterr().out


def without_timings(text: str) -> str:
    """The milliseconds change every round: removes them, with the alignment spaces."""
    return "\n".join(" ".join(re.sub(r"\s+\d+ ms\s+", " ", line).split()) for line in text.splitlines())


def test_remige_health(capsys: pytest.CaptureFixture[str]) -> None:
    code, out = run(capsys, Healthy, args=[])
    assert code == 0
    lines = out.splitlines()
    assert lines[0].startswith("database  ok          ") and lines[0].endswith(" ms  answers")
    assert without_timings(out) == (
        "database ok answers\nqueue warning 3 jobs failed: remige queue:failed\n\n"
        "Status: ready, with warnings: queue"
    )


def test_a_non_critical_check_that_fails(capsys: pytest.CaptureFixture[str]) -> None:
    code, out = run(capsys, Healthy, BrokenCache, args=[])
    assert code == 0  # ready all the same: the cache is not critical
    assert "cache FAILED ConnectionError: connection refused" in without_timings(out)
    assert out.endswith("Status: ready, but not working: cache\n")


def test_a_critical_check_that_fails(capsys: pytest.CaptureFixture[str]) -> None:
    code, out = run(capsys, Healthy, BrokenDatabase, args=[])
    assert code == 1
    assert out.endswith("Status: NOT READY, not working: db\n")


def test_ready_only_and_json(capsys: pytest.CaptureFixture[str]) -> None:
    code, out = run(capsys, Healthy, BrokenCache, args=["--ready"])
    assert code == 0 and without_timings(out) == "database ok answers\n\nStatus: all ok"
    code, out = run(capsys, Healthy, BrokenCache, args=["--only", "queue, cache", "--json"])
    report = json.loads(out)
    assert code == 0 and report["status"] == "fail" and list(report["checks"]) == ["queue", "cache"]
    assert report["checks"]["cache"]["critical"] is False


def test_unknown_names_and_no_checks(capsys: pytest.CaptureFixture[str]) -> None:
    code, out = run(capsys, Healthy, args=["--only", "disk"])
    assert (code, out) == (2, "Error: Unknown checks: disk. The checks are: database, queue.\n")
    code, out = run(capsys, args=[])
    assert (code, out) == (0, "No checks to run.\nStatus: all ok\n")


# -- --health-port of the workers -----------------------------------------------------------------


@pytest.fixture
def signals(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    installed: list[Any] = []
    monkeypatch.setattr(signal, "signal", lambda number, handler: installed.append((number, handler)))
    return installed


def ask(port: int, path: str) -> int:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as response:  # noqa: S310
            return int(response.status)
    except urllib.error.HTTPError as error:
        with error:  # close it: since Python 3.14 a response left open gives a ResourceWarning
            return error.code


def test_queue_work_with_health_port(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], signals: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    config = Config(
        {
            "DATABASE_URL": f"sqlite:///{tmp_path / 'db.sqlite3'}",
            "APP_KEY": TEST_APP_KEY,
            "QUEUE_DRIVER": "database",
            "MIGRATIONS_PATH": str(tmp_path / "migrations"),
        }
    )
    app = Application(providers=[DatabaseProvider, QueueProvider, HealthProvider], config=config)
    for command in (["queue:table"], ["migrate"]):
        assert app.console.run(command) == 0
    seen: dict[str, int] = {}

    def fake_run(worker: Worker, options: Any) -> int:
        port = int(lines[-1].split("Health checks on :")[1].split(" ")[0])
        seen["livez"], seen["readyz"] = ask(port, "/livez"), ask(port, "/readyz")
        signals[0][1](signal.SIGTERM, None)  # SIGTERM arrives: it stops, and is no longer ready
        seen["after"] = ask(port, "/readyz")
        return 0

    monkeypatch.setattr(Worker, "run", fake_run)
    free_port = 0
    with log_lines("remige.health") as lines, log_fields("remige.health") as fields:
        assert app.console.run(["queue:work", "--health-port", str(free_port)]) == 0
    assert lines[0].startswith("INFO Health checks on :")
    port = int(lines[0].split(":")[1].split(" ")[0])
    assert fields == [{"event.name": "remige.health.listening", "remige.health.port": port}]
    assert seen == {"livez": 200, "readyz": 200, "after": 503}
    assert app.resolve(Health).draining


def test_the_heartbeat_of_the_worker(tmp_path: Path) -> None:
    config = Config(
        {
            "DATABASE_URL": f"sqlite:///{tmp_path / 'db.sqlite3'}",
            "APP_KEY": TEST_APP_KEY,
            "QUEUE_DRIVER": "database",
        }
    )
    app = Application(providers=[DatabaseProvider, QueueProvider], config=config)
    queue = app.resolve(Queue)
    assert isinstance(queue, DatabaseQueue)
    now = [1000.0]
    worker = Worker(app, queue, clock=lambda: now[0])
    assert worker.alive()
    now[0] += queue.retry_after + 60
    assert worker.alive()
    now[0] += 1
    assert not worker.alive()  # the loop hasn't come by for more than retry_after + 60 seconds


def test_the_heartbeat_of_schedule_work() -> None:
    app = Application(providers=[ScheduleProvider])
    now = [datetime(2026, 12, 14, 8, 0, 30)]

    def sleep(seconds: float) -> None:
        now[0] += timedelta(seconds=seconds)

    worker = ScheduleWorker(app.resolve(Scheduler), clock=lambda: now[0], sleeper=sleep)
    now[0] += timedelta(seconds=90)
    assert worker.alive()
    now[0] += timedelta(seconds=1)
    assert not worker.alive()  # the loop hasn't come by for more than 90 seconds
    assert worker.run(max_minutes=1) == 1  # the loop runs and updates the heartbeat
    assert worker.alive()


class Tasks(ServiceProvider):
    def schedule(self, schedule: Schedule) -> None:
        schedule.call(works).daily_at("08:00")


def test_schedule_work_with_health_port(signals: list[Any], monkeypatch: pytest.MonkeyPatch) -> None:
    app = Application(providers=[ScheduleProvider, HealthProvider, Tasks], config=Config({}))
    seen: list[int] = []

    def fake_run(worker: ScheduleWorker, max_minutes: int | None = None) -> int:
        port = int(lines[-1].split("Health checks on :")[1].split(" ")[0])
        seen.append(ask(port, "/livez"))
        signals[0][1](signal.SIGTERM, None)
        seen.append(ask(port, "/readyz"))
        return 0

    monkeypatch.setattr(ScheduleWorker, "run", fake_run)
    with log_lines("remige.health") as lines, log_lines("remige.schedule") as scheduler:
        assert app.console.run(["schedule:work", "--health-port", "0"]) == 0
    assert seen == [200, 503]
    assert scheduler[-1] == "INFO Scheduler stopped."


def test_without_health_provider_it_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from remige.exceptions import ConfigError

    app = Application(providers=[ScheduleProvider, Tasks], config=Config({}))
    with pytest.raises(
        ConfigError, match="but the health module is not active.\nTo turn it on, add HealthProvider"
    ):
        app.console.run(["schedule:work", "--health-port", "0"])


assert queue_commands and schedule_commands  # the command modules, for who reads the tests
