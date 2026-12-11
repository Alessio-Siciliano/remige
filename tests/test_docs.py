"""Gli esempi di codice della documentazione (``docs/<lingua>/``) sono codice vero.

- ogni blocco ``python`` deve essere sintassi Python valida;
- un blocco preceduto da ``<!-- test: esegui -->`` è un programma completo: viene eseguito,
  e deve terminare senza errori;
- con ``<!-- test: esegui e confronta -->`` il suo output deve essere quello del blocco
  ``text`` che lo segue;
- le lingue hanno le stesse pagine, con gli stessi blocchi di codice: una pagina tradotta a
  metà, o un esempio cambiato in una lingua sola, fa fallire il test.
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
MARKER = re.compile(r"<!-- test: (esegui(?: e confronta)?) -->")


@dataclass
class Block:
    page: Path
    line: int
    lang: str
    code: str
    marker: str | None  # "esegui", "esegui e confronta" o None

    @property
    def name(self) -> str:
        return f"{self.page.relative_to(DOCS)}:{self.line}"


def blocks(page: Path) -> list[Block]:
    """I blocchi di codice della pagina, con l'eventuale marcatore che li precede."""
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


def test_ci_sono_gli_esempi() -> None:
    assert len(PYTHON) > 100
    assert len(RUNNABLE) >= 2 * len(LANGUAGES)


@pytest.mark.parametrize("block", PYTHON, ids=lambda block: block.name)
def test_il_codice_e_python_valido(block: Block) -> None:
    try:
        ast.parse(block.code)
    except SyntaxError as exc:
        pytest.fail(f"{block.name}: {exc.msg} (riga {exc.lineno} del blocco)")


@pytest.mark.parametrize("block", RUNNABLE, ids=lambda block: block.name)
def test_gli_esempi_completi_funzionano(block: Block, tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, "-c", block.code],
        cwd=tmp_path,  # file e database dell'esempio restano nella cartella temporanea
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, f"{block.name}\n{result.stderr}"
    if block.marker == "esegui e confronta":
        expected = next(
            (b for b in ALL_BLOCKS if b.page == block.page and b.line > block.line and b.lang == "text"),
            None,
        )
        assert expected is not None, f"{block.name}: manca il blocco text con l'output"
        assert result.stdout.strip() == expected.code.strip()


def test_le_lingue_hanno_le_stesse_pagine() -> None:
    names = {lang: {page.relative_to(DOCS / lang) for page in pages(lang)} for lang in LANGUAGES}
    for language in LANGUAGES[1:]:
        assert names[language] == names[LANGUAGES[0]], f"pagine diverse tra {LANGUAGES[0]} e {language}"


@pytest.mark.parametrize("page", pages(LANGUAGES[0]), ids=lambda page: str(page.relative_to(DOCS)))
def test_le_traduzioni_hanno_gli_stessi_esempi(page: Path) -> None:
    def shape(path: Path) -> list[tuple[str, str | None]]:
        return [(block.lang, block.marker) for block in blocks(path)]

    reference = shape(page)
    for language in LANGUAGES[1:]:
        translated = DOCS / language / page.relative_to(DOCS / LANGUAGES[0])
        if translated.exists():  # se manca, lo dice test_le_lingue_hanno_le_stesse_pagine
            assert shape(translated) == reference, f"{translated}: blocchi diversi da {page}"
