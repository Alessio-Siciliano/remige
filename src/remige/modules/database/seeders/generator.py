"""A seeder from the rows of tables that already exist: ``remige make:seeder Name --from-table t``.

The generated seeder holds the rows as Python code, inserted with ``db.insert(...)``:
it works on every database, and you read and edit it like any other file::

    class StatusesSeeder(Seeder):
        def __init__(self, db: Connection, schema: Schema) -> None:
            self.db = db
            self.schema = schema

        def run(self) -> None:
            self.db.insert(
                "statuses",
                [
                    {"id": 1, "name": "draft"},
                    {"id": 2, "name": "published"},
                ],
            )
            self.schema.sync_auto_increment("statuses")
"""

from __future__ import annotations

import datetime
import json
import math
import uuid
from decimal import Decimal
from typing import Any

from ..._generate import docstring
from ..connection import Connection
from ..schema.dialects import Dialect
from ..schema.inspection import TableInfo, dependency_order
from ..schema.reflect import read_tables


class SeederGenerator:
    """The code of a seeder with the rows of ``tables``, read from ``db``."""

    def __init__(self, db: Connection, source: Dialect, tables: list[str]) -> None:
        self.db = db
        self.source = source
        self.infos = read_tables(source, tables)
        self.imports: set[str] = set()

    def source_code(self, class_name: str) -> str:
        order = dependency_order(self.infos)
        body: list[str] = []
        counters: list[tuple[str, str]] = []
        for name in order:
            info = self.infos[name]
            rows = self.rows(info)
            body += [
                "self.db.insert(",
                f"    {_string(name)},",
                "    [",
                *[f"        {row}," for row in rows],
                "    ],",
                ")",
            ]
            for column in info.columns:
                if column.auto_increment:
                    counters.append((name, column.name))
        ids = [name for name, key in counters if key == "id"]
        if ids:
            # the ids are written by hand: on PostgreSQL the counter restarts after the highest one
            body.append(f"self.schema.sync_auto_increment({', '.join(_string(name) for name in ids)})")
        for name, key in counters:
            if key != "id":
                body.append(f"self.schema.sync_auto_increment({_string(name)}, column={_string(key)})")
        imports = sorted(self.imports)
        lines = [
            docstring(f"{class_name}: the rows of {', '.join(order)} (`remige make:seeder --from-table`)."),
            "",
            *imports,
            *([""] if imports else []),
            "from remige.modules.database import Connection, Schema, Seeder",
            "",
            "",
            f"class {class_name}(Seeder):",
            "    def __init__(self, db: Connection, schema: Schema) -> None:",
            "        self.db = db",
            "        self.schema = schema",
            "",
            "    def run(self) -> None:",
            *[f"        {line}" for line in body],
        ]
        return "\n".join(lines) + "\n"

    def rows(self, info: TableInfo) -> list[str]:
        """The rows of the table as Python dicts, one per line of code."""
        columns = info.stored_columns
        booleans = {name for name in columns if self.source.abstract_type(info.column(name))[0] == "boolean"}
        names = ", ".join(self.source.quote(name) for name in columns)
        order = (
            f" ORDER BY {', '.join(self.source.quote(name) for name in info.primary)}" if info.primary else ""
        )
        rows = self.db.fetch_all(f"SELECT {names} FROM {self.source.quote(info.name)}{order}")
        result = []
        for row in rows:
            items = []
            for name in columns:
                value = row[name]
                if name in booleans and isinstance(value, int) and not isinstance(value, bool):
                    value = bool(value)
                items.append(f"{_string(name)}: {self.value(value)}")
            result.append("{" + ", ".join(items) + "}")
        return result

    def value(self, value: Any) -> str:
        """A value read from the database as Python code; remembers the ``import`` lines it needs."""
        if value is None or isinstance(value, bool | int):
            return repr(value)
        if isinstance(value, float):
            return repr(value) if math.isfinite(value) else f'float("{value}")'
        if isinstance(value, str):
            return _string(value)
        if isinstance(value, Decimal):
            self.imports.add("from decimal import Decimal")
            return f'Decimal("{value}")'
        if isinstance(value, datetime.datetime | datetime.date | datetime.time | datetime.timedelta):
            self.imports.add("import datetime")
            if isinstance(value, datetime.datetime) and value.tzinfo is not None:
                value = value.astimezone(datetime.UTC)
            return repr(value).replace("datetime.UTC", "datetime.timezone.utc")
        if isinstance(value, bytes | bytearray | memoryview):
            return repr(bytes(value))
        if isinstance(value, uuid.UUID):
            self.imports.add("import uuid")
            return f'uuid.UUID("{value}")'
        if isinstance(value, dict):
            return (
                "{" + ", ".join(f"{self.value(key)}: {self.value(item)}" for key, item in value.items()) + "}"
            )
        if isinstance(value, list | tuple):
            return "[" + ", ".join(self.value(item) for item in value) + "]"
        return _string(str(value))  # e.g. IP addresses: the database accepts them as text


def _string(value: str) -> str:
    """A string as Python code, in double quotes."""
    return json.dumps(value, ensure_ascii=False)
