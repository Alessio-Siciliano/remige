"""Reading the SQL that SQLite keeps in ``sqlite_master``, to rebuild tables.

SQLite can't change the type of a column, or add or remove primary and foreign
keys: the table must be created again. To lose nothing (``CHECK`` constraints, collations,
generated columns, ``WITHOUT ROWID``, ...) the definition isn't rebuilt from the
``PRAGMA`` statements, which show only part of it: it starts from the original text of the
``CREATE TABLE`` and changes only the pieces involved: a column definition,
a constraint. Here are the tokenizer and the functions that split that text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ......exceptions import MigrationError

_TOKEN = re.compile(
    r"""
    (?P<space>\s+|--[^\n]*|/\*.*?(?:\*/|$))
  | (?P<blob>[xX]'[0-9a-fA-F]*')
  | (?P<string>'(?:[^']|'')*')
  | (?P<quoted>"(?:[^"]|"")*"|`(?:[^`]|``)*`|\[[^\]]*\])
  | (?P<word>[A-Za-z_\x80-\U0010ffff][A-Za-z0-9_$\x80-\U0010ffff]*)
  | (?P<number>(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?|0[xX][0-9a-fA-F]+)
  | (?P<punct>.)
    """,
    re.VERBOSE | re.DOTALL,
)


@dataclass
class Token:
    kind: str
    text: str
    #: the position in the original text, to cut out its pieces as they're written.
    start: int
    end: int

    @property
    def upper(self) -> str:
        return self.text.upper() if self.kind == "word" else ""

    @property
    def identifier(self) -> str | None:
        """The name, without quotes, if the token is a name (``users``, ``"users"``, ``[users]``)."""
        if self.kind == "word":
            return self.text
        if self.kind == "quoted":
            quote = self.text[0]
            inner = self.text[1:-1]
            return inner if quote == "[" else inner.replace(quote * 2, quote)
        if self.kind == "string":  # SQLite also accepts 'name' where it expects a name
            return self.text[1:-1].replace("''", "'")
        return None


def tokenize(sql: str) -> list[Token]:
    """The tokens of the SQL, without spaces and comments."""
    tokens: list[Token] = []
    for match in _TOKEN.finditer(sql):
        kind = match.lastgroup
        assert kind is not None
        if kind != "space":
            tokens.append(Token(kind, match.group(), match.start(), match.end()))
    return tokens


def span(sql: str, tokens: list[Token]) -> str:
    """The original text from the first to the last token, spaces and comments included."""
    return sql[tokens[0].start : tokens[-1].end]


def same_name(a: str | None, b: str) -> bool:
    """Names in SQLite are case-insensitive."""
    return a is not None and a.lower() == b.lower()


@dataclass
class TableSql:
    """A ``CREATE TABLE`` split into column definitions and table constraints."""

    sql: str
    items: list[list[Token]]
    #: what follows the closing parenthesis, e.g. ``WITHOUT ROWID`` or ``STRICT``.
    options: list[Token] = field(default_factory=list)


_TABLE_CONSTRAINTS = {"CONSTRAINT", "PRIMARY", "UNIQUE", "CHECK", "FOREIGN"}


def is_column(item: list[Token]) -> bool:
    return item[0].upper not in _TABLE_CONSTRAINTS


def parse_table(sql: str) -> TableSql:
    """Split a ``CREATE TABLE ... ( ... ) options`` into its parts."""
    tokens = tokenize(sql)
    start = next(i for i, token in enumerate(tokens) if token.text == "(")
    depth = 0
    items: list[list[Token]] = [[]]
    for index in range(start + 1, len(tokens)):
        token = tokens[index]
        if token.text == "(":
            depth += 1
        elif token.text == ")":
            if depth == 0:
                return TableSql(sql, [item for item in items if item], tokens[index + 1 :])
            depth -= 1
        elif token.text == "," and depth == 0:
            items.append([])
            continue
        items[-1].append(token)
    raise MigrationError(f"Can't read the table definition: {sql}")


@dataclass
class Clause:
    """A constraint in a column definition, e.g. ``NOT NULL`` o ``REFERENCES teams (id)``."""

    keyword: str
    tokens: list[Token]

    @property
    def name(self) -> str | None:
        """The name given with ``CONSTRAINT name``, if any."""
        return self.tokens[1].identifier if self.tokens[0].upper == "CONSTRAINT" else None


#: the words that open a column constraint (``NOT`` only if followed by ``NULL``).
_CLAUSE_START = {
    "CONSTRAINT",
    "PRIMARY",
    "UNIQUE",
    "CHECK",
    "DEFAULT",
    "COLLATE",
    "REFERENCES",
    "GENERATED",
    "AS",
    "NULL",
    "NOT",
}


def split_column(item: list[Token]) -> tuple[str, list[Token], list[Clause]]:
    """A column definition: ``(name, type, constraints)``."""
    name = item[0].identifier
    assert name is not None
    position = 1
    kind: list[Token] = []
    while position < len(item) and not _starts_clause(item, position):
        position = _take(item, position, kind)
    clauses: list[Clause] = []
    pending: list[Token] = []
    while position < len(item):
        token = item[position]
        keyword = token.upper
        if keyword == "CONSTRAINT":
            pending = [token, item[position + 1]]
            position += 2
            continue
        tokens = pending
        pending = []
        if keyword == "NOT":  # NOT NULL
            tokens = [*tokens, token, item[position + 1]]
            position += 2
        elif keyword == "DEFAULT":
            tokens = [*tokens, token]
            position += 1
            if item[position].text in ("+", "-"):
                tokens.append(item[position])
                position += 1
            position = _take(item, position, tokens)
        elif keyword in ("GENERATED", "AS"):
            while item[position].upper != "AS":  # GENERATED ALWAYS
                tokens.append(item[position])
                position += 1
            tokens.append(item[position])
            position = _take(item, position + 1, tokens)
            if position < len(item) and item[position].upper in ("STORED", "VIRTUAL"):
                tokens.append(item[position])
                position += 1
        else:
            tokens = [*tokens, token]
            position += 1
        while position < len(item) and not _starts_clause(item, position):
            position = _take(item, position, tokens)
        clauses.append(Clause("NOT NULL" if keyword == "NOT" else keyword, tokens))
    return name, kind, clauses


def _starts_clause(item: list[Token], position: int) -> bool:
    keyword = item[position].upper
    if item[position - 1].upper == "SET":  # ON DELETE SET NULL / SET DEFAULT: part of REFERENCES
        return False
    if keyword == "NOT":
        return position + 1 < len(item) and item[position + 1].upper == "NULL"
    return keyword in _CLAUSE_START


def _take(item: list[Token], position: int, into: list[Token]) -> int:
    """Add the token at ``position`` to ``into`` (a whole group if it's a parenthesis)."""
    depth = 0
    while True:
        token = item[position]
        into.append(token)
        position += 1
        if token.text == "(":
            depth += 1
        elif token.text == ")":
            depth -= 1
        if depth == 0:
            return position


def mentions(tokens: list[Token], column: str) -> bool:
    """``True`` if the name ``column`` is among the tokens (for constraints and indexes that use it)."""
    return any(same_name(token.identifier, column) for token in tokens if token.kind != "string")


def foreign_columns(item: list[Token]) -> list[str]:
    """The columns (lowercase) of a ``FOREIGN KEY (a, b) REFERENCES ...`` table constraint."""
    return _column_list(item, next(i for i, token in enumerate(item) if token.upper == "FOREIGN"))


def primary_columns(item: list[Token]) -> list[str]:
    """The columns (lowercase) of a ``PRIMARY KEY (a, b)`` table constraint."""
    return _column_list(item, next(i for i, token in enumerate(item) if token.upper == "PRIMARY"))


def _column_list(item: list[Token], after: int) -> list[str]:
    """The names in the first parenthesis after ``after``: the first of each item (``a ASC`` -> ``a``)."""
    start = next(i for i in range(after, len(item)) if item[i].text == "(")
    end = next(i for i in range(start, len(item)) if item[i].text == ")")
    names: list[str] = []
    expecting = True
    for token in item[start + 1 : end]:
        if token.text == ",":
            expecting = True
        elif expecting:
            names.append(str(token.identifier).lower())
            expecting = False
    return names


def constraint_name(item: list[Token]) -> str | None:
    return item[1].identifier if item[0].upper == "CONSTRAINT" else None


def table_constraint(item: list[Token]) -> str:
    """The kind of a table constraint: ``PRIMARY``, ``UNIQUE``, ``CHECK`` or ``FOREIGN``."""
    return item[2].upper if item[0].upper == "CONSTRAINT" else item[0].upper


def rename_index(sql: str, new: str) -> str:
    """The ``CREATE INDEX`` of ``sql`` with the index name changed to ``new``."""
    tokens = tokenize(sql)
    position = next(i for i, token in enumerate(tokens) if token.upper == "INDEX") + 1
    if tokens[position].upper == "IF":  # IF NOT EXISTS
        position += 3
    if position + 1 < len(tokens) and tokens[position + 1].text == ".":  # schema.name
        position += 2
    token = tokens[position]
    return sql[: token.start] + '"' + new.replace('"', '""') + '"' + sql[token.end :]


def index_columns(sql: str) -> list[Token]:
    """The tokens of a ``CREATE INDEX`` after ``ON table``: columns and the optional ``WHERE``."""
    tokens = tokenize(sql)
    position = next(i for i, token in enumerate(tokens) if token.upper == "ON")
    position = next(i for i in range(position, len(tokens)) if tokens[i].text == "(")
    return tokens[position:]
