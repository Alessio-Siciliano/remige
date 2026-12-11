"""I file SQL di Remige: leggerli, scriverli, eseguirli.

- :func:`split_statements` divide un file in istruzioni, senza farsi ingannare dai ``;``
  dentro stringhe, commenti, blocchi ``$$ ... $$`` (PostgreSQL) e trigger
  ``BEGIN ... END`` (SQLite);
- :func:`inline` scrive i parametri di una query dentro l'SQL, come letterali;
- :class:`SqlRecorder` è una connessione che registra le query invece di eseguirle
  (``migrate --pretend``, ``db:export``);
- l'intestazione ``-- remige: dialect=...`` dice per quale database è scritto un file.
"""

from __future__ import annotations

import re
import textwrap
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from ..connection import Connection, Params

if TYPE_CHECKING:
    from ..schema.dialects import Dialect

#: la prima riga dei file scritti da Remige: ``-- remige: dialect=postgresql``.
HEADER = "-- remige: dialect="

_HEADER = re.compile(r"^\s*--\s*remige:\s*dialect=(\S+)", re.MULTILINE)

#: le istruzioni che il file contiene per chi lo esegue a mano (``psql``, ``sqlite3``), ma che
#: ``db:import`` salta: la transazione e le chiavi esterne le gestisce lui.
_SKIPPED = re.compile(
    r"^(BEGIN(\s+TRANSACTION)?|START\s+TRANSACTION|COMMIT|END(\s+TRANSACTION)?|PRAGMA\s+foreign_keys\s*=\s*\w+)$",
    re.IGNORECASE,
)

_TRIGGER = re.compile(r"^CREATE\s+(TEMP(ORARY)?\s+)?TRIGGER\b", re.IGNORECASE)


def header(dialect: str) -> str:
    """La riga che dice per quale database è il file."""
    return f"{HEADER}{dialect}"


def file_dialect(sql: str) -> str | None:
    """Il database scritto nell'intestazione del file, se c'è (cercato nelle prime righe)."""
    match = _HEADER.search("\n".join(sql.splitlines()[:5]))
    return match.group(1) if match else None


def split_statements(sql: str) -> list[str]:
    """Le istruzioni del file, senza il ``;`` finale e senza istruzioni vuote."""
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


def executable(statements: Sequence[str]) -> list[str]:
    """Le istruzioni da eseguire in ``db:import``: senza ``BEGIN``/``COMMIT`` e ``PRAGMA foreign_keys``."""
    return [statement for statement in statements if not _SKIPPED.match(_code(statement))]


def inline(sql: str, params: Params, dialect: Dialect) -> str:
    """L'SQL con i parametri al posto dei segnaposto (``?``, ``%s``, ``:nome``, ``%(nome)s``).

    Serve per i file di ``migrate --pretend --output``: chi li esegue non passa parametri.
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
    """Una connessione che registra le query in :attr:`statements`: ``[(sql, parametri)]``.

    Con ``target`` le esegue anche lì (in ``--pretend`` su SQLite: la copia in memoria dello
    schema); senza, non tocca nessun database e le letture danno risultati vuoti.
    """

    def __init__(self, target: Connection | None = None, placeholder: str = "?") -> None:
        raw = target.raw if target is not None else None
        super().__init__(raw=raw, placeholder=placeholder)  # type: ignore[arg-type]
        self.target = target
        self.statements: list[tuple[str, Params]] = []

    @property
    def queries(self) -> list[str]:
        """Le query come testo, con i parametri in un commento (per ``--pretend`` a schermo)."""
        return [f"{sql}  -- parametri: {params!r}" if params else sql for sql, params in self.statements]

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
    """La posizione dopo la stringa (o il nome) che inizia in ``position``; ``''`` è un apice."""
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
    """``[nome]`` di SQLite, non ``ARRAY[...]`` né ``tipo[]`` di PostgreSQL."""
    return position == 0 or not (sql[position - 1].isalnum() or sql[position - 1] in "_]")


def _in_word(sql: str, position: int) -> bool:
    """``$1`` o ``nome$x`` non aprono un blocco ``$$``."""
    return position > 0 and (sql[position - 1].isalnum() or sql[position - 1] == "_")


def _inside_trigger(statement: str) -> bool:
    """``True`` se il ``;`` cade nel corpo ``BEGIN ... END`` di un trigger non ancora chiuso."""
    code = _code(statement)
    if not _TRIGGER.match(code):
        return False
    words = re.findall(r"\b(BEGIN|END|CASE)\b", code, re.IGNORECASE)
    depth = 0
    for word in words:
        depth += 1 if word.upper() in ("BEGIN", "CASE") else -1
    return depth > 0


def _code(statement: str) -> str:
    """L'istruzione senza commenti e stringhe, per riconoscerne le parole chiave."""
    text = re.sub(r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"", "''", statement)
    text = re.sub(r"--[^\n]*|/\*.*?\*/", " ", text, flags=re.DOTALL)
    return text.strip()


def _strip(statement: str) -> str:
    """L'istruzione senza spazi e senza le righe di solo commento in testa."""
    lines = statement.strip().splitlines()
    while lines and (not lines[0].strip() or lines[0].strip().startswith("--")):
        lines.pop(0)
    return "\n".join(lines).strip()


def _outside_strings(sql: str, pattern: str, replace: Any) -> str:
    """Sostituisce ``pattern`` solo fuori dalle stringhe tra apici."""
    parts = re.split(r"('(?:[^']|'')*')", sql)
    return "".join(part if index % 2 else re.sub(pattern, replace, part) for index, part in enumerate(parts))
