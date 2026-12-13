"""Le note di una release su GitHub, prese dalla sezione del CHANGELOG di quella versione.

    python .github/scripts/release_notes.py v0.1.0a6 > note.md

Il tag (con o senza la "v") deve avere la sua sezione ``## [0.1.0a6] - data`` nel
CHANGELOG.md, e la sezione non può essere vuota: altrimenti lo script esce con un errore e il
rilascio si ferma prima di pubblicare su PyPI.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

CHANGELOG = Path(__file__).resolve().parents[2] / "CHANGELOG.md"
REPOSITORY = "https://github.com/Alessio-Siciliano/remige"
HEADING = re.compile(r"^## \[(?P<version>[^\]]+)\]")


class ReleaseNotesError(Exception):
    """Il CHANGELOG non ha una sezione (non vuota) per la versione chiesta."""


def release_notes(changelog: str, tag: str) -> str:
    """Il testo della sezione di ``tag`` nel CHANGELOG, senza il titolo, più il link al file."""
    version = tag.removeprefix("v")
    lines: list[str] | None = None
    for line in changelog.splitlines():
        heading = HEADING.match(line)
        if heading:
            if lines is not None:  # inizia la sezione successiva: quella cercata è finita
                break
            if heading["version"] == version:
                lines = []
        elif lines is not None:
            lines.append(line)
    if lines is None:
        raise ReleaseNotesError(f"nel CHANGELOG manca la sezione ## [{version}]")
    body = "\n".join(lines).strip()
    if not body:
        raise ReleaseNotesError(f"nel CHANGELOG la sezione ## [{version}] è vuota")
    return f"{body}\n\n**CHANGELOG completo**: {REPOSITORY}/blob/v{version}/CHANGELOG.md\n"


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("uso: release_notes.py <tag>", file=sys.stderr)
        return 2
    try:
        print(release_notes(CHANGELOG.read_text(encoding="utf-8"), argv[0]), end="")
    except ReleaseNotesError as exc:
        print(f"errore: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
