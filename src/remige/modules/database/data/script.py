"""Remige's SQL files: reading them, writing them, running them.

- :func:`split_statements` splits a file into statements, without being fooled by the ``;``
  inside strings, comments, ``$$ ... $$`` blocks (PostgreSQL) and
  ``BEGIN ... END`` triggers (SQLite);
- :func:`inline` writes the parameters of a query into the SQL, as literals;
- :class:`SqlRecorder` is a connection that records the queries instead of running them
  (``migrate --pretend``, ``db:export``);
- the ``-- remige: dialect=...`` header says which database a file is written for.
"""

from __future__ import annotations

import re
import textwrap
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from ....exceptions import DataTransferError
from ..connection import Connection, Params

if TYPE_CHECKING:
    from ..schema.dialects import Dialect

#: the first line of the files written by Remige: ``-- remige: dialect=postgresql``.
HEADER = "-- remige: dialect="

_HEADER = re.compile(r"^\s*--\s*remige:\s*dialect=(\S+)", re.MULTILINE)

#: the statements the file contains for whoever runs it by hand (``psql``, ``sqlite3``), but that
#: ``db:import`` skips: it handles the transaction and the foreign keys itself.
_SKIPPED = re.compile(
    r"^(BEGIN(\s+(DEFERRED|IMMEDIATE|EXCLUSIVE))?(\s+(TRANSACTION|WORK))?|START\s+TRANSACTION"
    r"|(COMMIT|END)(\s+(TRANSACTION|WORK))?|PRAGMA\s+foreign_keys\s*=\s*\w+)$",
    re.IGNORECASE,
)

#: the other statements that control the transaction: ``ROLLBACK`` in the middle, a ``SAVEPOINT``,
#: ``START TRANSACTION ISOLATION LEVEL ...``. Run, they would end the single transaction of
#: ``db:import`` (and what came before would stay); skipped, they would change what the file
#: means. So the file is refused.
_TRANSACTION = re.compile(
    r"^(BEGIN|START|COMMIT|END|ROLLBACK|ABORT|SAVEPOINT|RELEASE|PREPARE\s+TRANSACTION)\b", re.IGNORECASE
)

_TRIGGER = re.compile(r"^CREATE\s+(TEMP(ORARY)?\s+)?TRIGGER\b", re.IGNORECASE)


def header(dialect: str) -> str:
    """The line that says which database the file is for."""
    return f"{HEADER}{dialect}"


def comment(text: str) -> str:
    """``-- text``, an SQL comment on one line: a line break in ``text`` (a table name from
    someone else's database) would end the comment and turn the rest into SQL."""
    return "-- " + "".join(char if char.isprintable() else f"\\u{ord(char):04x}" for char in text)


def file_dialect(sql: str) -> str | None:
    """The database written in the header of the file, if any (looked for in the first lines)."""
    match = _HEADER.search("\n".join(sql.splitlines()[:5]))
    return match.group(1) if match else None


def split_statements(sql: str) -> list[str]:
    """The statements of the file, without the final ``;`` and without empty statements."""
    statements: list[str] = []
    start = 0
    position = 0
    length = len(sql)
    while position < length:
        char = sql[position]
        if char in "'\"`":
            position = _skip_quoted(sql, position, char)
            continue
        if char == "[" and _starts_identifier(sql, position):
            end = sql.find("]", position)
            position = length if end < 0 else end + 1
            continue
        if sql.startswith("--", position):
            end = sql.find("\n", position)
            position = length if end < 0 else end + 1
            continue
        if sql.startswith("/*", position):
            end = sql.find("*/", position + 2)
            position = length if end < 0 else end + 2
            continue
        if char == "$":
            tag = re.match(r"\$([A-Za-z_][A-Za-z0-9_]*)?\$", sql[position:])
            if tag and not _in_word(sql, position):
                end = sql.find(tag.group(), position + len(tag.group()))
                position = length if end < 0 else end + len(tag.group())
                continue
        if char == ";":
            current = sql[start:position]
            if not _inside_trigger(current):
                statements.append(current)
                start = position + 1
        position += 1
    statements.append(sql[start:])
    return [text for text in (_strip(statement) for statement in statements) if text]


def executable(statements: Sequence[str], source: str = "The file") -> list[str]:
    """The statements to run in ``db:import``: without ``BEGIN``/``COMMIT`` and ``PRAGMA foreign_keys``.

    Raises:
        DataTransferError: if a statement controls the transaction in another way (``ROLLBACK``,
            ``SAVEPOINT``, ...): the file runs in a single transaction, opened and closed by Remige.
    """
    kept: list[str] = []
    for statement in statements:
        code = _code(statement)
        if _SKIPPED.match(code):
            continue
        if _TRANSACTION.match(code):
            shown = " ".join(code.split())[:60]
            raise DataTransferError(
                f"{source}: {shown!r} can't be in a file to import: the file runs in a single "
                "transaction, which Remige opens and closes. Remove it (BEGIN and COMMIT are skipped)."
            )
        kept.append(statement)
    return kept


def inline(sql: str, params: Params, dialect: Dialect) -> str:
    """The SQL with the parameters in place of the placeholders (``?``, ``%s``, ``:name``, ``%(name)s``).

    It is for the files of ``migrate --pretend --output``: whoever runs them passes no parameters.
    """
    if not params:
        return sql
    if isinstance(params, dict):
        named: dict[str, Any] = params

        def replace_named(match: re.Match[str]) -> str:
            return dialect.literal(named[match.group(1) or match.group(2)])

        return _outside_strings(sql, r"%\((\w+)\)s|(?<![:\w]):(\w+)", replace_named)
    values = iter(params)
    return _outside_strings(sql, r"\?|%s", lambda _: dialect.literal(next(values)))


class SqlRecorder(Connection):
    """A connection that records the queries in :attr:`statements`: ``[(sql, params)]``.

    With ``target`` it also runs them there (in ``--pretend`` on SQLite: the in-memory copy of the
    schema); without, it touches no database and the reads give empty results.
    """

    def __init__(self, target: Connection | None = None, placeholder: str = "?") -> None:
        raw = target.raw if target is not None else None
        super().__init__(raw=raw, placeholder=placeholder)  # type: ignore[arg-type]
        self.target = target
        self.statements: list[tuple[str, Params]] = []

    @property
    def queries(self) -> list[str]:
        """The queries as text, with the parameters in a comment (for ``--pretend`` on the screen)."""
        return [f"{sql}  -- params: {params!r}" if params else sql for sql, params in self.statements]

    def execute(self, sql: str, params: Params = ()) -> Any:
        cursor = self.target.execute(sql, params) if self.target is not None else _EmptyCursor()
        self.statements.append((textwrap.dedent(sql).strip(), params))
        return cursor

    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        pass


class _EmptyCursor:
    description = None
    rowcount = 0

    def fetchall(self) -> list[Any]:
        return []

    def fetchone(self) -> None:
        return None


def _skip_quoted(sql: str, position: int, quote: str) -> int:
    """The position after the string (or the name) that starts at ``position``; ``''`` is a quote."""
    position += 1
    while position < len(sql):
        if sql[position] == quote:
            if sql.startswith(quote * 2, position):
                position += 2
                continue
            return position + 1
        position += 1
    return position


def _starts_identifier(sql: str, position: int) -> bool:
    """SQLite's ``[name]``, not PostgreSQL's ``ARRAY[...]`` or ``type[]``."""
    return position == 0 or not (sql[position - 1].isalnum() or sql[position - 1] in "_]")


def _in_word(sql: str, position: int) -> bool:
    """``$1`` or ``name$x`` don't open a ``$$`` block."""
    return position > 0 and (sql[position - 1].isalnum() or sql[position - 1] == "_")


def _inside_trigger(statement: str) -> bool:
    """``True`` if the ``;`` falls in the ``BEGIN ... END`` body of a trigger not yet closed."""
    code = _code(statement)
    if not _TRIGGER.match(code):
        return False
    words = re.findall(r"\b(BEGIN|END|CASE)\b", code, re.IGNORECASE)
    depth = 0
    for word in words:
        depth += 1 if word.upper() in ("BEGIN", "CASE") else -1
    return depth > 0


def _code(statement: str) -> str:
    """The statement without comments and strings, to recognize its keywords."""
    text = re.sub(r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"", "''", statement)
    text = re.sub(r"--[^\n]*|/\*.*?\*/", " ", text, flags=re.DOTALL)
    return text.strip()


def _strip(statement: str) -> str:
    """The statement without spaces and without the comment-only lines at the top."""
    lines = statement.strip().splitlines()
    while lines and (not lines[0].strip() or lines[0].strip().startswith("--")):
        lines.pop(0)
    return "\n".join(lines).strip()


def _outside_strings(sql: str, pattern: str, replace: Any) -> str:
    """Replaces ``pattern`` only outside the quoted strings."""
    parts = re.split(r"('(?:[^']|'')*')", sql)
    return "".join(part if index % 2 else re.sub(pattern, replace, part) for index, part in enumerate(parts))
