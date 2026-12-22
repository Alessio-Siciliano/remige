"""The notes of the GitHub releases, taken from the CHANGELOG (``.github/scripts/release_notes.py``)."""

from __future__ import annotations

import importlib.util
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / ".github" / "scripts" / "release_notes.py"


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("release_notes", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


release_notes = _script()

CHANGELOG = """\
# Changelog

## [Unreleased]

- work in progress

## [0.2.0] - 2027-01-10

### Added
- something new ([#12](https://github.com/Alessio-Siciliano/remige/issues/12))

### Fixed
- a bug

## [0.1.0] - 2026-12-01

- the first version

## [0.0.1] - 2026-11-01
"""


def test_takes_only_the_section_of_the_tag_version() -> None:
    assert release_notes.release_notes(CHANGELOG, "v0.2.0") == (
        "### Added\n"
        "- something new ([#12](https://github.com/Alessio-Siciliano/remige/issues/12))\n"
        "\n"
        "### Fixed\n"
        "- a bug\n"
        "\n"
        "**Full CHANGELOG**: "
        "https://github.com/Alessio-Siciliano/remige/blob/v0.2.0/CHANGELOG.md\n"
    )


def test_tag_without_v_and_last_section() -> None:
    assert release_notes.release_notes(CHANGELOG, "0.1.0").startswith("- the first version\n\n")


@pytest.mark.parametrize(
    ("tag", "error"),
    [
        ("v9.9.9", "has no ## [9.9.9] section"),
        ("v0.0.1", "the ## [0.0.1] section of the CHANGELOG is empty"),
        ("v0.2", "has no ## [0.2] section"),  # no prefix matching
    ],
)
def test_without_notes_the_release_stops(tag: str, error: str) -> None:
    with pytest.raises(release_notes.ReleaseNotesError, match=error.replace("[", r"\[")):
        release_notes.release_notes(CHANGELOG, tag)


def test_the_real_changelog_has_notes_for_the_current_version() -> None:
    from remige import __version__

    notes = release_notes.release_notes(
        release_notes.CHANGELOG.read_text(encoding="utf-8"), f"v{__version__}"
    )
    body = notes.split("**Full CHANGELOG**")[0].strip()
    assert body, "the current version's section in the CHANGELOG is empty"


def test_every_issue_in_the_changelog_is_a_full_link() -> None:
    # inside a file GitHub doesn't turn #12 into a link (CONTRIBUTING.md)
    changelog = release_notes.CHANGELOG.read_text(encoding="utf-8")
    numbers = re.findall(r"#(\d+)", changelog)
    links = re.findall(rf"\[#(\d+)\]\({release_notes.REPOSITORY}/issues/\1\)", changelog)
    assert numbers, "the CHANGELOG mentions no issue"
    assert numbers == links, "write #12 as [#12](https://github.com/Alessio-Siciliano/remige/issues/12)"


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, check=False)


def test_from_the_command_line() -> None:
    from remige import __version__

    ok = _run(f"v{__version__}")
    assert (ok.returncode, ok.stderr) == (0, "")
    assert ok.stdout.endswith(f"/blob/v{__version__}/CHANGELOG.md\n")

    missing = _run("v9.9.9")
    assert (missing.returncode, missing.stdout) == (1, "")
    assert missing.stderr == (
        "error: the CHANGELOG has no ## [9.9.9] section: add one before tagging the release\n"
    )

    no_tag = _run()
    assert (no_tag.returncode, no_tag.stderr) == (2, "usage: release_notes.py <tag>\n")
