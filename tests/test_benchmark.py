"""The performance measures and the comparison of two checkouts (``.github/scripts/benchmark.py``).

The measures run for real, but once and with tiny batches: here they must work, not be precise.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / ".github" / "scripts" / "benchmark.py"


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("benchmark", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


benchmark = _script()


@pytest.fixture
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    """One process, one batch of one call: the measures run in a moment."""
    monkeypatch.setattr(benchmark, "PROCESSES", 1)
    monkeypatch.setattr(benchmark, "BATCHES", 1)
    monkeypatch.setattr(benchmark.timeit.Timer, "autorange", lambda self: (1, 0.0))


@pytest.mark.usefixtures("quick")
def test_every_measure_runs() -> None:
    results = benchmark.measure()
    assert list(results) == list(benchmark.MEASURES)
    assert all(isinstance(seconds, float) for seconds in results.values())
    assert results["resolve: existing singleton"] > 0


def test_the_application_has_every_module() -> None:
    app = benchmark._application()
    try:
        names = {type(provider).__name__ for provider in app.providers}
    finally:
        app.shutdown()
    assert names == {
        "DatabaseProvider",
        "CacheProvider",
        "EventsProvider",
        "QueueProvider",
        "ScheduleProvider",
        "MailProvider",
        "StorageProvider",
        "HealthProvider",
        "SecurityProvider",
    }


def test_the_autowired_chain_is_built() -> None:
    app = benchmark._container_app()
    controller = app.resolve(benchmark.Controller)
    assert isinstance(controller.service.repository.settings, benchmark.Settings)
    with app.scope():
        assert app.resolve(benchmark.PerRequest).shared is app.resolve(benchmark.Shared)


class FakeRuns:
    """``run_checkout`` without processes: each checkout answers from a list, in order."""

    def __init__(self, answers: dict[Path, list[dict[str, float]]]) -> None:
        self.answers = answers
        self.order: list[Path] = []

    def __call__(self, src: Path) -> dict[str, float]:
        self.order.append(src)
        return self.answers[src].pop(0)


BASE, HEAD = Path("base/src"), Path("head/src")


def test_compare_alternates_the_checkouts_and_keeps_the_fastest() -> None:
    runs = FakeRuns(
        {
            BASE: [{"x": 3.0}, {"x": 1.0}, {"x": 2.0}],
            HEAD: [{"x": 2.0}, {"x": 4.0}, {"x": 1.5}],
        }
    )
    base, head = benchmark.compare(BASE, HEAD, rounds=3, run=runs)
    assert (base, head) == ({"x": 1.0}, {"x": 1.5})
    assert runs.order == [BASE, HEAD, HEAD, BASE, BASE, HEAD]


def test_report_marks_the_slower_measures() -> None:
    base = {"same": 1.0, "a bit slower": 1.0, "much slower": 0.001, "faster": 2e-6}
    head = {"same": 1.0, "a bit slower": 1.2, "much slower": 0.0013, "faster": 1e-6, "new": 0.5}
    text, failed = benchmark.report(base, head)
    assert failed == ["much slower"]
    assert "| same | 1000.0 ms | 1000.0 ms | +0% | ✅ |" in text
    assert "| a bit slower | 1000.0 ms | 1200.0 ms | +20% | ⚠️ slower |" in text
    assert "| much slower | 1.0 ms | 1.3 ms | +30% | ❌ slower |" in text
    assert "| faster | 2.0 µs | 1.0 µs | -50% | ✅ |" in text
    assert "| new | — | 500.0 ms | — | new |" in text


def test_the_thresholds() -> None:
    assert benchmark.verdict(1.10) == "✅"
    assert benchmark.verdict(1.11) == "⚠️ slower"
    assert benchmark.verdict(1.25) == "⚠️ slower"
    assert benchmark.verdict(1.26) == "❌ slower"


def test_main_json_prints_the_measures(quick: None, capsys: pytest.CaptureFixture[str]) -> None:
    assert benchmark.main(["--json"]) == 0
    assert list(json.loads(capsys.readouterr().out)) == list(benchmark.MEASURES)


def test_main_alone_measures_this_checkout(capsys: pytest.CaptureFixture[str]) -> None:
    runs = FakeRuns({benchmark.SRC: [{"x": 0.002}, {"x": 0.001}]})
    assert benchmark.main([], run=runs) == 0
    assert "| x | 1.0 ms |" in capsys.readouterr().out  # one round: both turns, the fastest


def test_main_compare_writes_the_summary_and_fails_when_much_slower(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    runs = FakeRuns({BASE: [{"x": 1.0}], benchmark.SRC: [{"x": 2.0}]})
    assert benchmark.main(["--compare", str(BASE), "--rounds", "1"], run=runs) == 1
    out = capsys.readouterr().out
    assert "::error::x is more than 25% slower than on main" in out
    assert "## Performance: this branch against main" in summary.read_text(encoding="utf-8")


def test_main_compare_passes_when_not_slower(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    runs = FakeRuns({BASE: [{"x": 1.0}], benchmark.SRC: [{"x": 1.05}]})
    assert benchmark.main(["--compare", str(BASE), "--rounds", "1"], run=runs) == 0
    assert "::error::" not in capsys.readouterr().out


def test_run_checkout_measures_in_a_new_process(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []

    def run(command: list[str], **options: Any) -> subprocess.CompletedProcess[str]:
        calls.append({"command": command, **options})
        return subprocess.CompletedProcess(command, 0, stdout='{"x": 0.5}')

    monkeypatch.setattr(benchmark.subprocess, "run", run)
    assert benchmark.run_checkout(BASE) == {"x": 0.5}
    [call] = calls
    assert call["command"] == [sys.executable, str(SCRIPT), "--json"]
    assert call["env"]["PYTHONPATH"] == str(BASE.resolve())
    assert call["cwd"] != str(Path.cwd())  # an empty folder: no .env of the project is read
