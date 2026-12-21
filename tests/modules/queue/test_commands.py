"""The commands of events and queues: event:list, make:event, make:listener, make:job, queue:*."""

from __future__ import annotations

import ast
import logging
import signal
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from remige import Application, Config, DatabaseProvider, EventsProvider, QueueProvider, ServiceProvider
from remige.modules.queue import Queue
from remige.modules.queue.commands import _on_stop_signals, _said

from ...helpers import TEST_APP_KEY, log_fields, log_lines
from .sample import LOG, BrokenFailed, Greet, Queued, RecordStat, SendEmail, UserRegistered


@pytest.fixture(autouse=True)
def _empty_log() -> Iterator[None]:
    LOG.clear()
    yield
    LOG.clear()


@pytest.fixture(autouse=True)
def _in_the_project_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The make:* commands write in app/...: as in a project, with relative paths."""
    monkeypatch.chdir(tmp_path)


@pytest.fixture(autouse=True)
def _no_signals(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """queue:work installs the SIGTERM and SIGINT handlers: in tests we don't touch the real ones."""
    installed: list[Any] = []
    monkeypatch.setattr(signal, "signal", lambda number, handler: installed.append((number, handler)))
    return installed


class EventProvider(ServiceProvider):
    listen = {UserRegistered: [RecordStat, SendEmail, Queued]}


def make_app(tmp_path: Path, driver: str = "database", *providers: type[ServiceProvider]) -> Application:
    config = Config(
        {
            "DATABASE_URL": f"sqlite:///{tmp_path / 'db.sqlite3'}",
            "QUEUE_DRIVER": driver,
            "APP_KEY": TEST_APP_KEY,
            "MIGRATIONS_PATH": str(tmp_path / "migrations"),
        }
    )
    return Application(providers=[DatabaseProvider, EventsProvider, QueueProvider, *providers], config=config)


def run(app: Application, capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str]:
    code = app.console.run(list(argv))
    return code, capsys.readouterr().out


# -- events -------------------------------------------------------------------------------------


def test_event_list(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = run(make_app(tmp_path, "sync"), capsys, "event:list")
    assert code == 0
    assert out.strip() == "No events bound: add a `listen` dictionary to a provider."
    code, out = run(make_app(tmp_path, "sync", EventProvider), capsys, "event:list")
    assert out.splitlines() == [
        "UserRegistered",
        "  → RecordStat",
        "  → SendEmail   (after_commit)",
        "  → Queued   (queued)",
    ]


def test_make_event_and_make_listener(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    app = make_app(tmp_path, "sync")
    code, out = run(app, capsys, "make:event", "OrderPaid")
    event = Path("app/events/order_paid.py")
    assert (code, out.strip()) == (0, f"Created: {event}")
    assert "class OrderPaid:" in event.read_text()
    assert Path("app/events/__init__.py").exists()

    code, out = run(app, capsys, "make:listener", "IssueInvoice", "--event", "OrderPaid")
    listener = Path("app/listeners/issue_invoice.py")
    assert code == 0
    assert "Next: add it to the `listen` dictionary of a provider: OrderPaid: [IssueInvoice]" in out
    text = listener.read_text()
    assert "from app.events.order_paid import OrderPaid" in text
    assert "def handle(self, event: OrderPaid) -> None:" in text

    code, out = run(app, capsys, "make:listener", "WriteLog", "--path", "others")
    text = Path("others/write_log.py").read_text()
    assert "def handle(self, event: object) -> None:" in text
    assert "import" not in text.split('"""', 2)[2].split("class")[0]

    for file in (event, listener, Path("others/write_log.py")):
        ast.parse(file.read_text())  # valid Python code

    code, out = run(app, capsys, "make:event", "OrderPaid")
    assert (code, "already exists" in out) == (1, True)
    code, out = run(app, capsys, "make:event", "order_paid")
    assert (code, "UserRegistered" in out) == (1, True)
    code, out = run(app, capsys, "make:listener", "x")
    assert (code, "SendWelcomeEmail" in out) == (1, True)


def test_make_job_and_project_stubs(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    app = make_app(tmp_path, "sync")
    code, out = run(app, capsys, "make:job", "SendReport")
    job = Path("app/jobs/send_report.py")
    assert (code, out.strip()) == (0, f"Created: {job}")
    ast.parse(job.read_text())
    assert "class SendReport(Job):" in job.read_text()
    code, out = run(app, capsys, "make:job", "lowercase")
    assert (code, out.startswith("Error: Invalid name") and "SendReport" in out) == (1, True)

    Path("stubs").mkdir()
    Path("stubs/job.stub").write_text("# my stub: {{ class }}\n")
    run(app, capsys, "make:job", "Custom")
    assert Path("app/jobs/custom.py").read_text() == "# my stub: Custom\n"


@pytest.mark.parametrize(
    "name",
    [
        "Foo\n",  # "^...$" with match() accepted it: the file was "foo\n.py"
        "None",  # a keyword: "class None:" isn't Python
        "True",
        "A" * 101,  # too long for some file systems
    ],
)
def test_names_that_cant_be_a_class(tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str) -> None:
    app = make_app(tmp_path, "sync")
    for command in ("make:event", "make:listener", "make:job"):
        code, out = run(app, capsys, command, name)
        assert (code, out.startswith(f"Error: Invalid name {name!r}")) == (1, True)
    assert not Path("app").exists()


def test_the_event_of_a_listener_is_a_class_name(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    app = make_app(tmp_path, "sync")
    code, out = run(app, capsys, "make:listener", "Spy", "--event", "X; import os; os.system('echo PWNED')")
    assert code == 1
    assert out.startswith("Error: invalid --event \"X; import os; os.system('echo PWNED')\"")
    assert not Path("app/listeners").exists()


def test_clean_errors_instead_of_tracebacks(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    app = make_app(tmp_path, "sync")
    Path("a_file").write_text("")
    code, out = run(app, capsys, "make:event", "OrderPaid", "--path", "a_file/events")
    assert code == 1
    assert out.startswith("Error: Can't create 'a_file/events/__init__.py': ")

    Path("stubs").mkdir()
    Path("stubs/job.stub").write_text("class {{ class }}({{ base }}): ...\n")
    code, out = run(app, capsys, "make:job", "SendReport")
    assert (code, out.strip()) == (
        1,
        "Error: The template 'stubs/job.stub' has an unknown placeholder {{ base }}: it can use {{ class }}.",
    )
    assert not Path("app/jobs/send_report.py").exists()


# -- queue ---------------------------------------------------------------------------------------


QUEUE_COMMANDS = (
    ["queue:work"],
    ["queue:failed"],
    ["queue:retry", "all"],
    ["queue:forget", "1"],
    ["queue:flush"],
)


def test_the_queue_commands_need_the_database(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    app = make_app(tmp_path, "sync")
    for command in QUEUE_COMMANDS:
        code, out = run(app, capsys, *command)
        assert code == 1
        assert out.startswith(f"Error: `{command[0]}` needs the queue in the database")
        assert "QUEUE_DRIVER=database" in out and "SyncQueue" in out


@pytest.fixture
def app(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Application:
    app = make_app(tmp_path)
    code, out = run(app, capsys, "queue:table")
    assert code == 0 and "create_jobs_table" in out and "Next: remige migrate" in out
    assert app.console.run(["migrate"]) == 0
    capsys.readouterr()
    return app


def test_queue_table_with_stub_and_folder(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    app = make_app(tmp_path)
    Path("stubs").mkdir()
    Path("stubs/queue.tables.stub").write_text("# tables {{ table }} and {{ failed_table }}\n")
    code, out = run(app, capsys, "queue:table", "--path", str(tmp_path / "elsewhere"))
    file = next((tmp_path / "elsewhere").glob("*_create_jobs_table.py"))
    assert code == 0
    assert file.read_text() == "# tables jobs and failed_jobs\n"


def test_queue_work(app: Application, capsys: pytest.CaptureFixture[str], _no_signals: list[Any]) -> None:
    queue = app.resolve(Queue)
    queue.push(Greet("Ada"))
    queue.push(Greet("Bob"), queue="high")
    with log_lines("remige.queue") as lines, log_fields("remige.queue") as fields:
        code, _ = run(app, capsys, "queue:work", "--queue", "high,default", "--stop-when-empty")
    assert code == 0
    assert fields[0] == {"event.name": "remige.worker.started", "remige.worker.queues": ["high", "default"]}
    assert fields[-1] == {"event.name": "remige.worker.stopped", "remige.worker.processed": 2}
    assert LOG == ["hello Bob", "hello Ada"]
    assert lines[0] == "INFO Worker started on the queues: high, default. Ctrl+C to stop it."
    assert lines[-1] == "INFO Worker stopped: 2 jobs run."
    assert [number for number, _ in _no_signals] == [signal.SIGTERM, signal.SIGINT]

    queue.push(Greet("Eva"))
    queue.push(Greet("Ivo"))
    with log_lines("remige.queue") as lines:
        code, _ = run(app, capsys, "queue:work", "--once")
    assert LOG[-1] == "hello Eva" and lines[-1] == "INFO Worker stopped: 1 job run."
    code, out = run(app, capsys, "queue:work", "--max-jobs", "5", "--max-time", "0.01", "--sleep", "0.02")
    assert LOG[-1] == "hello Ivo"


def test_signals(capsys: pytest.CaptureFixture[str], _no_signals: list[Any]) -> None:
    stopped: list[bool] = []
    _on_stop_signals(lambda: stopped.append(True))
    _, handler = _no_signals[0]
    handler(signal.SIGTERM, None)
    assert stopped == [True]
    assert "finishing the current job" in capsys.readouterr().out


def test_the_worker_logs_the_stop(_no_signals: list[Any]) -> None:
    stopped: list[bool] = []
    _on_stop_signals(lambda: stopped.append(True), say=_said(logging.getLogger("remige.queue"), "remige.x"))
    _, handler = _no_signals[0]
    with log_lines("remige.queue") as lines, log_fields("remige.queue") as fields:
        handler(signal.SIGINT, None)
    assert stopped == [True]
    assert lines == ["INFO Stop requested: finishing the current job."]
    assert fields == [{"event.name": "remige.x"}]


def test_signals_outside_the_main_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(number: int, handler: object) -> None:
        raise ValueError("signal only works in main thread")

    monkeypatch.setattr(signal, "signal", refuse)
    _on_stop_signals(lambda: None)  # no error: simply no handler


def test_queue_failed_retry_forget_flush(app: Application, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = run(app, capsys, "queue:failed")
    assert out.strip() == "No failed jobs."
    queue = app.resolve(Queue)
    for _ in range(3):
        queue.push(BrokenFailed())
    run(app, capsys, "queue:work", "--stop-when-empty")

    code, out = run(app, capsys, "queue:failed")
    assert code == 0
    assert out.count("BrokenFailed") == 3
    assert "RuntimeError: first error" in out
    assert "3 failed jobs. To retry them: remige queue:retry <id> (or: all)" in out

    code, out = run(app, capsys, "queue:retry", "1")
    assert out.strip() == "Put back on the queue: 1."
    code, out = run(app, capsys, "queue:retry", "one")
    assert code == 2 and out.startswith("Error: the ids are numbers") and "or 'all'" in out
    code, out = run(app, capsys, "queue:forget", "2")
    assert (code, out.strip()) == (0, "Deleted the failed job #2.")
    code, out = run(app, capsys, "queue:forget", "99")
    assert (code, out.strip()) == (1, "No failed job #99.")
    code, out = run(app, capsys, "queue:failed")
    assert "1 failed job." in out
    code, out = run(app, capsys, "queue:flush")
    assert out.strip() == "Deleted 1 failed job."
    run(app, capsys, "queue:work", "--stop-when-empty")  # the one put back on the queue fails again
    code, out = run(app, capsys, "queue:retry", "all")
    assert out.strip() == "Put back on the queue: 1."


def test_queue_failed_without_exception(app: Application, capsys: pytest.CaptureFixture[str]) -> None:
    from remige.modules.database import Connection

    with app.scope():
        db = app.resolve(Connection)
        for _ in range(2):
            db.table("failed_jobs").insert(
                {"queue": "default", "payload": "{}", "exception": "", "failed_at": 0}
            )
        db.commit()
    code, out = run(app, capsys, "queue:failed")
    assert "#1" in out and "?" in out and "2 failed jobs." in out
    code, out = run(app, capsys, "queue:flush")
    assert out.strip() == "Deleted 2 failed jobs."
