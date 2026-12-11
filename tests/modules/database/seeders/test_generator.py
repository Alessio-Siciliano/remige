"""Il SeederGenerator: un seeder con le righe di tabelle che esistono già."""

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

from remige.modules.database import Connection, Params, SeederGenerator
from remige.modules.database.schema import Schema

from .conftest import Progetto


@pytest.fixture
def db() -> Iterator[Connection]:
    connessione = Connection(sqlite3.connect(":memory:", autocommit=False))
    yield connessione
    connessione.close()


def generatore(db: Connection, *tabelle: str) -> SeederGenerator:
    return SeederGenerator(db, Schema(db, "sqlite").dialect, list(tabelle))


def test_le_righe_come_codice(db: Connection) -> None:
    db.execute(
        "CREATE TABLE stati (id INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT, attivo BOOLEAN, "
        "peso REAL, dati BLOB, doppio INTEGER GENERATED ALWAYS AS (id * 2) VIRTUAL)"
    )
    db.execute(
        "INSERT INTO stati (id, nome, attivo, peso, dati) "
        "VALUES (?, ?, ?, ?, ?), (?, ?, ?, ?, ?), (?, ?, ?, ?, ?)",
        (
            *(2, 'Il "1°" è', 1, 1.5, b"\xff"),
            *(1, "bozza", 0, float("inf"), None),
            *(3, None, None, float("-inf"), b"x"),
        ),
    )
    prima = db.fetch_all("SELECT * FROM stati ORDER BY id")
    codice = generatore(db, "stati").source_code("StatiSeeder")
    assert codice == textwrap.dedent('''\
        """StatiSeeder: le righe di stati (`remige make:seeder --from-table`)."""

        from remige.modules.database import Connection, Schema, Seeder


        class StatiSeeder(Seeder):
            def __init__(self, db: Connection, schema: Schema) -> None:
                self.db = db
                self.schema = schema

            def run(self) -> None:
                self.db.insert(
                    "stati",
                    [
                        {"id": 1, "nome": "bozza", "attivo": False, "peso": float("inf"), "dati": None},
                        {"id": 2, "nome": "Il \\"1°\\" è", "attivo": True, "peso": 1.5, "dati": b'\\xff'},
                        {"id": 3, "nome": None, "attivo": None, "peso": float("-inf"), "dati": b'x'},
                    ],
                )
                self.schema.sync_auto_increment("stati")
        ''')
    # il seeder rimette le stesse righe
    db.execute("DELETE FROM stati")
    esegui(codice, "StatiSeeder", db, Schema(db, "sqlite"))
    assert db.fetch_all("SELECT * FROM stati ORDER BY id") == prima


def esegui(codice: str, classe: str, *argomenti: Any) -> None:
    """Esegue il seeder generato con le dipendenze date."""
    modulo: dict[str, Any] = {}
    exec(compile(codice, "seeder.py", "exec"), modulo)  # noqa: S102
    modulo[classe](*argomenti).run()


def test_ordine_di_dipendenza_e_contatori(db: Connection) -> None:
    db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT)")
    db.execute(
        "CREATE TABLE posts (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER REFERENCES users (id))"
    )
    db.execute("CREATE TABLE voci (codice INTEGER PRIMARY KEY AUTOINCREMENT, testo TEXT)")
    db.execute("CREATE TABLE tag (nome TEXT PRIMARY KEY)")
    db.execute("CREATE TABLE note (testo TEXT)")  # senza chiave primaria: nell'ordine di lettura
    db.execute("INSERT INTO users (id, nome) VALUES (1, 'Ada')")
    db.execute("INSERT INTO posts (id, user_id) VALUES (1, 1)")
    db.execute("INSERT INTO voci (codice, testo) VALUES (7, 'sette')")
    db.execute("INSERT INTO tag (nome) VALUES ('b'), ('a')")
    db.execute("INSERT INTO note (testo) VALUES ('z'), ('y')")

    codice = generatore(db, "posts", "voci", "tag", "note", "users").source_code("TuttoSeeder")
    assert codice.startswith(
        '"""TuttoSeeder: le righe di note, tag, users, voci, posts (`remige make:seeder --from-table`)."""\n'
    )
    corpo = codice[codice.index("    def run(self) -> None:\n") :]
    assert corpo.index('"users"') < corpo.index('"posts"')
    assert '{"nome": "a"},\n                {"nome": "b"},' in corpo  # in ordine di chiave primaria
    assert '{"testo": "z"},\n                {"testo": "y"},' in corpo
    assert corpo.endswith(
        '        self.schema.sync_auto_increment("users", "posts")\n'
        '        self.schema.sync_auto_increment("voci", column="codice")\n'
    )


def test_senza_contatori_niente_sync(db: Connection) -> None:
    db.execute("CREATE TABLE voci (codice INTEGER PRIMARY KEY AUTOINCREMENT)")
    db.execute("CREATE TABLE tag (nome TEXT PRIMARY KEY)")
    assert "sync_auto_increment" not in generatore(db, "tag").source_code("TagSeeder")
    codice = generatore(db, "voci").source_code("VociSeeder")
    assert codice.endswith('        self.schema.sync_auto_increment("voci", column="codice")\n')
    assert 'sync_auto_increment("voci")' not in codice


class ConnessioneTipizzata(Connection):
    """Una connessione che restituisce valori Python come i driver di PostgreSQL."""

    def __init__(self, raw: Any, tipi: dict[str, Callable[[Any], Any]]) -> None:
        super().__init__(raw)
        self.tipi = tipi

    def fetch_all(self, sql: str, params: Params = (), *, into: Any = None) -> Any:
        righe = super().fetch_all(sql, params)
        if not sql.startswith('SELECT "'):
            return righe
        return [{k: self.tipi.get(k, lambda v: v)(v) for k, v in riga.items()} for riga in righe]


def test_gli_import_che_servono_e_il_seeder_funziona(progetto: Progetto) -> None:
    roma = datetime.timezone(datetime.timedelta(hours=1))
    tipi: dict[str, Callable[[Any], Any]] = {
        "prezzo": Decimal,
        "quando": lambda v: datetime.datetime(2026, 1, 2, 13, 4, 5, tzinfo=roma),
        "codice": lambda v: uuid.UUID(int=v),
        "attivo": bool,
    }
    with progetto.app.scope():
        db = progetto.app.resolve(Connection)
        db.execute(
            "CREATE TABLE prodotti (id INTEGER PRIMARY KEY, prezzo TEXT, quando TEXT, codice INTEGER, "
            "attivo BOOLEAN)"
        )
        db.execute("INSERT INTO prodotti VALUES (1, '9.90', 'x', 255, 1)")
        db.commit()
        tipizzata = ConnessioneTipizzata(db.raw, tipi)
        codice = SeederGenerator(tipizzata, Schema(db, "sqlite").dialect, ["prodotti"]).source_code(
            "ProdottiSeeder"
        )
        db.execute("DELETE FROM prodotti")
        db.commit()
    assert '"""\n\nfrom decimal import Decimal\nimport datetime\nimport uuid\n\nfrom remige' in codice
    assert (
        '{"id": 1, "prezzo": Decimal("9.90"), '
        '"quando": datetime.datetime(2026, 1, 2, 12, 4, 5, tzinfo=datetime.timezone.utc), '
        '"codice": uuid.UUID("00000000-0000-0000-0000-0000000000ff"), "attivo": True}'
    ) in codice

    # il file è un seeder valido: db.insert riceve i valori originali
    progetto.scrivi("prodotti_seeder.py", codice)
    inseriti: list[tuple[str, list[dict[str, Any]]]] = []
    sincronizzati: list[tuple[str, ...]] = []

    class Db:
        def insert(self, tabella: str, righe: list[dict[str, Any]]) -> None:
            inseriti.append((tabella, righe))

    class Contatori:
        def sync_auto_increment(self, *tabelle: str) -> None:
            sincronizzati.append(tabelle)

    with progetto.app.scope():
        classe = progetto.runner().seeders()["ProdottiSeeder"]
    classe(Db(), Contatori()).run()  # type: ignore[call-arg]
    assert inseriti == [
        (
            "prodotti",
            [
                {
                    "id": 1,
                    "prezzo": Decimal("9.90"),
                    "quando": datetime.datetime(2026, 1, 2, 13, 4, 5, tzinfo=roma),
                    "codice": uuid.UUID(int=255),
                    "attivo": True,
                }
            ],
        )
    ]
    assert sincronizzati == [("prodotti",)]


@pytest.mark.parametrize(
    ("valore", "atteso", "importa"),
    [
        (None, "None", None),
        (True, "True", None),
        (42, "42", None),
        (0.25, "0.25", None),
        (math.nan, 'float("nan")', None),
        ('l\'"ok" è\n', '"l\'\\"ok\\" è\\n"', None),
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
def test_value(db: Connection, valore: Any, atteso: str, importa: str | None) -> None:
    db.execute("CREATE TABLE t (x TEXT)")
    generato = generatore(db, "t")
    codice = generato.value(valore)
    assert codice == atteso
    assert generato.imports == ({importa} if importa else set())
    ricostruito = eval(codice, {"datetime": datetime, "Decimal": Decimal, "uuid": uuid})  # noqa: S307
    if isinstance(valore, float) and math.isnan(valore):
        assert math.isnan(ricostruito)
    elif isinstance(valore, bytearray | memoryview):
        assert ricostruito == bytes(valore)
    elif isinstance(valore, tuple):
        assert ricostruito == list(valore)
    elif isinstance(valore, ipaddress.IPv4Address):
        assert ricostruito == str(valore)
    else:
        assert ricostruito == valore
