"""The code examples in the documentation (``docs/<language>/``) are real code.

- every ``python`` block must be valid Python syntax;
- a block preceded by ``<!-- test: run -->`` is a complete program: it is run, and must
  finish without errors;
- with ``<!-- test: run and compare -->`` its output must be the ``text`` block that
  follows it;
- the languages have the same pages, with the same code blocks: a half-translated page, or
  an example changed in only one language, makes the test fail.
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
import textwrap
from dataclasses import dataclass
from pathlib import Path

import pytest

DOCS = Path(__file__).resolve().parent.parent / "docs"
LANGUAGES = ("en", "it")
FENCE = re.compile(r"^(?P<indent> *)```(?P<lang>[\w-]*)[^\n]*$")
MARKER = re.compile(r"<!-- test: (run(?: and compare)?) -->")


@dataclass
class Block:
    page: Path
    line: int
    lang: str
    code: str
    marker: str | None  # "run", "run and compare" or None

    @property
    def name(self) -> str:
        return f"{self.page.relative_to(DOCS)}:{self.line}"


def blocks(page: Path) -> list[Block]:
    """The page's code blocks, with the marker that precedes them, if any."""
    lines = page.read_text(encoding="utf-8").splitlines()
    found: list[Block] = []
    marker: str | None = None
    index = 0
    while index < len(lines):
        opening = FENCE.match(lines[index])
        if opening is None:
            text = lines[index].strip()
            if text:
                found_marker = MARKER.fullmatch(text)
                marker = found_marker.group(1) if found_marker else None
            index += 1
            continue
        indent = opening.group("indent")
        start = index + 1
        index = start
        while index < len(lines) and lines[index].rstrip() != f"{indent}```":
            index += 1
        code = textwrap.dedent("\n".join(lines[start:index]))
        found.append(Block(page, start, opening.group("lang"), code, marker))
        marker = None
        index += 1
    return found


def pages(language: str) -> list[Path]:
    return sorted((DOCS / language).rglob("*.md"))


ALL_BLOCKS = [block for language in LANGUAGES for page in pages(language) for block in blocks(page)]
PYTHON = [block for block in ALL_BLOCKS if block.lang == "python"]
RUNNABLE = [block for block in PYTHON if block.marker]


def test_there_are_examples() -> None:
    assert len(PYTHON) > 100
    assert len(RUNNABLE) >= 2 * len(LANGUAGES)


@pytest.mark.parametrize("block", PYTHON, ids=lambda block: block.name)
def test_the_code_is_valid_python(block: Block) -> None:
    try:
        ast.parse(block.code)
    except SyntaxError as exc:
        pytest.fail(f"{block.name}: {exc.msg} (line {exc.lineno} of the block)")


@pytest.mark.parametrize("block", RUNNABLE, ids=lambda block: block.name)
def test_complete_examples_work(block: Block, tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, "-c", block.code],
        cwd=tmp_path,  # the example's files and database stay in the temporary folder
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, f"{block.name}\n{result.stderr}"
    if block.marker == "run and compare":
        expected = next(
            (b for b in ALL_BLOCKS if b.page == block.page and b.line > block.line and b.lang == "text"),
            None,
        )
        assert expected is not None, f"{block.name}: the text block with the output is missing"
        assert result.stdout.strip() == expected.code.strip()


def test_the_languages_have_the_same_pages() -> None:
    names = {lang: {page.relative_to(DOCS / lang) for page in pages(lang)} for lang in LANGUAGES}
    for language in LANGUAGES[1:]:
        assert names[language] == names[LANGUAGES[0]], (
            f"different pages between {LANGUAGES[0]} and {language}"
        )


@pytest.mark.parametrize("page", pages(LANGUAGES[0]), ids=lambda page: str(page.relative_to(DOCS)))
def test_translations_have_the_same_examples(page: Path) -> None:
    def shape(path: Path) -> list[tuple[str, str | None]]:
        return [(block.lang, block.marker) for block in blocks(path)]

    reference = shape(page)
    for language in LANGUAGES[1:]:
        translated = DOCS / language / page.relative_to(DOCS / LANGUAGES[0])
        if translated.exists():  # if it is missing, test_the_languages_have_the_same_pages says so
            assert shape(translated) == reference, f"{translated}: blocks differ from {page}"
