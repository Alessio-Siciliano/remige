"""``remige key:generate``: creates, rotates and replaces the application key in ``.env``."""

from __future__ import annotations

import os
import stat
from collections.abc import Callable
from pathlib import Path

import pytest

from remige import Application, Config
from remige.modules.security import SecurityProvider

Run = Callable[..., int]


@pytest.fixture
def run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Run:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("APP_KEY", raising=False)
    app = Application(providers=[SecurityProvider], config=Config({}))

    def run(*argv: str) -> int:
        return app.console.run(["key:generate", *argv])

    return run


def key(env: Path, name: str = "APP_KEY") -> str:
    for line in env.read_text().splitlines():
        if line.startswith(f"{name}="):
            return line.split("=", 1)[1]
    raise AssertionError(f"{name} is not there")


def test_creates_env(run: Run, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run() == 0
    assert capsys.readouterr().out == "Key created and saved in .env (APP_KEY).\n"
    assert len(key(tmp_path / ".env")) == 43


def test_adds_to_an_existing_env(run: Run, tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("APP_NAME=Shop")
    assert run() == 0
    assert (tmp_path / ".env").read_text().startswith("APP_NAME=Shop\nAPP_KEY=")


def test_fills_an_empty_line(run: Run, tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("APP_NAME=Shop\nAPP_KEY=\nMAIL_DRIVER=log\n")
    assert run() == 0
    lines = (tmp_path / ".env").read_text().splitlines()
    assert lines[0] == "APP_NAME=Shop" and lines[1].startswith("APP_KEY=") and lines[2] == "MAIL_DRIVER=log"
    assert len(lines[1]) == len("APP_KEY=") + 43


def test_does_not_replace_without_confirmation(
    run: Run, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / ".env").write_text("APP_KEY=old\n")
    assert run() == 1
    assert capsys.readouterr().out == (
        "Error: APP_KEY is already in .env: changing it invalidates the signed links and makes the "
        "encrypted data unreadable. Use --rotate to keep the old one valid for reading, or --force "
        "to replace it.\n"
    )
    assert (tmp_path / ".env").read_text() == "APP_KEY=old\n"


def test_force(run: Run, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / ".env").write_text("APP_KEY=old\n")
    assert run("--force") == 0
    assert capsys.readouterr().out.startswith("Key replaced in .env (APP_KEY)")
    assert key(tmp_path / ".env") != "old"
    assert "APP_PREVIOUS_KEYS" not in (tmp_path / ".env").read_text()


def test_rotate(run: Run, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / ".env").write_text("APP_KEY=first\n")
    assert run("--rotate") == 0
    assert capsys.readouterr().out == (
        "New key in APP_KEY; the old one is in APP_PREVIOUS_KEYS.\n"
        "Remove it from there when the links signed with the old one have expired.\n"
    )
    assert key(tmp_path / ".env", "APP_PREVIOUS_KEYS") == "first"
    second = key(tmp_path / ".env")
    assert run("--rotate") == 0
    assert key(tmp_path / ".env", "APP_PREVIOUS_KEYS") == f"{second},first"


@pytest.mark.parametrize(
    ("line", "old"),
    [
        ('APP_KEY="first-key"', "first-key"),
        ("APP_KEY='first-key'", "first-key"),
        ("APP_KEY=first-key # made on Monday", "first-key"),
    ],
)
def test_rotate_reads_the_old_key_as_config_does(run: Run, tmp_path: Path, line: str, old: str) -> None:
    # before, the quotes went into APP_PREVIOUS_KEYS with the key: the old tokens became unreadable
    (tmp_path / ".env").write_text(f'{line}\nAPP_PREVIOUS_KEYS="older-key"\n')
    assert run("--rotate") == 0
    assert Config.load(tmp_path / ".env", environ={}).get("APP_PREVIOUS_KEYS") == f"{old},older-key"


@pytest.mark.skipif(os.name == "nt", reason="Windows has no Unix permissions")
def test_the_env_it_creates_is_readable_only_by_its_owner(run: Run, tmp_path: Path) -> None:
    assert run() == 0
    assert stat.S_IMODE((tmp_path / ".env").stat().st_mode) == 0o600


def test_rotate_without_key(run: Run, capsys: pytest.CaptureFixture[str]) -> None:
    assert run("--rotate") == 1
    assert (
        capsys.readouterr().out == "Error: there's no APP_KEY in .env to rotate: run remige key:generate.\n"
    )


def test_show_does_not_touch_env(run: Run, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run("--show") == 0
    out = capsys.readouterr().out
    assert out.startswith("APP_KEY=") and len(out.strip()) == len("APP_KEY=") + 43
    assert not (tmp_path / ".env").exists()


def test_options_together(run: Run) -> None:
    assert run("--rotate", "--force") == 2


def test_environment_variable(
    run: Run, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("APP_KEY", "the-k-key-for-tests-0123456789-abcdef")
    assert run() == 0
    assert "Warning: the APP_KEY environment variable takes precedence over .env." in capsys.readouterr().out
