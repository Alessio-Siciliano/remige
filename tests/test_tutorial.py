"""Il tutorial (``docs/<lingua>/tutorial/``) costruisce un'app vera: qui la si ricompone e la si prova.

Il codice della newsletter sta solo nelle pagine. Due marcatori, invisibili sul sito, dicono
al test cosa farne:

- ``<!-- test: create the project -->`` prima del blocco ``bash`` con il comando ``remige new``:
  il test lo esegue davvero, in una cartella temporanea;
- ``<!-- test: file app/services/subscriptions.py -->`` prima di un blocco di codice: il blocco
  è quel file del progetto. Se lo stesso file compare più volte (cresce di pagina in pagina),
  vale l'ultima: per questo, quando una pagina mostra solo le righe nuove, il file completo
  segue in un riquadro chiuso, con il marcatore.

Poi lancia ``pytest`` nel progetto: i test della newsletter, scritti anche loro nelle pagine.
Ogni lingua si ricompone per conto suo, così anche i commenti tradotti restano codice valido.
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

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
LANGUAGES = ("en", "it")
FENCE = re.compile(r"^(?P<indent> *)```(?P<lang>[\w-]*)[^\n]*$")
CREATE = "<!-- test: create the project -->"
FILE = re.compile(r"<!-- test: file (?P<path>\S+) -->")


@dataclass
class Tutorial:
    """Quello che le pagine di una lingua dicono di fare, nell'ordine delle pagine."""

    language: str
    command: list[str] = field(default_factory=list)  # gli argomenti dopo `remige new`
    files: dict[str, str] = field(default_factory=dict)  # percorso → contenuto (l'ultimo vince)
    where: dict[str, str] = field(default_factory=dict)  # percorso → pagina:riga, per gli errori


#: le pagine nell'ordine del menu del sito, in mkdocs.yml: è l'ordine in cui le legge chi segue il tutorial
MENU = re.findall(r"\btutorial/[\w-]+\.md\b", (ROOT / "mkdocs.yml").read_text(encoding="utf-8"))


def tutorial_pages(language: str) -> list[Path]:
    return [DOCS / language / name for name in MENU]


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
            code = textwrap.dedent("\n".join(lines[start:index])) + "\n"
            where = f"{page.relative_to(DOCS)}:{start}"
            if marker == CREATE:
                commands = [shlex.split(line) for line in code.splitlines() if line.startswith("remige new ")]
                assert len(commands) == 1, f"{where}: serve un solo comando `remige new`"
                assert not tutorial.command, f"{where}: il progetto si crea una volta sola"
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
def test_tutte_le_pagine_sono_nel_menu(language: str) -> None:
    assert MENU, "il tutorial non è nel menu di mkdocs.yml"
    on_disk = sorted(
        page.relative_to(DOCS / language).as_posix() for page in (DOCS / language / "tutorial").glob("*.md")
    )
    assert on_disk == sorted(MENU)


def test_le_lingue_creano_lo_stesso_progetto() -> None:
    reference = TUTORIALS[LANGUAGES[0]]
    assert reference.command, "nessuna pagina crea il progetto (<!-- test: create the project -->)"
    for language in LANGUAGES[1:]:
        assert TUTORIALS[language].command == reference.command
        assert sorted(TUTORIALS[language].files) == sorted(reference.files)


@pytest.mark.parametrize("language", LANGUAGES)
def test_il_progetto_del_tutorial_funziona(language: str, tmp_path: Path) -> None:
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
    assert result.returncode == 0, f"i file dalle pagine:\n{files}\n\n{result.stdout}{result.stderr}"
    # ogni file di test scritto nelle pagine deve aver girato: un test non raccolto (un nome
    # sbagliato, un file fuori da tests/) passerebbe in silenzio
    for path in tutorial.files:
        if PurePosixPath(path).name.startswith("test_"):
            assert f"{path}::" in result.stdout and " PASSED" in result.stdout, (
                f"{path}: nessun test eseguito"
            )
