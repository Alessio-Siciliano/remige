"""How fast Remige is on the paths every application takes, and whether a change slows them down.

    python .github/scripts/benchmark.py                      # measures this checkout
    python .github/scripts/benchmark.py --compare ../main/src  # this checkout against another one

What is measured (see ``MEASURES``): importing Remige, ``remige --help``, starting an
application with every module, resolving services from the container, opening a scope.

The CI of a pull request (``.github/workflows/benchmark.yml``) compares the branch with
``main``. Times on a shared CI machine vary by 10-20% from one run to the next, so a number
saved weeks ago can't be compared with today's. Instead both checkouts are measured on the
same machine, in turns (``ROUNDS`` times, alternating which goes first), and each measure
keeps its fastest run: the noise hits both alike. A measure more than 10% slower is a
warning, more than 25% fails the job.

Each checkout is measured in its own process, with its ``src`` on ``PYTHONPATH``: the
measuring code is this file's, the Remige measured is the checkout's. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import timeit
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

SRC = Path(__file__).resolve().parents[2] / "src"
ROUNDS = 3
WARN = 1.10  # 10% slower: a warning
FAIL = 1.25  # 25% slower: the job fails

PROCESSES = 10  # new Python processes per measure of a start-up (the fastest is kept)
BATCHES = 5  # batches of calls per measure of a call (the fastest is kept)

Results = dict[str, float]  # measure -> seconds (the fastest run)


# --- the measures (run in a child process, with the measured Remige importable) ----------


def _best_process(code: str) -> float:
    """The fastest of ``PROCESSES`` fresh Python processes running ``code``."""
    best = float("inf")
    for _ in range(PROCESSES):
        start = timeit.default_timer()
        subprocess.run([sys.executable, "-c", code], check=True, capture_output=True)
        best = min(best, timeit.default_timer() - start)
    return best


def _best_call(call: Callable[[], object]) -> float:
    """Seconds per call of ``call``: the fastest of ``BATCHES`` batches, timeit's way."""
    timer = timeit.Timer(call)
    number, _ = timer.autorange()  # enough calls for a batch of at least 0.2 s
    return min(timer.repeat(repeat=BATCHES, number=number)) / number


def import_remige() -> float:
    """``import remige`` in a new process, minus the start of Python itself."""
    return _best_process("import remige") - _best_process("pass")


def cli_help() -> float:
    """``remige --help``: the start of every command (Python included)."""
    return _best_process("from remige.console import main; main(['--help'])")


def _application() -> Any:
    """An application with every module, as a project that uses all of them."""
    from remige import (
        Application,
        CacheProvider,
        Config,
        DatabaseProvider,
        EventsProvider,
        HealthProvider,
        MailProvider,
        QueueProvider,
        ScheduleProvider,
        SecurityProvider,
        StorageProvider,
    )

    config = Config(
        {
            "DATABASE_URL": "sqlite:///:memory:",
            "APP_KEY": "benchmark-key-benchmark-key-benchmark-key-1",
            "STORAGE_ROOT": tempfile.gettempdir(),
            "MAIL_DRIVER": "log",
            "CACHE_DRIVER": "memory",
            "QUEUE_DRIVER": "sync",
        }
    )
    providers = [
        DatabaseProvider,
        CacheProvider,
        EventsProvider,
        QueueProvider,
        ScheduleProvider,
        MailProvider,
        StorageProvider,
        HealthProvider,
        SecurityProvider,
    ]
    return Application(providers=providers, config=config)


def application_start() -> float:
    """``Application(providers=[...])`` with every module (register and boot), then shutdown."""

    def start() -> None:
        _application().shutdown()

    return _best_call(start)


class Settings:
    pass


class Repository:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings


class Service:
    def __init__(self, repository: Repository, settings: Settings) -> None:
        self.repository = repository


class Controller:
    def __init__(self, service: Service, repository: Repository) -> None:
        self.service = service


class Shared:
    pass


class PerRequest:
    def __init__(self, shared: Shared) -> None:
        self.shared = shared


def _container_app() -> Any:
    from remige import Application, Config

    app = Application(config=Config({}))
    app.singleton(Shared)
    app.scoped(PerRequest)
    return app


def resolve_autowired() -> float:
    """``app.resolve(Controller)``: four classes built by autowiring, none registered."""
    app = _container_app()
    return _best_call(lambda: app.resolve(Controller))


def resolve_singleton() -> float:
    """``app.resolve(Shared)`` of a singleton already created."""
    app = _container_app()
    app.resolve(Shared)
    return _best_call(lambda: app.resolve(Shared))


def scope_round_trip() -> float:
    """``with app.scope():`` resolving one scoped service, then closing the scope."""
    app = _container_app()

    def request() -> None:
        with app.scope():
            app.resolve(PerRequest)

    return _best_call(request)


#: the name in the report -> the function that measures it (its docstring says how)
MEASURES: dict[str, Callable[[], float]] = {
    "import remige": import_remige,
    "remige --help": cli_help,
    "application start (every module)": application_start,
    "resolve: 4 autowired classes": resolve_autowired,
    "resolve: existing singleton": resolve_singleton,
    "scope: open, resolve, close": scope_round_trip,
}


def measure() -> Results:
    """Every measure, in this process, with the Remige on ``sys.path``."""
    return {name: function() for name, function in MEASURES.items()}


# --- comparing two checkouts --------------------------------------------------------------

Runner = Callable[[Path], Results]


def run_checkout(src: Path) -> Results:
    """The measures of the Remige in ``src``, in a new process (in an empty folder)."""
    env = {**os.environ, "PYTHONPATH": str(src.resolve())}
    with tempfile.TemporaryDirectory() as folder:
        done = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--json"],
            check=True,
            capture_output=True,
            text=True,
            env=env,
            cwd=folder,
        )
    results: Results = json.loads(done.stdout)
    return results


def compare(
    base: Path, head: Path, rounds: int = ROUNDS, run: Runner = run_checkout
) -> tuple[Results, Results]:
    """Both checkouts, ``rounds`` times in turns (alternating which goes first): the best of each."""
    best: dict[Path, Results] = {base: {}, head: {}}
    for round_ in range(rounds):
        for src in (base, head) if round_ % 2 == 0 else (head, base):
            for name, seconds in run(src).items():
                best[src][name] = min(seconds, best[src].get(name, float("inf")))
    return best[base], best[head]


def _time(seconds: float) -> str:
    if seconds >= 1e-3:
        return f"{seconds * 1e3:.1f} ms"
    return f"{seconds * 1e6:.1f} µs"


def verdict(ratio: float) -> str:
    if ratio > FAIL:
        return "❌ slower"
    if ratio > WARN:
        return "⚠️ slower"
    return "✅"


def report(base: Mapping[str, float], head: Mapping[str, float]) -> tuple[str, list[str]]:
    """A Markdown table (main vs this branch), and the measures over the ``FAIL`` threshold."""
    lines = [
        "| Measure | main | this branch | change | |",
        "|---|---:|---:|---:|---|",
    ]
    failed: list[str] = []
    for name in head:
        if name not in base:  # a new measure: nothing to compare it with
            lines.append(f"| {name} | — | {_time(head[name])} | — | new |")
            continue
        ratio = head[name] / base[name]
        lines.append(
            f"| {name} | {_time(base[name])} | {_time(head[name])} | {ratio - 1:+.0%} | {verdict(ratio)} |"
        )
        if ratio > FAIL:
            failed.append(name)
    return "\n".join(lines), failed


def table(results: Mapping[str, float]) -> str:
    """A Markdown table of one checkout's measures."""
    rows = [f"| {name} | {_time(seconds)} |" for name, seconds in results.items()]
    return "\n".join(["| Measure | time |", "|---|---:|", *rows])


def main(argv: Sequence[str] | None = None, *, run: Runner = run_checkout) -> int:
    parser = argparse.ArgumentParser(description="Remige's performance: measure, or compare two checkouts.")
    parser.add_argument("--compare", type=Path, metavar="BASE_SRC", help="the src folder to compare with")
    parser.add_argument("--rounds", type=int, default=ROUNDS, help=f"turns per checkout (default {ROUNDS})")
    parser.add_argument("--json", action="store_true", help=argparse.SUPPRESS)  # the child process
    arguments = parser.parse_args(argv)

    if arguments.json:
        print(json.dumps(measure()))
        return 0
    if arguments.compare is None:
        print(table(compare(SRC, SRC, rounds=1, run=run)[1]))
        return 0

    base, head = compare(arguments.compare, SRC, rounds=arguments.rounds, run=run)
    text, failed = report(base, head)
    summary = (
        f"## Performance: this branch against main\n\n{text}\n\n"
        f"Fastest of {arguments.rounds} round{'s' * (arguments.rounds != 1)} per checkout, "
        "measured in turns on the same machine. "
        f"⚠️ more than {WARN - 1:.0%} slower, ❌ more than {FAIL - 1:.0%} slower (the job fails).\n"
    )
    print(summary)
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as file:
            file.write(summary)
    for name in failed:
        print(f"::error::{name} is more than {FAIL - 1:.0%} slower than on main")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
