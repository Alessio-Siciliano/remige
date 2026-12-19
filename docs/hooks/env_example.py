"""MkDocs hook: the complete ``.env.example`` in the Configuration page, taken from Remige.

The page has the line ``<!-- .env.example -->``; this hook puts in its place the file that
``remige new shop`` writes, rendered from ``src/remige/scaffold/stubs/env.example.stub``. The
stub is the only copy to keep up to date: the guide and new projects always show the same
settings (``tests/test_settings.py`` checks that they are all the documented ones).
"""

from __future__ import annotations

from typing import Any

from remige.scaffold import STUBS, _render, _values

MARKER = "<!-- .env.example -->"


def env_example(name: str = "shop") -> str:
    """The ``.env.example`` of a project created with ``remige new <name>``."""
    values = _values(name, sqlite=False, postgres=False, fastapi=False)
    return _render((STUBS / "env.example.stub").read_text(encoding="utf-8"), values)


def on_page_markdown(markdown: str, **_: Any) -> str:
    if MARKER not in markdown:
        return markdown
    return markdown.replace(MARKER, f'```ini title=".env.example"\n{env_example().rstrip()}\n```')
