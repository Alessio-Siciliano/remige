"""The SeederGenerator: a seeder with the rows of tables that already exist."""

from __future__ import annotations

import datetime
import ipaddress
import math
import sqlite3
import textwrap
import uuid
from collections.abc import Callable, Iterator
from decimal import Decimal
from typing import Any

import pytest

from remige.modules.database import Connection
from remige.modules.database.connection import Params
from remige.modules.database.schema import Schema
from remige.modules.database.seeders.generator import SeederGenerator

from .conftest import Project


@pytest.fixture
def db() -> Iterator[Connection]:
    connection = Connection(sqlite3.connect(":memory:", autocommit=False))
    yield connection
    connection.close()


def generator(db: Connection, *tables: str) -> SeederGenerator:
    return SeederGenerator(db, Schema(db, "sqlite").dialect, list(tables))


def test_a_table_name_is_never_code(db: Connection, tmp_path: Any) -> None:
    spy = tmp_path / "pwned"
    name = f'a""" + __import__("pathlib").Path({str(spy)!r}).touch() + """b'
    db.execute(f"CREATE TABLE {Schema(db, 'sqlite').dialect.quote(name)} (id INTEGER PRIMARY KEY)")
    code = generator(db, name).source_code("EvilSeeder")
    module: dict[str, Any] = {}
    exec(compile(code, "evil_seeder.py", "exec"), module)  # noqa: S102 - what db:seed does
    assert not spy.exists()
    assert module["__doc__"] == f"EvilSeeder: the rows of {name} (`remige make:seeder --from-table`)."


def test_the_rows_as_code(db: Connection) -> None:
    db.execute(
        "CREATE TABLE statuses (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, active BOOLEAN, "
        "weight REAL, data BLOB, double INTEGER GENERATED ALWAYS AS (id * 2) VIRTUAL)"
    )
    db.execute(
        "INSERT INTO statuses (id, name, active, weight, data) "
        "VALUES (?, ?, ?, ?, ?), (?, ?, ?, ?, ?), (?, ?, ?, ?, ?)",
        (
            *(2, 'A "1st" ñ', 1, 1.5, b"\xff"),
            *(1, "draft", 0, float("inf"), None),
            *(3, None, None, float("-inf"), b"x"),
        ),
    )
    before = db.fetch_all("SELECT * FROM statuses ORDER BY id")
    code = generator(db, "statuses").source_code("StatusesSeeder")
    assert code == textwrap.dedent('''\
        """StatusesSeeder: the rows of statuses (`remige make:seeder --from-table`)."""

        from remige.modules.database import Connection, Schema, Seeder


        class StatusesSeeder(Seeder):
            def __init__(self, db: Connection, schema: Schema) -> None:
                self.db = db
                self.schema = schema

            def run(self) -> None:
                self.db.insert(
                    "statuses",
                    [
                        {"id": 1, "name": "draft", "active": False, "weight": float("inf"), "data": None},
                        {"id": 2, "name": "A \\"1st\\" ñ", "active": True, "weight": 1.5, "data": b'\\xff'},
                        {"id": 3, "name": None, "active": None, "weight": float("-inf"), "data": b'x'},
                    ],
                )
                self.schema.sync_auto_increment("statuses")
        ''')
    # the seeder puts back the same rows
    db.execute("DELETE FROM statuses")
    run(code, "StatusesSeeder", db, Schema(db, "sqlite"))
    assert db.fetch_all("SELECT * FROM statuses ORDER BY id") == before


def run(code: str, class_name: str, *arguments: Any) -> None:
    """Runs the generated seeder with the given dependencies."""
    module: dict[str, Any] = {}
    exec(compile(code, "seeder.py", "exec"), module)  # noqa: S102
    module[class_name](*arguments).run()


def test_dependency_order_and_counters(db: Connection) -> None:
    db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT)")
    db.execute(
        "CREATE TABLE posts (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER REFERENCES users (id))"
    )
    db.execute("CREATE TABLE items (code INTEGER PRIMARY KEY AUTOINCREMENT, body TEXT)")
    db.execute("CREATE TABLE tag (name TEXT PRIMARY KEY)")
    db.execute("CREATE TABLE notes (body TEXT)")  # no primary key: in reading order
    db.execute("INSERT INTO users (id, name) VALUES (1, 'Ada')")
    db.execute("INSERT INTO posts (id, user_id) VALUES (1, 1)")
    db.execute("INSERT INTO items (code, body) VALUES (7, 'seven')")
    db.execute("INSERT INTO tag (name) VALUES ('b'), ('a')")
    db.execute("INSERT INTO notes (body) VALUES ('z'), ('y')")

    code = generator(db, "posts", "items", "tag", "notes", "users").source_code("AllSeeder")
    assert code.startswith(
        '"""AllSeeder: the rows of items, notes, tag, users, posts (`remige make:seeder --from-table`)."""\n'
    )
    body = code[code.index("    def run(self) -> None:\n") :]
    assert body.index('"users"') < body.index('"posts"')
    assert '{"name": "a"},\n                {"name": "b"},' in body  # in primary key order
    assert '{"body": "z"},\n                {"body": "y"},' in body
    assert body.endswith(
        '        self.schema.sync_auto_increment("users", "posts")\n'
        '        self.schema.sync_auto_increment("items", column="code")\n'
    )


def test_without_counters_no_sync(db: Connection) -> None:
    db.execute("CREATE TABLE items (code INTEGER PRIMARY KEY AUTOINCREMENT)")
    db.execute("CREATE TABLE tag (name TEXT PRIMARY KEY)")
    assert "sync_auto_increment" not in generator(db, "tag").source_code("TagSeeder")
    code = generator(db, "items").source_code("ItemsSeeder")
    assert code.endswith('        self.schema.sync_auto_increment("items", column="code")\n')
    assert 'sync_auto_increment("items")' not in code


class TypedConnection(Connection):
    """A connection that returns Python values like the PostgreSQL drivers."""

    def __init__(self, raw: Any, types: dict[str, Callable[[Any], Any]]) -> None:
        super().__init__(raw)
        self.types = types

    def fetch_all(self, sql: str, params: Params = (), *, into: Any = None) -> Any:
        rows = super().fetch_all(sql, params)
        if not sql.startswith('SELECT "'):
            return rows
        return [{k: self.types.get(k, lambda v: v)(v) for k, v in row.items()} for row in rows]


def test_the_needed_imports_and_the_seeder_works(project: Project) -> None:
    rome = datetime.timezone(datetime.timedelta(hours=1))
    types: dict[str, Callable[[Any], Any]] = {
        "price": Decimal,
        "moment": lambda v: datetime.datetime(2026, 1, 2, 13, 4, 5, tzinfo=rome),
        "code": lambda v: uuid.UUID(int=v),
        "active": bool,
    }
    with project.app.scope():
        db = project.app.resolve(Connection)
        db.execute(
            "CREATE TABLE products (id INTEGER PRIMARY KEY, price TEXT, moment TEXT, code INTEGER, "
            "active BOOLEAN)"
        )
        db.execute("INSERT INTO products VALUES (1, '9.90', 'x', 255, 1)")
        db.commit()
        typed = TypedConnection(db.raw, types)
        code = SeederGenerator(typed, Schema(db, "sqlite").dialect, ["products"]).source_code(
            "ProductsSeeder"
        )
        db.execute("DELETE FROM products")
        db.commit()
    assert '"""\n\nfrom decimal import Decimal\nimport datetime\nimport uuid\n\nfrom remige' in code
    assert (
        '{"id": 1, "price": Decimal("9.90"), '
        '"moment": datetime.datetime(2026, 1, 2, 12, 4, 5, tzinfo=datetime.timezone.utc), '
        '"code": uuid.UUID("00000000-0000-0000-0000-0000000000ff"), "active": True}'
    ) in code

    # the file is a valid seeder: db.insert gets the original values
    project.write("products_seeder.py", code)
    inserted: list[tuple[str, list[dict[str, Any]]]] = []
    synced: list[tuple[str, ...]] = []

    class Db:
        def insert(self, table: str, rows: list[dict[str, Any]]) -> None:
            inserted.append((table, rows))

    class Counters:
        def sync_auto_increment(self, *tables: str) -> None:
            synced.append(tables)

    with project.app.scope():
        seeder_class = project.runner().seeders()["ProductsSeeder"]
    seeder_class(Db(), Counters()).run()  # type: ignore[call-arg]
    assert inserted == [
        (
            "products",
            [
                {
                    "id": 1,
                    "price": Decimal("9.90"),
                    "moment": datetime.datetime(2026, 1, 2, 13, 4, 5, tzinfo=rome),
                    "code": uuid.UUID(int=255),
                    "active": True,
                }
            ],
        )
    ]
    assert synced == [("products",)]


@pytest.mark.parametrize(
    ("value", "expected", "imports"),
    [
        (None, "None", None),
        (True, "True", None),
        (42, "42", None),
        (0.25, "0.25", None),
        (math.nan, 'float("nan")', None),
        ('it\'s "ok" café\n', '"it\'s \\"ok\\" café\\n"', None),
        (Decimal("-1.50"), 'Decimal("-1.50")', "from decimal import Decimal"),
        (datetime.datetime(2026, 1, 2, 3, 4), "datetime.datetime(2026, 1, 2, 3, 4)", "import datetime"),
        (
            datetime.datetime(2026, 1, 2, 3, 4, tzinfo=datetime.UTC),
            "datetime.datetime(2026, 1, 2, 3, 4, tzinfo=datetime.timezone.utc)",
            "import datetime",
        ),
        (datetime.date(2026, 1, 2), "datetime.date(2026, 1, 2)", "import datetime"),
        (datetime.time(3, 4, 5), "datetime.time(3, 4, 5)", "import datetime"),
        (datetime.timedelta(days=1, seconds=5), "datetime.timedelta(days=1, seconds=5)", "import datetime"),
        (b"\x01", "b'\\x01'", None),
        (bytearray(b"ab"), "b'ab'", None),
        (memoryview(b"cd"), "b'cd'", None),
        (uuid.UUID(int=1), 'uuid.UUID("00000000-0000-0000-0000-000000000001")', "import uuid"),
        ({"a": [1, {"b": None}], "c": True}, '{"a": [1, {"b": None}], "c": True}', None),
        ((1, "x"), '[1, "x"]', None),
        (ipaddress.ip_address("10.0.0.1"), '"10.0.0.1"', None),
    ],
)
def test_value(db: Connection, value: Any, expected: str, imports: str | None) -> None:
    db.execute("CREATE TABLE t (x TEXT)")
    generated = generator(db, "t")
    code = generated.value(value)
    assert code == expected
    assert generated.imports == ({imports} if imports else set())
    rebuilt = eval(code, {"datetime": datetime, "Decimal": Decimal, "uuid": uuid})  # noqa: S307
    if isinstance(value, float) and math.isnan(value):
        assert math.isnan(rebuilt)
    elif isinstance(value, bytearray | memoryview):
        assert rebuilt == bytes(value)
    elif isinstance(value, tuple):
        assert rebuilt == list(value)
    elif isinstance(value, ipaddress.IPv4Address):
        assert rebuilt == str(value)
    else:
        assert rebuilt == value
