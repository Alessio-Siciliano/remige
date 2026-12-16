"""The notes of a GitHub release, taken from that version's section of the CHANGELOG.

    python .github/scripts/release_notes.py v0.1.0a6 > notes.md

The tag (with or without the "v") must have its own ``## [0.1.0a6] - date`` section in
CHANGELOG.md, and the section can't be empty: otherwise the script exits with an error and
the release stops before publishing to PyPI.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

CHANGELOG = Path(__file__).resolve().parents[2] / "CHANGELOG.md"
REPOSITORY = "https://github.com/Alessio-Siciliano/remige"
HEADING = re.compile(r"^## \[(?P<version>[^\]]+)\]")


class ReleaseNotesError(Exception):
    """The CHANGELOG has no (non-empty) section for the requested version."""


def release_notes(changelog: str, tag: str) -> str:
    """The text of ``tag``'s section in the CHANGELOG, without its heading, plus a link to the file."""
    version = tag.removeprefix("v")
    lines: list[str] | None = None
    for line in changelog.splitlines():
        heading = HEADING.match(line)
        if heading:
            if lines is not None:  # the next section starts: the one we want is over
                break
            if heading["version"] == version:
                lines = []
        elif lines is not None:
            lines.append(line)
    if lines is None:
        raise ReleaseNotesError(
            f"the CHANGELOG has no ## [{version}] section: add one before tagging the release"
        )
    body = "\n".join(lines).strip()
    if not body:
        raise ReleaseNotesError(
            f"the ## [{version}] section of the CHANGELOG is empty: write what changed in it"
        )
    return f"{body}\n\n**Full CHANGELOG**: {REPOSITORY}/blob/v{version}/CHANGELOG.md\n"


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: release_notes.py <tag>", file=sys.stderr)
        return 2
    try:
        print(release_notes(CHANGELOG.read_text(encoding="utf-8"), argv[0]), end="")
    except ReleaseNotesError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
