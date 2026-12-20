"""The tutorial (``docs/<language>/tutorial/``) builds a real app: here it is put back together and tried out.

The newsletter code lives only in the pages. Two markers, invisible on the site, tell the
test what to do with it:

- ``<!-- test: create the project -->`` before the ``bash`` block with the ``remige new``
  command: the test really runs it, in a temporary folder;
- ``<!-- test: file app/services/subscriptions.py -->`` before a code block: the block is that
  file of the project. If the same file shows up more than once (it grows from page to page),
  the last one wins: that's why, when a page shows only the new lines, the full file follows
  in a collapsed box, with the marker.

Then it runs ``pytest`` in the project: the newsletter tests, also written in the pages.
Each language is put together on its own, so the translated comments must be valid code too.
"""

from __future__ import annotations

import re
import shlex
import subprocess
import sys
import textwrap
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import pytest

import remige

ROOT = Path(__file__).resolve().parent.parent
VERSION_PLACEHOLDER = re.compile(r"\{\{\s*remige_version\s*\}\}")
DOCS = ROOT / "docs" / "src" / "content" / "docs"
LANGUAGES = ("en", "it")
FENCE = re.compile(r"^(?P<indent> *)```(?P<lang>[\w-]*)[^\n]*$")
CREATE = "<!-- test: create the project -->"
FILE = re.compile(r"<!-- test: file (?P<path>\S+) -->")


@dataclass
class Tutorial:
    """What the pages of one language say to do, in the order of the pages."""

    language: str
    command: list[str] = field(default_factory=list)  # the arguments after `remige new`
    files: dict[str, str] = field(default_factory=dict)  # path → content (the last one wins)
    where: dict[str, str] = field(default_factory=dict)  # path → page:line, for the errors


#: the pages in the order of the site menu (docs/src/navigation.ts)
MENU = [
    "tutorial/index.md" if slug == "tutorial" else f"{slug}.md"
    for slug in re.findall(
        r"slug:\s*'(tutorial(?:/[\w-]+)?)'",
        (ROOT / "docs" / "src" / "navigation.ts").read_text(encoding="utf-8"),
    )
]


def language_root(language: str) -> Path:
    return DOCS if language == "en" else DOCS / language


def tutorial_pages(language: str) -> list[Path]:
    return [language_root(language) / name for name in MENU]


def read(language: str) -> Tutorial:
    tutorial = Tutorial(language)
    for page in tutorial_pages(language):
        lines = page.read_text(encoding="utf-8").splitlines()
        marker: str | None = None
        index = 0
        while index < len(lines):
            opening = FENCE.match(lines[index])
            if opening is None:
                text = lines[index].strip()
                if text:
                    marker = text if text == CREATE or FILE.fullmatch(text) else None
                index += 1
                continue
            indent, start = opening.group("indent"), index + 1
            index = start
            while index < len(lines) and lines[index].rstrip() != f"{indent}```":
                index += 1
            code = (
                VERSION_PLACEHOLDER.sub(remige.__version__, textwrap.dedent("\n".join(lines[start:index])))
                + "\n"
            )
            where = f"{page.relative_to(DOCS)}:{start}"
            if marker == CREATE:
                commands = [shlex.split(line) for line in code.splitlines() if line.startswith("remige new ")]
                assert len(commands) == 1, f"{where}: there must be exactly one `remige new` command"
                assert not tutorial.command, f"{where}: the project is created only once"
                tutorial.command = commands[0][2:]
            elif marker is not None:
                path = FILE.fullmatch(marker)["path"]  # type: ignore[index]
                relative = PurePosixPath(path)
                assert not relative.is_absolute() and ".." not in relative.parts, f"{where}: {path}"
                tutorial.files[path] = code
                tutorial.where[path] = where
            marker = None
            index += 1
    return tutorial


TUTORIALS = {language: read(language) for language in LANGUAGES}


@pytest.mark.parametrize("language", LANGUAGES)
def test_every_page_is_in_the_menu(language: str) -> None:
    assert MENU, "the tutorial is not in the menu of docs/src/navigation.ts"
    root = language_root(language)
    on_disk = sorted(page.relative_to(root).as_posix() for page in (root / "tutorial").glob("*.md"))
    assert on_disk == sorted(MENU)


def test_the_languages_create_the_same_project() -> None:
    reference = TUTORIALS[LANGUAGES[0]]
    assert reference.command, "no page creates the project (<!-- test: create the project -->)"
    for language in LANGUAGES[1:]:
        assert TUTORIALS[language].command == reference.command
        assert sorted(TUTORIALS[language].files) == sorted(reference.files)


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_tutorial_project_works(language: str, tmp_path: Path) -> None:
    tutorial = TUTORIALS[language]
    created = subprocess.run(
        [sys.executable, "-m", "remige", "new", *tutorial.command],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert created.returncode == 0, created.stderr
    project = tmp_path / tutorial.command[0]
    for path, code in tutorial.files.items():
        target = project / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(code, encoding="utf-8")

    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-v", "-p", "no:cacheprovider"],
        cwd=project,
        capture_output=True,
        text=True,
        timeout=300,
    )
    files = "\n".join(f"  {path}  ({where})" for path, where in tutorial.where.items())
    assert result.returncode == 0, f"the files from the pages:\n{files}\n\n{result.stdout}{result.stderr}"
    # every test file written in the pages must have run: a test that isn't collected (a wrong
    # name, a file outside tests/) would pass silently
    for path in tutorial.files:
        if PurePosixPath(path).name.startswith("test_"):
            assert f"{path}::" in result.stdout and " PASSED" in result.stdout, f"{path}: no test was run"
