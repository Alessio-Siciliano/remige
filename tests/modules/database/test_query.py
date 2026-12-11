"""Il query builder: SQL costruito in Python, valori sempre come parametri.

Gira su SQLite; l'SQL per PostgreSQL (segnaposto ``%s``) è controllato con ``to_sql()``.
Su un PostgreSQL vero: ``tests/integration``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from remige.modules.database import AsyncConnection, Connection, Database, Expression, Page, Query

UTENTI: list[dict[str, Any]] = [
    {"name": "Ada", "email": "ada@example.com", "age": 36, "role": "admin", "active": 1, "team": "core"},
    {"name": "Bruno", "email": "bruno@example.com", "age": 17, "role": "editor", "active": 1, "team": "core"},
    {"name": "Carla", "email": "carla@example.com", "age": 52, "role": "editor", "active": 0, "team": "web"},
    {"name": "Dario", "email": None, "age": 28, "role": "guest", "active": 1, "team": "web"},
]

SCHEMA = [
    """CREATE TABLE users (
        id INTEGER PRIMARY KEY, name TEXT, email TEXT, age INTEGER, role TEXT,
        active INTEGER, team TEXT, views INTEGER DEFAULT 0, updated_at TEXT
    )""",
    "CREATE TABLE orders (id INTEGER PRIMARY KEY, user_id INTEGER, total REAL, status TEXT)",
]

ORDINI: list[dict[str, Any]] = [
    {"user_id": 1, "total": 10.0, "status": "paid"},
    {"user_id": 1, "total": 20.0, "status": "paid"},
    {"user_id": 2, "total": 5.0, "status": "open"},
    {"user_id": 3, "total": 7.5, "status": "paid"},
]


@dataclass
class User:
    id: int
    name: str


@pytest.fixture
def db() -> Iterator[Connection]:
    conn = Database("sqlite:///:memory:").connect()
    for sql in SCHEMA:
        conn.execute(sql)
    conn.table("users").insert(UTENTI)
    conn.table("orders").insert(ORDINI)
    yield conn
    conn.close()


def postgres() -> Connection:
    """Una connessione con i segnaposto di psycopg, solo per guardare l'SQL."""
    return Connection(raw=None, placeholder="%s")  # type: ignore[arg-type]


# -- leggere ------------------------------------------------------------------------------


def test_get_first_find_value_pluck(db: Connection) -> None:
    users = db.table("users").where("active", True).order_by("name").get()
    assert [u["name"] for u in users] == ["Ada", "Bruno", "Dario"]
    assert db.table("users").where("email", "carla@example.com").first() == {
        **UTENTI[2],
        "id": 3,
        "views": 0,
        "updated_at": None,
    }
    assert db.table("users").where("name", "Nessuno").first() is None
    assert db.table("users").find(2)["name"] == "Bruno"  # type: ignore[index]
    assert db.table("users").find("Dario", key="name")["id"] == 4  # type: ignore[index]
    assert db.table("users").where("id", 1).value("email") == "ada@example.com"
    assert db.table("users").where("id", 99).value("email") is None
    assert db.table("users").order_by("id").pluck("name") == ["Ada", "Bruno", "Carla", "Dario"]


def test_into_restituisce_oggetti(db: Connection) -> None:
    users = db.table("users").select("id", "name").order_by("id").into(User).get()
    assert users[0] == User(1, "Ada")
    assert db.table("users").select("id", "name").into(User).find(3) == User(3, "Carla")
    assert db.table("users").select("id", "name").into(User).where("id", 99).first() is None
    righe = db.fetch_all("SELECT id, name FROM users WHERE id < ? ORDER BY id", [3], into=User)
    assert righe == [User(1, "Ada"), User(2, "Bruno")]
    assert db.fetch_one("SELECT id, name FROM users WHERE id = 4", into=User) == User(4, "Dario")
    assert db.fetch_one("SELECT id, name FROM users WHERE id = 99", into=User) is None


def test_condizioni(db: Connection) -> None:
    def nomi(query: Query[dict[str, Any]]) -> list[str]:
        return [row["name"] for row in query.order_by("id").get()]

    users = db.table("users")
    assert nomi(users.clone().where("age", ">=", 18)) == ["Ada", "Carla", "Dario"]
    assert nomi(users.clone().where("age", "<", 30).or_where("role", "admin")) == ["Ada", "Bruno", "Dario"]
    assert nomi(users.clone().where_in("role", ["admin", "guest"])) == ["Ada", "Dario"]
    assert nomi(users.clone().where_in("role", [])) == []
    assert nomi(users.clone().where_not_in("role", ["editor"])) == ["Ada", "Dario"]
    assert nomi(users.clone().where_not_in("role", [])) == ["Ada", "Bruno", "Carla", "Dario"]
    assert nomi(users.clone().where("role", "guest").or_where_in("id", (1, 2))) == ["Ada", "Bruno", "Dario"]
    assert nomi(users.clone().where_null("email")) == ["Dario"]
    assert nomi(users.clone().where("email", None)) == ["Dario"]
    assert nomi(users.clone().where("email", "!=", None)) == ["Ada", "Bruno", "Carla"]
    assert nomi(users.clone().where_not_null("email")) == ["Ada", "Bruno", "Carla"]
    assert nomi(users.clone().where("id", 1).or_where_null("email")) == ["Ada", "Dario"]
    assert nomi(users.clone().where("id", 1).or_where_not_null("email")) == ["Ada", "Bruno", "Carla"]
    assert nomi(users.clone().where_between("age", 18, 36)) == ["Ada", "Dario"]
    assert nomi(users.clone().where_not_between("age", 18, 36)) == ["Bruno", "Carla"]
    assert nomi(users.clone().where("name", "like", "%a")) == ["Ada", "Carla"]
    assert nomi(users.clone().where_raw("lower(name) = ?", ["bruno"])) == ["Bruno"]
    assert nomi(users.clone().where("id", 1).or_where_raw("age > ?", [50])) == ["Ada", "Carla"]
    assert nomi(users.clone().where_column("id", "<", "age").where("id", 1)) == ["Ada"]
    assert nomi(users.clone().where("id", 4).or_where_column("name", "email")) == ["Dario"]
    assert nomi(users.clone().where("age", Expression("36"))) == ["Ada"]


def test_condizioni_tra_parentesi(db: Connection) -> None:
    query = (
        db.table("users")
        .where("active", True)
        .where(
            lambda w: w.where("role", "admin").or_where(
                lambda w: w.where("role", "guest").where("age", ">", 20)
            )
        )
    )
    sql, params = query.to_sql()
    assert sql == ('SELECT * FROM "users" WHERE "active" = ? AND ("role" = ? OR ("role" = ? AND "age" > ?))')
    assert params == [True, "admin", "guest", 20]
    assert [row["name"] for row in query.order_by("id").get()] == ["Ada", "Dario"]
    # un gruppo vuoto non aggiunge niente
    assert db.table("users").where(lambda w: None).to_sql()[0] == 'SELECT * FROM "users"'


def test_select_join_group_having(db: Connection) -> None:
    rows = (
        db.table("orders")
        .select("users.name", "sum(orders.total) as amount", "count(*) as n")
        .join("users", "users.id", "orders.user_id")
        .where("orders.status", "paid")
        .group_by("users.name")
        .having("count(*)", ">=", 1)
        .order_by("amount", "desc")
        .get()
    )
    assert rows == [
        {"name": "Ada", "amount": 30.0, "n": 2},
        {"name": "Carla", "amount": 7.5, "n": 1},
    ]
    assert db.table("orders").group_by("user_id").having("count(*)", 2).pluck("user_id") == [1]
    assert db.table("orders").group_by("user_id").having_raw("sum(total) > ?", [8]).pluck("user_id") == [1]

    senza_ordini = (
        db.table("users as u")
        .select("u.name")
        .left_join("orders as o", "o.user_id", "=", "u.id")
        .where_null("o.id")
        .order_by("u.name")
        .pluck("u.name")
    )
    assert senza_ordini == ["Dario"]


def test_select_raw_distinct_add_select(db: Connection) -> None:
    rows = db.table("users").select("name").select_raw("age * ? as double_age", [2]).where("id", 1).get()
    assert rows == [{"name": "Ada", "double_age": 72}]
    assert db.table("users").select("team").distinct().order_by("team").pluck("team") == ["core", "web"]
    row = db.table("users").select("id").add_select("name", Expression("upper(role) AS r")).find(1)
    assert row == {"id": 1, "name": "Ada", "r": "ADMIN"}
    assert db.table("users").value("count(distinct team)") == 2


def test_ordine_limit_offset(db: Connection) -> None:
    assert db.table("users").order_by("age", "DESC").limit(2).pluck("name") == ["Carla", "Ada"]
    assert db.table("users").order_by("id").limit(2).offset(2).pluck("name") == ["Carla", "Dario"]
    assert db.table("users").latest("age").first()["name"] == "Carla"  # type: ignore[index]
    assert db.table("users").oldest("age").first()["name"] == "Bruno"  # type: ignore[index]
    assert db.table("users").latest().to_sql()[0].endswith('ORDER BY "created_at" DESC')
    assert db.table("users").oldest().to_sql()[0].endswith('ORDER BY "created_at" ASC')


def test_aggregati_ed_exists(db: Connection) -> None:
    assert db.table("users").count() == 4
    assert db.table("users").where("active", True).count() == 3
    assert db.table("users").count("email") == 3
    assert db.table("orders").sum("total") == 42.5
    assert db.table("orders").where("status", "paid").avg("total") == pytest.approx(37.5 / 3)
    assert db.table("users").min("age") == 17
    assert db.table("users").max("age") == 52
    assert db.table("users").where("role", "admin").exists()
    assert not db.table("users").where("role", "nessuno").exists()
    # su un risultato raggruppato si conta (o somma) il risultato: una sottoquery
    assert db.table("orders").group_by("user_id").count() == 3
    assert db.table("users").select("team").distinct().count() == 2
    gruppi = db.table("orders").select("user_id", "sum(total) as total").group_by("user_id")
    assert gruppi.max("total") == 30.0
    assert db.table("orders").where("status", "nessuno").sum("total") is None


def test_paginate(db: Connection) -> None:
    page = db.table("users").order_by("id").paginate(page=2, per_page=3)
    assert isinstance(page, Page)
    assert [row["name"] for row in page.items] == ["Dario"]
    assert (page.total, page.pages, page.has_next, page.has_previous) == (4, 2, False, True)
    assert page.to_dict() == {"items": page.items, "page": 2, "per_page": 3, "total": 4, "pages": 2}

    first = db.table("users").order_by("id").into(User).select("id", "name").paginate(per_page=3)
    assert first.items[0] == User(1, "Ada")
    assert (first.page, first.has_next, first.has_previous) == (1, True, False)

    empty = db.table("users").where("id", 99).paginate()
    assert (empty.items, empty.total, empty.pages, empty.has_next) == ([], 0, 1, False)
    with pytest.raises(ValueError, match="page"):
        db.table("users").paginate(page=0)
    with pytest.raises(ValueError, match="per_page"):
        db.table("users").paginate(per_page=0)


def test_chunk(db: Connection) -> None:
    blocks = [[row["id"] for row in rows] for rows in db.table("users").order_by("id").chunk(3)]
    assert blocks == [[1, 2, 3], [4]]
    blocks = [[row["id"] for row in rows] for rows in db.table("users").order_by("id").chunk(2)]
    assert blocks == [[1, 2], [3, 4]]
    assert list(db.table("users").where("id", 99).order_by("id").chunk(2)) == []
    objects = list(db.table("users").select("id", "name").into(User).order_by("id").chunk(4))
    assert objects[0][0] == User(1, "Ada")
    with pytest.raises(ValueError, match="order_by"):
        list(db.table("users").chunk(2))
    with pytest.raises(ValueError, match="chunk"):
        list(db.table("users").order_by("id").chunk(0))


# -- scrivere -----------------------------------------------------------------------------


def test_insert_e_insert_get_id(db: Connection) -> None:
    assert db.table("users").insert({"name": "Elena", "age": 40}) == 1
    assert db.table("users").insert([{"name": "Fabio"}, {"name": "Gina"}]) == 2
    assert db.table("users").insert([]) == 0
    new_id = db.table("users").insert_get_id({"name": "Ivo", "updated_at": Expression("'2026-12-11'")})
    assert db.table("users").find(new_id) is not None
    assert db.table("users").where("id", new_id).value("updated_at") == "2026-12-11"
    assert db.table("users").where("name", "Gina").value("id") == 7
    assert db.table("orders").insert_get_id({"user_id": 4, "total": 1.0}, key="user_id") == 4

    with pytest.raises(ValueError, match="stesse colonne"):
        db.table("users").insert([{"name": "a"}, {"age": 1}])
    with pytest.raises(ValueError, match="senza colonne"):
        db.table("users").insert({})
    with pytest.raises(TypeError, match="una riga sola"):
        db.table("users").insert_get_id([{"name": "a"}])  # type: ignore[arg-type]


def test_update_increment_delete_truncate(db: Connection) -> None:
    assert (
        db.table("users").where("role", "editor").update({"active": 1, "updated_at": Expression("'oggi'")})
        == 2
    )
    assert db.table("users").where("active", True).count() == 4
    assert db.table("users").where("id", 1).increment("views") == 1
    assert db.table("users").where("id", 1).increment("views", 5, extra={"role": "owner"}) == 1
    assert db.table("users").select("views", "role").find(1) == {"views": 6, "role": "owner"}
    assert db.table("users").where("id", 1).decrement("views", 2) == 1
    assert db.table("users").where("id", 1).value("views") == 4
    assert db.table("users").where("id", 1).increment("views", 0.5) == 1

    assert db.table("orders").where("status", "open").delete() == 1
    assert db.table("orders").count() == 3
    db.table("orders").truncate()
    assert db.table("orders").count() == 0

    with pytest.raises(ValueError, match="senza where"):
        db.table("users").update({"active": 0})
    with pytest.raises(ValueError, match="senza where"):
        db.table("users").delete()
    with pytest.raises(ValueError, match="senza where"):
        db.table("users").increment("views")
    with pytest.raises(ValueError, match="nessuna colonna"):
        db.table("users").where("id", 1).update({})
    with pytest.raises(ValueError, match="join"):
        db.table("users").join("orders", "orders.user_id", "users.id").where("users.id", 1).delete()
    with pytest.raises(ValueError, match="tutta la tabella"):
        db.table("users").where("id", 1).truncate()
    with pytest.raises(TypeError, match="numero"):
        db.table("users").where("id", 1).increment("views", True)
    with pytest.raises(TypeError, match="numero"):
        db.table("users").where("id", 1).increment("views", "1")  # type: ignore[arg-type]


# -- l'SQL ---------------------------------------------------------------------------------


def test_sql_per_postgres_con_i_segnaposto_del_driver() -> None:
    query = postgres().table("users").where("name", "like", "A%").where_raw("note <> '50%'").limit(5)
    sql, params = query.to_sql()
    assert sql == """SELECT * FROM "users" WHERE "name" LIKE %s AND (note <> '50%%') LIMIT 5"""
    assert params == ["A%"]
    # senza parametri il driver non cerca segnaposto: il % resta com'è
    assert postgres().table("users").where_raw("note <> '50%'").to_sql()[0].endswith("(note <> '50%')")


def test_i_segnaposto_scritti_a_mano_fuori_dagli_apici() -> None:
    sql, params = postgres().table("t").where_raw("a = ? AND b = '?' AND \"c?\" = ?", [1, 2]).to_sql()
    assert sql == """SELECT * FROM "t" WHERE (a = %s AND b = '?' AND "c?" = %s)"""
    assert params == [1, 2]
    with pytest.raises(ValueError, match="1 segnaposto"):
        postgres().table("t").where_raw("a = ?", [])
    with pytest.raises(TypeError, match="lista"):
        postgres().table("t").where_raw("a = ?", "x")


def test_nomi_tra_virgolette_e_nomi_non_validi() -> None:
    sql, _ = (
        postgres()
        .table("public.users as u")
        .select("u.*", "u.name as author", "count(*)", "max(u.age)")
        .to_sql()
    )
    assert (
        sql == 'SELECT "u".*, "u"."name" AS "author", count(*), max("u"."age") FROM "public"."users" AS "u"'
    )
    for invalid in ["name; DROP TABLE users", "lower(name)", 'a"b', "1abc", "count(name; x)"]:
        with pytest.raises(ValueError, match="non è un nome"):
            postgres().table("users").select(invalid)
    with pytest.raises(ValueError, match="nome di tabella"):
        postgres().table("users.*")
    with pytest.raises(ValueError, match="nome"):
        postgres().table("users; --")


def test_argomenti_non_validi() -> None:
    users = postgres().table("users")
    with pytest.raises(ValueError, match="Operatore"):
        users.where("age", "=>", 1)
    with pytest.raises(ValueError, match="Operatore"):
        users.where_column("a", "; drop", "b")
    with pytest.raises(TypeError, match="vuole un valore"):
        users.where("age")
    with pytest.raises(ValueError, match="where_null"):
        users.where("age", ">", None)
    with pytest.raises(TypeError, match="lista"):
        users.where_in("role", "admin")
    with pytest.raises(ValueError, match="Direzione"):
        users.order_by("name", "sideways")
    with pytest.raises(ValueError, match="limit"):
        users.limit(-1)
    with pytest.raises(ValueError, match="offset"):
        users.offset(True)
    with pytest.raises(ValueError, match="limit"):
        postgres().table("users").offset(10).to_sql()


def test_clone_non_tocca_l_originale() -> None:
    base = postgres().table("users").where("active", True)
    admins = base.clone().where("role", "admin").order_by("name")
    assert base.to_sql() == ('SELECT * FROM "users" WHERE "active" = %s', [True])
    assert admins.to_sql()[1] == [True, "admin"]


# -- async ---------------------------------------------------------------------------------


@pytest.fixture
async def adb(tmp_path: Path) -> AsyncIterator[AsyncConnection]:
    database = Database(f"sqlite:///{tmp_path / 'query.db'}")
    sync = database.connect()
    for sql in SCHEMA:
        sync.execute(sql)
    sync.table("users").insert(UTENTI)
    sync.table("orders").insert(ORDINI)
    sync.commit()
    sync.close()
    conn = database.connect_async()
    yield conn
    await conn.aclose()


async def test_async_leggere(adb: AsyncConnection) -> None:
    users = await adb.table("users").where("active", True).order_by("name").get()
    assert [u["name"] for u in users] == ["Ada", "Bruno", "Dario"]
    assert (await adb.table("users").where("id", 2).first())["name"] == "Bruno"  # type: ignore[index]
    assert await adb.table("users").into(User).select("id", "name").find(1) == User(1, "Ada")
    assert await adb.table("users").where("id", 3).value("name") == "Carla"
    assert await adb.table("users").order_by("id").pluck("name") == ["Ada", "Bruno", "Carla", "Dario"]
    assert await adb.table("users").where("role", "admin").exists()
    assert await adb.table("users").count() == 4
    assert await adb.table("orders").sum("total") == 42.5
    assert await adb.table("orders").avg("total") == 42.5 / 4
    assert await adb.table("users").min("age") == 17
    assert await adb.table("users").max("age") == 52
    assert await adb.fetch_all("SELECT id, name FROM users WHERE id = 1", into=User) == [User(1, "Ada")]
    assert await adb.fetch_one("SELECT id, name FROM users WHERE id = 2", into=User) == User(2, "Bruno")
    assert await adb.fetch_one("SELECT id, name FROM users WHERE id = 99", into=User) is None

    page = await adb.table("users").order_by("id").paginate(page=1, per_page=3)
    assert (len(page.items), page.total, page.has_next) == (3, 4, True)
    blocks = [
        [row["id"] async for row in _iter(rows)] async for rows in adb.table("users").order_by("id").chunk(3)
    ]
    assert blocks == [[1, 2, 3], [4]]
    assert [rows async for rows in adb.table("users").where("id", 99).order_by("id").chunk(3)] == []


async def _iter(rows: list[dict[str, Any]]) -> AsyncIterator[dict[str, Any]]:
    for row in rows:
        yield row


async def test_async_scrivere(adb: AsyncConnection) -> None:
    assert await adb.table("users").insert([{"name": "Elena"}, {"name": "Fabio"}]) == 2
    assert await adb.table("users").insert([]) == 0
    new_id = await adb.table("users").insert_get_id({"name": "Gina"})
    assert new_id == 7
    assert await adb.table("users").where("id", new_id).update({"age": 30}) == 1
    assert await adb.table("users").where("id", new_id).increment("views", 3) == 1
    assert await adb.table("users").where("id", new_id).decrement("views") == 1
    assert await adb.table("users").where("id", new_id).value("views") == 2
    assert await adb.table("users").where("id", new_id).delete() == 1
    await adb.table("orders").truncate()
    assert await adb.table("orders").count() == 0
