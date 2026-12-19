"""Every setting, in three places that must agree (#125).

- the code that reads it (``config.get_str("CACHE_TTL")``...);
- the tables of *Configuration → All settings* in the guide;
- the ``.env.example`` that ``remige new`` writes, which the guide also shows (``docs/hooks``).

A setting added to the code and forgotten in the guide or in the template makes these tests fail.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from remige.scaffold import create_project

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "src" / "remige"
DOCS = ROOT / "docs" / "src" / "content" / "docs"
CONFIGURATION = {
    "en": DOCS / "getting-started" / "configuration.md",
    "it": DOCS / "it" / "getting-started" / "configuration.md",
}

# Read by the remige command before the project is loaded: environment variables, not .env lines.
ENVIRONMENT_ONLY = frozenset({"REMIGE_APP"})

KEY = r"[A-Z][A-Z0-9]*_[A-Z0-9_]+"
# config.get("X"), config.get_int("X", 5), config.require("X")...; _setting(config, "X", ...)
READ = re.compile(rf'\bconfig\.\w+\(\s*"({KEY}|APP_\w+)"|_setting\(\s*config,\s*"({KEY})"')
# the SMTP settings, read as prefix + name: f"{prefix}HOST" with the prefix MAIL_
PREFIXED = re.compile(r'f"\{prefix\}([A-Z][A-Z0-9_]*)"')
LINE = re.compile(rf"^#? ?({KEY})=", re.MULTILINE)


def read_in_code() -> set[str]:
    keys: set[str] = set()
    for file in SOURCE.rglob("*.py"):
        text = file.read_text(encoding="utf-8")
        keys.update(next(group for group in found if group) for found in READ.findall(text))
        keys.update(f"MAIL_{name}" for name in PREFIXED.findall(text))
    return keys


def documented() -> set[str]:
    """The settings of the *All settings* tables, without the environment variables of the CLI."""
    text = CONFIGURATION["en"].read_text(encoding="utf-8")
    section = text[text.index("\n## All settings\n") :]
    section = section[: section.index("\n## ", 1)]
    keys: set[str] = set()
    for row in section.splitlines():
        if row.startswith("| `"):
            first_cell = row.split("|")[1]
            keys.update(re.findall(rf"`({KEY})`", first_cell))
    return keys - ENVIRONMENT_ONLY


def env_example(tmp_path: Path, *flags: str) -> str:
    project = tmp_path / "shop"
    create_project(project, "shop", sqlite="--sqlite" in flags, postgres="--postgres" in flags)
    return (project / ".env.example").read_text(encoding="utf-8")


def test_the_settings_are_found() -> None:
    assert len(read_in_code()) > 50
    assert {"APP_NAME", "DATABASE_URL", "MAIL_HOST", "MAIL_FROM", "CACHE_TABLE"} <= read_in_code()
    assert len(documented()) > 50


def test_every_setting_the_code_reads_is_documented() -> None:
    assert read_in_code() - ENVIRONMENT_ONLY == documented()


@pytest.mark.parametrize("flags", [(), ("--sqlite",), ("--postgres",)], ids=["plain", "sqlite", "postgres"])
def test_the_env_example_lists_every_setting(tmp_path: Path, flags: tuple[str, ...]) -> None:
    lines = LINE.findall(env_example(tmp_path, *flags))
    assert set(lines) == documented(), (
        "add the missing settings to src/remige/scaffold/stubs/env.example.stub"
    )
    twice = sorted({key for key in lines if lines.count(key) > 1} - {"DATABASE_URL"})
    assert not twice, f"settings listed twice: {twice}"


@pytest.mark.parametrize("language", sorted(CONFIGURATION))
def test_the_guide_shows_the_generated_env_example(language: str) -> None:
    """The page doesn't copy the file: the hook in docs/hooks puts it in place of this line."""
    assert "\n<!-- .env.example -->\n" in CONFIGURATION[language].read_text(encoding="utf-8")
