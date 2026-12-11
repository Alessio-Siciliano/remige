"""I file delle nuove migrazioni: da un modello (``make:migration``) o da tabelle che esistono già
(``schema:import``).

**Da un modello**: il :class:`MigrationCreator` sceglie lo *stub* dal nome:

- ``create_users_table`` (o ``crea_tabella_users``): ``migration.create.stub``, con
  ``schema.create("users")``;
- ``add_email_to_users_table`` (``..._from_...``, ``..._in_...``): ``migration.update.stub``,
  con ``schema.table("users")``;
- qualsiasi altro nome: ``migration.stub``, vuoto.

I modelli sono nella cartella ``stubs/`` qui accanto. Un progetto può usare i suoi: un file
con lo stesso nome nella cartella ``STUBS_PATH`` (default ``stubs``) ha la precedenza. Nei
modelli ``{{ name }}``, ``{{ class }}`` e ``{{ table }}`` diventano il nome della migrazione,
della classe e della tabella.

**Da tabelle che esistono già**: il :class:`MigrationGenerator` riceve ogni tabella come
:class:`Table` (vedi :func:`reflect`) e scrive il codice che la crea, con i metodi dello
schema builder::

    with self.schema.create("posts") as table:
        table.id()
        table.big_integer("user_id").references("users").cascade_on_delete()
        table.string("titolo", 120).index()
        table.timestamps()

Le tabelle sono in un ordine in cui ognuna viene dopo quelle che riferisce. Le chiavi
esterne di un riferimento circolare (``a`` → ``b`` → ``a``) si aggiungono alla fine, con
``schema.table(...)``. ``down()`` elimina le tabelle in ordine inverso.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from ....exceptions import MigrationError
from ..schema.column import Column, Expression, ForeignKey
from ..schema.table import Operation, Table, index_name

#: i parametri di ogni tipo, nell'ordine del metodo, con il loro default (omesso se uguale).
_PARAMS: dict[str, list[tuple[str, Any]]] = {
    "string": [("length", 255)],
    "char": [("length", 255)],
    "decimal": [("precision", 8), ("scale", 2)],
    "time": [("precision", None)],
    "datetime": [("precision", None)],
    "datetime_tz": [("precision", None)],
    "enum": [("values", None)],
    "custom": [("sql_type", None)],
}


class MigrationGenerator:
    """Il codice di una migrazione che crea ``tables`` (già in ordine di dipendenza)."""

    def __init__(self, tables: list[Table], comment: str = "") -> None:
        self.tables = tables
        self.comment = comment
        self.imports: set[str] = set()

    def source(self, class_name: str) -> str:
        created: set[str] = set()
        body: list[str] = []
        later: list[tuple[str, list[Operation]]] = []
        for table in self.tables:
            deferred = [
                operation
                for operation in table.operations
                if operation.kind == "foreign"
                and operation.foreign is not None
                and operation.foreign.on_table not in created | {table.name}
            ]
            body += self.create(table, deferred)
            if deferred:
                later.append((table.name, deferred))
            created.add(table.name)
        for name, operations in later:
            body += ["", f'with self.schema.table("{name}") as table:']
            body += ["    " + self.foreign(operation) for operation in operations]

        down: list[str] = []
        for name, operations in later:
            down += [f'with self.schema.table("{name}") as table:']
            down += [f"    table.drop_foreign({_py(self.foreign_name(name, o))})" for o in operations]
            down.append("")
        for table in reversed(self.tables):
            down += [f'with self.schema.table("{table.name}") as table:', "    table.drop_if_exists()", ""]

        imports = sorted(self.imports)
        header = [f'"""{self.comment or "Migrazione generata da remige schema:import."}"""', ""]
        header += [*imports, ""] if imports else []
        header += ["from remige.modules.database import Connection, Migration"]
        if "Expression(" in "\n".join(body):
            header[-1] = "from remige.modules.database import Connection, Expression, Migration"
        lines = [
            *header,
            "",
            "",
            f"class {class_name}(Migration):",
            "    def up(self, db: Connection) -> None:",
            *_indent(_strip_blank(body), 8),
            "",
            "    def down(self, db: Connection) -> None:",
            *_indent(_strip_blank(down), 8),
        ]
        return "\n".join(line.rstrip() for line in lines) + "\n"

    # -- una tabella ---------------------------------------------------------

    def create(self, table: Table, deferred: list[Operation]) -> list[str]:
        lines = ["", f'with self.schema.create("{table.name}") as table:']
        columns = table.columns
        handled: set[int] = {id(operation) for operation in deferred}
        attached = self._attachable(table, handled)
        position = 0
        while position < len(columns):
            column = columns[position]
            if _timestamps(columns, position, attached):
                lines.append("    table.timestamps()")
                position += 2
                continue
            lines.append("    " + self.column(column, attached.get(column.name, [])))
            position += 1
        handled |= {id(operation) for operations in attached.values() for operation in operations}
        for operation in table.operations:
            if operation.kind == "column" or id(operation) in handled:
                continue
            lines.append("    " + self.operation(table.name, operation))
        if table.table_comment is not None:
            lines.append(f"    table.comment({_py(table.table_comment)})")
        return lines

    def _attachable(self, table: Table, skip: set[int]) -> dict[str, list[Operation]]:
        """Indici e chiavi esterne su una colonna sola, con il nome automatico: si scrivono
        sulla colonna (``.unique()``, ``.references(...)``)."""
        attached: dict[str, list[Operation]] = {}
        for operation in table.operations:
            single = len(operation.columns) == 1 and isinstance(operation.columns[0], str)
            if id(operation) in skip or not single:
                continue
            column = operation.columns[0]
            if operation.kind in ("unique", "index"):
                plain = operation.where is None and operation.algorithm is None
                default = index_name(table.name, [column], operation.kind)
                kinds = [o.kind for o in attached.get(column, [])]
                if plain and operation.name in (None, default) and operation.kind not in kinds:
                    attached.setdefault(column, []).append(operation)
            elif operation.kind == "foreign" and operation.foreign is not None:
                key = operation.foreign
                taken = "foreign" in [o.kind for o in attached.get(column, [])]
                if key.name is None and len(key.on_columns) == 1 and not taken:
                    attached.setdefault(column, []).append(operation)
        return attached

    def column(self, column: Column, attached: list[Operation]) -> str:
        if column.auto_increment:
            if column.type == "big_increments" and column.name == "id":
                return "table.id()"
            return f"table.{column.type}({_py(column.name)})"
        args = [_py(column.name)]
        defaults = _PARAMS.get(column.type, [])
        values = [column.params.get(key) for key, _ in defaults]
        # i parametri si scrivono fino all'ultimo diverso dal default: string("nome"), string("sigla", 2)
        while values and values[-1] == defaults[len(values) - 1][1]:
            values.pop()
        args += [self.value(value) for value in values]
        method = column.type if column.type in _METHODS else None
        call = (
            f"table.{method}({', '.join(args)})"
            if method
            else f"table.column({_py(column.name)}, {_py(column.type)}{_kwargs(column.params)})"
        )
        if column.is_nullable:
            call += ".nullable()"
        if column.has_default:
            value = column.default_value
            if isinstance(value, Expression) and value.sql.upper() == "CURRENT_TIMESTAMP":
                call += ".use_current()"
            else:
                call += f".default({self.value(value)})"
        if column.generated is not None:
            expression, stored = column.generated
            call += f".{'stored_as' if stored else 'virtual_as'}({_py(expression)})"
        if column.collation_name:
            call += f".collation({_py(column.collation_name)})"
        if column.comment_text is not None:
            call += f".comment({_py(column.comment_text)})"
        for operation in attached:
            if operation.kind in ("unique", "index"):
                call += f".{operation.kind}()"
        for operation in attached:
            if operation.kind == "foreign" and operation.foreign is not None:
                key = operation.foreign
                on = key.on_columns[0]
                call += f".references({_py(key.on_table)}{'' if on == 'id' else ', ' + _py(on)})"
                call += _actions(key)
        return call

    def operation(self, table: str, operation: Operation) -> str:
        kind = operation.kind
        if kind == "primary":
            name = "" if operation.name is None else f", {_py(operation.name)}"
            return f"table.primary({_py(operation.columns)}{name})"
        if kind in ("unique", "index"):
            columns = operation.columns[0] if len(operation.columns) == 1 else operation.columns
            args = [self.value(columns)]
            default = (
                index_name(table, operation.columns, kind)
                if all(isinstance(c, str) for c in operation.columns)
                else None
            )
            if operation.name is not None and operation.name != default:
                args.append(f"name={_py(operation.name)}")
            if operation.where:
                args.append(f"where={_py(operation.where)}")
            if operation.algorithm:
                args.append(f"algorithm={_py(operation.algorithm)}")
            return f"table.{kind}({', '.join(args)})"
        if kind == "foreign":
            return self.foreign(operation)
        if kind == "fulltext":
            columns = operation.columns[0] if len(operation.columns) == 1 else operation.columns
            language = (
                "" if operation.expression in (None, "simple") else f", language={_py(operation.expression)}"
            )
            return f"table.fulltext({_py(columns)}, {_py(operation.name)}{language})"
        assert kind == "check" and operation.expression is not None
        name = "" if operation.name is None else f", {_py(operation.name)}"
        return f"table.check({_py(operation.expression)}{name})"

    def foreign(self, operation: Operation) -> str:
        key = operation.foreign
        assert key is not None
        columns = key.columns[0] if len(key.columns) == 1 else key.columns
        name = "" if key.name is None else f", {_py(key.name)}"
        on = key.on_columns[0] if len(key.on_columns) == 1 else key.on_columns
        target = "" if on == "id" else f", {_py(on)}"
        return f"table.foreign({_py(columns)}{name}).references({_py(key.on_table)}{target}){_actions(key)}"

    def foreign_name(self, table: str, operation: Operation) -> str:
        key = operation.foreign
        assert key is not None
        return key.name or index_name(table, key.columns, "foreign")

    def value(self, value: Any) -> str:
        """Un valore come codice Python; ricorda gli ``import`` che servono."""
        if isinstance(value, Decimal):
            self.imports.add("from decimal import Decimal")
            return f'Decimal("{value}")'
        if isinstance(value, Expression):
            return f"Expression({_py(value.sql)})"
        if isinstance(value, list):
            return "[" + ", ".join(self.value(item) for item in value) + "]"
        return _py(value)


#: i tipi che hanno un metodo con lo stesso nome nella :class:`Table`.
_METHODS = {
    "integer",
    "big_integer",
    "small_integer",
    "tiny_integer",
    "boolean",
    "string",
    "char",
    "text",
    "medium_text",
    "long_text",
    "decimal",
    "float",
    "date",
    "time",
    "datetime",
    "datetime_tz",
    "year",
    "json",
    "uuid",
    "binary",
    "ip_address",
    "mac_address",
    "enum",
    "custom",
}


def _timestamps(columns: list[Column], position: int, attached: dict[str, list[Operation]]) -> bool:
    """``created_at`` e ``updated_at`` come le crea ``table.timestamps()``."""
    pair = columns[position : position + 2]
    return (
        len(pair) == 2
        and [c.name for c in pair] == ["created_at", "updated_at"]
        and all(
            c.type == "datetime"
            and c.params.get("precision") is None
            and c.is_nullable
            and not c.has_default
            and c.comment_text is None
            and c.name not in attached
            for c in pair
        )
    )


def _actions(key: ForeignKey) -> str:
    shortcuts = {
        "cascade": ".cascade_on_delete()",
        "set null": ".null_on_delete()",
        "restrict": ".restrict_on_delete()",
    }
    sql = ""
    if key.delete_action:
        sql += shortcuts.get(key.delete_action, f".on_delete({_py(key.delete_action)})")
    if key.update_action:
        sql += f".on_update({_py(key.update_action)})"
    return sql


def _kwargs(params: dict[str, Any]) -> str:
    return "".join(f", {key}={_py(value)}" for key, value in params.items())


def _py(value: Any) -> str:
    """Un valore come codice Python, con le stringhe tra virgolette doppie (come ruff format)."""
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ", ".join(_py(item) for item in value) + "]"
    return repr(value)


def _indent(lines: list[str], spaces: int) -> list[str]:
    return [" " * spaces + line if line else "" for line in lines]


def _strip_blank(lines: list[str]) -> list[str]:
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    return lines or ["pass"]


_CREATE = re.compile(r"^(?:create_(?P<en>\w+?)_table|crea_tabella_(?P<it>\w+))$")
_UPDATE = re.compile(r"^\w+_(?:to|from|in)_(?P<table>\w+?)_table$")
_NAME = re.compile(r"^[a-z][a-z0-9_]*$")

#: i modelli inclusi in Remige.
STUBS = Path(__file__).parent / "stubs"


class MigrationCreator:
    """Crea i file delle migrazioni nella cartella ``path``.

    Args:
        path: la cartella delle migrazioni.
        stubs: la cartella dei modelli del progetto, che hanno la precedenza su quelli inclusi.
    """

    def __init__(self, path: Path, stubs: Path | None = None) -> None:
        self.path = path
        self.stubs = stubs

    def create(self, name: str, now: datetime | None = None) -> Path:
        """Crea ``<data>_<name>.py`` e restituisce il percorso."""
        return self.write(name, self.content(name), now)

    def write(self, name: str, content: str, now: datetime | None = None) -> Path:
        """Scrive ``<data>_<name>.py`` con ``content`` (lo usa anche ``schema:import``)."""
        if not _NAME.match(name):
            raise MigrationError(
                f"Nome '{name}' non valido: usa lettere minuscole, cifre e '_' (es. create_users_table)."
            )
        stamp = (now or datetime.now()).strftime("%Y_%m_%d_%H%M%S")
        file = self.path / f"{stamp}_{name}.py"
        if file.exists():
            raise MigrationError(f"La migrazione '{file}' esiste già.")
        self.path.mkdir(parents=True, exist_ok=True)
        file.write_text(content, encoding="utf-8")
        return file

    @staticmethod
    def class_name(name: str) -> str:
        """``create_users_table`` → ``CreateUsersTable``."""
        return "".join(part.capitalize() for part in name.split("_") if part)

    def content(self, name: str) -> str:
        """Il contenuto del file: il modello scelto dal nome, con i segnaposto sostituiti."""
        table = ""
        stub = "migration.stub"
        if match := _CREATE.match(name):
            stub, table = "migration.create.stub", match["en"] or match["it"]
        elif match := _UPDATE.match(name):
            stub, table = "migration.update.stub", match["table"]
        values = {
            "name": name,
            "class": self.class_name(name),
            "table": table,
        }
        return re.sub(
            r"\{\{\s*(\w+)\s*\}\}", lambda m: values[m[1]], self.stub(stub).read_text(encoding="utf-8")
        )

    def stub(self, name: str) -> Path:
        """Il modello ``name``: quello del progetto, se c'è, altrimenti quello incluso."""
        if self.stubs is not None and (self.stubs / name).is_file():
            return self.stubs / name
        return STUBS / name
