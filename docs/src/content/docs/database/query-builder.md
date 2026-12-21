---
title: "Query builder"
---

The query builder writes the SQL for you: queries are put together in Python, one piece at a
time, and run the same on SQLite and PostgreSQL.

```python
users = db.table("users").where("active", True).order_by("name").get()
```

It does not replace SQL: `fetch_all`, `fetch_one` and `execute` are still there for anything
you would rather write by hand (see [Connections and queries](getting-started.md)). The two
are used together, even in the same service.

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">Safe by construction</span>


**Values** always become query parameters, never text inside the SQL; table and column
**names** are quoted and checked. No SQL injection, even with values coming from users.

</div>
</div>

## A complete example

Copy the code into `app.py` and run it with `python app.py`: it uses an in-memory SQLite
database, nothing else is needed.

<!-- test: run and compare -->
```python title="app.py"
from dataclasses import dataclass

from remige.modules.database import Database


@dataclass
class Book:
    id: int
    title: str
    year: int


db = Database("sqlite:///:memory:").connect()
db.execute(
    "CREATE TABLE books (id INTEGER PRIMARY KEY, title TEXT, author TEXT, year INTEGER, copies INTEGER)"
)

db.table("books").insert([  # (1)
    {"title": "The Baron in the Trees", "author": "Calvino", "year": 1957, "copies": 3},
    {"title": "Invisible Cities", "author": "Calvino", "year": 1972, "copies": 0},
    {"title": "The Name of the Rose", "author": "Eco", "year": 1980, "copies": 5},
    {"title": "Zeno's Conscience", "author": "Svevo", "year": 1923, "copies": 2},
])
new_id = db.table("books").insert_get_id(  # (2)
    {"title": "Family Lexicon", "author": "Ginzburg", "year": 1963, "copies": 1}
)
print("new id:", new_id)

available = db.table("books").where("copies", ">", 0).order_by("year").pluck("title")
print("available:", available)

print("by Calvino:", db.table("books").where("author", "Calvino").count())

after_1960 = (
    db.table("books")
    .select("id", "title", "year")
    .where("year", ">=", 1960)
    .latest("year")
    .into(Book)  # (3)
    .get()
)
for book in after_1960:
    print(f"{book.year}  {book.title}")

per_author = (
    db.table("books")
    .select("author", "sum(copies) as copies")
    .group_by("author")
    .having("sum(copies)", ">", 1)
    .order_by("copies", "desc")
    .get()
)
print("copies per author:", per_author)

db.table("books").where("title", "Invisible Cities").increment("copies", 4)
page = db.table("books").order_by("title").paginate(page=2, per_page=2)
print(f"page {page.page} of {page.pages}:", [r["title"] for r in page.items])

print(db.table("books").where("copies", 0).to_sql())  # (4)
```

1.  A list of dictionaries becomes **a single** `INSERT` with several rows.
2.  Inserts and returns the new row's `id` (`INSERT ... RETURNING`).
3.  Rows become `Book` objects instead of dictionaries: see [Rows as objects](#rows-as-objects).
4.  The SQL and its parameters, without running the query: handy in tests and to understand
    what is going on.

```text
new id: 5
available: ["Zeno's Conscience", 'The Baron in the Trees', 'Family Lexicon', 'The Name of the Rose']
by Calvino: 2
1980  The Name of the Rose
1972  Invisible Cities
1963  Family Lexicon
copies per author: [{'author': 'Eco', 'copies': 5}, {'author': 'Calvino', 'copies': 3}, {'author': 'Svevo', 'copies': 2}]
page 2 of 3: ['The Baron in the Trees', 'The Name of the Rose']
('SELECT * FROM "books" WHERE "copies" = ?', [0])
```

In an application you don't open the connection by hand: you ask for it in the constructor,
as usual.

```python title="app/repositories/book_repository.py"
from remige.modules.database import Connection


class BookRepository:
    def __init__(self, db: Connection) -> None:
        self.db = db

    def available(self) -> list[dict[str, object]]:
        return self.db.table("books").where("copies", ">", 0).order_by("title").get()
```

## Functions

Every query starts from `db.table("name")`. The methods that build it (conditions, columns,
joins, order) change the query and return it, so they can be chained, and are the same with
`Connection` and with `AsyncConnection`; the methods that run it, with `AsyncConnection`, want
an `await` (the Async column).

| Function | Async | What it does |
|---|---|---|
| `Connection.table(name)` | `AsyncConnection.table(name)` | starts a query on the `name` table (also `"users as u"` or `"public.users"`); no `await` here, only on the method that runs it |
| `where(column, operator, value)` | — | adds a condition joined with `AND`: `where("c", v)` for equality, `where("c", ">=", v)`, or a function in place of the column for a group in parentheses; `None` means `IS NULL` |
| `or_where(column, operator, value)` | — | like `where`, joined with `OR` |
| `where_in(column, values)` | — | `IN (...)`; an empty list finds nothing (also `or_where_in`) |
| `where_not_in(column, values)` | — | `NOT IN (...)`; an empty list excludes nothing |
| `where_null(column)` | — | `IS NULL` (also `or_where_null`) |
| `where_not_null(column)` | — | `IS NOT NULL` (also `or_where_not_null`) |
| `where_between(column, low, high)` | — | `BETWEEN low AND high`, both ends included |
| `where_not_between(column, low, high)` | — | `NOT BETWEEN low AND high` |
| `where_column(first, operator, second=None)` | — | compares two columns; with two arguments the operator is `=` (also `or_where_column`) |
| `where_raw(sql, params=())` | — | a hand-written condition, with `?` as the placeholder (also `or_where_raw`) |
| `select(*columns)` | — | the columns to read, instead of `*`; also aliases and aggregates (`"sum(total) as spent"`) |
| `add_select(*columns)` | — | adds columns to those of `select` |
| `select_raw(sql, params=())` | — | a hand-written column, with `?` as the placeholder |
| `distinct()` | — | `SELECT DISTINCT` |
| `join(table, first, operator, second=None)` | — | `INNER JOIN ... ON`; with three arguments the operator is `=` |
| `left_join(table, first, operator, second=None)` | — | `LEFT JOIN`: like `join`, also keeping the rows without a match |
| `group_by(*columns)` | — | `GROUP BY` |
| `having(column, operator, value)` | — | a condition on the groups; with two arguments the operator is `=` |
| `having_raw(sql, params=())` | — | a hand-written condition on the groups, with `?` as the placeholder |
| `order_by(column, direction="asc")` | — | orders by a column, `"asc"` or `"desc"`; call it again for more columns |
| `latest(column="created_at")` | — | newest first: `order_by(column, "desc")` |
| `oldest(column="created_at")` | — | oldest first: `order_by(column, "asc")` |
| `limit(count)` | — | at most `count` rows |
| `offset(count)` | — | skips the first `count` rows; it goes with `limit` |
| `clone()` | — | an independent copy of the query: changing it doesn't touch the original |
| `into(cls)` | — | the rows become objects, `cls(**row)`, instead of dictionaries |
| `to_sql()` | — | the `SELECT`'s SQL and its parameters, without running it |
| `get()` | `await get()` | every row, as a list of dictionaries (or objects, with `into`) |
| `first()` | `await first()` | the first row, or `None` |
| `find(id, key="id")` | `await find(id, key="id")` | the row with that value in the `key` column, or `None` |
| `value(column)` | `await value(column)` | one value from the first row, or `None` |
| `pluck(column)` | `await pluck(column)` | the values of one column, as a list |
| `exists()` | `await exists()` | `True` if there is at least one row |
| `count(column="*")` | `await count(column="*")` | how many rows (with a column: how many with that column not null); `0` on an empty table |
| `sum(column)`, `avg(column)`, `min(column)`, `max(column)` | `await sum(column)`, ... | the result of the aggregate; `None` on an empty table |
| `paginate(page=1, per_page=15)` | `await paginate(page=1, per_page=15)` | a [`Page`](#pagination): the rows of the page and the total |
| `chunk(size)` | `async for rows in chunk(size)` | the rows in lists of `size`, without loading them all into memory; needs an `order_by` (see [chunks](#large-tables-in-chunks)) |
| `insert(rows)` | `await insert(rows)` | inserts a row (a dictionary) or a list of rows with the same columns, in a single `INSERT`; returns how many |
| `insert_get_id(row, key="id")` | `await insert_get_id(row, key="id")` | inserts a row and returns its `key` (`INSERT ... RETURNING`) |
| `update(values)` | `await update(values)` | updates the rows of the `where` and returns how many; without a `where` it's an error |
| `increment(column, amount=1, extra=None)` | `await increment(column, amount=1, extra=None)` | adds `amount` to the column, updating the columns of `extra` along with it; returns the rows affected |
| `decrement(column, amount=1, extra=None)` | `await decrement(column, amount=1, extra=None)` | like `increment`, backwards |
| `delete()` | `await delete()` | deletes the rows of the `where` and returns how many; without a `where` it's an error |
| `truncate()` | `await truncate()` | empties the table (`DELETE FROM`, it works inside transactions) |
| `Page.to_dict()` | — | the page in a dictionary, ready for a JSON response |
| `Expression(sql)` | — | SQL text that goes into the query as it is, in place of a column name or of a value (`where`, `update`, `insert`) |
| `escape_like(text)` | — | `text` with its `%` and `_` as plain characters, for a `like` pattern made from what a user typed ([details](#a-users-text-in-like)) |

## Reading

The methods that run the query and return the rows:

```python
users = db.table("users").get()
ada = db.table("users").where("email", "ada@example.com").first()
user = db.table("users").find(42)
email = db.table("users").where("id", 42).value("email")
names = db.table("users").order_by("name").pluck("name")        # ["Ada", "Alan", ...]
if db.table("users").where("email", email).exists():
    ...
active = db.table("users").where("active", True).count()
revenue = db.table("orders").where("status", "paid").sum("total")
```

## Rows as objects

Rows come back as dictionaries. With `into(Class)` they become objects: each row is passed to
the constructor as `Class(**row)`, so a **dataclass**, a **Pydantic** model, a `NamedTuple` or
your own class with the same names as the columns all work.

An example with the three most common cases: **required** fields, **optional** fields and a
column that has a **different name** in the class.

<!-- test: run and compare -->
```python title="example.py"
from dataclasses import FrozenInstanceError, dataclass, replace

from remige.modules.database import Database


@dataclass(frozen=True, slots=True)  # (1)
class User:
    id: int  # (2)
    name: str
    email: str | None = None  # (3)
    created_at: str | None = None


db = Database("sqlite:///:memory:").connect()
db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, full_name TEXT, email TEXT, created_at TEXT)")
db.table("users").insert([
    {"full_name": "Ada Lovelace", "email": "ada@example.com", "created_at": "2026-12-01"},
    {"full_name": "Alan Turing", "email": None, "created_at": "2026-12-05"},
])

summary = (
    db.table("users")
    .select("id", "full_name as name")  # (4)
    .order_by("id")
    .into(User)
    .get()
)
print(summary)

detail = (
    db.table("users")
    .select("id", "full_name as name", "email", "created_at")
    .into(User)
    .find(1)
)
print(detail)

if detail is not None:
    print(f"{detail.name} <{detail.email}>, since {detail.created_at}")

    try:
        detail.name = "Ada King"  # (5)
    except FrozenInstanceError:
        print("immutable: change it in the database, with update()")

    fixed = replace(detail, name="Ada King")  # (6)
    print(fixed.name, "/", detail.name)
```

1.  Two options, not required but recommended for rows read from the database.

    **`frozen=True`: the object is immutable.** Once created, its fields can't change (see
    note 5). That's on purpose: the object is a *snapshot* of the row and doesn't save itself.
    If you could write `user.name = "..."` it would look as if the database had changed, and
    it hasn't: with `frozen` the error shows up right away, not in production. An immutable
    object can also be passed to several functions, cached or shared between threads without
    anyone changing it behind your back, and it can go in a `set` or be a dictionary key.

    **`slots=True`: the object is lighter.** Attributes live in fixed slots instead of a
    dictionary per object (`__dict__`): each object takes less memory and is a little faster
    to read. It matters when you load thousands of them, with `chunk()` or an export. With
    `slots` a misspelled attribute (`user.nmae = ...`) is also an error, instead of silently
    creating a new one.

    If you need to change objects in memory, drop `frozen=True`; `slots=True` can always stay.
2.  **Required**: with no default value, every query that uses `into(User)` must read them.
    If one is missing, `User(**row)` raises `TypeError`.
3.  **Optional**: with a default (`None`), the same class fits both the list, which reads few
    columns, and the detail view, which reads them all.
4.  **A different name**: the column is `full_name`, the field is `name`. The alias in
    `select` (`"full_name as name"`) matches them up, without touching the table or the class.
5.  With `frozen=True`, assigning a field raises `FrozenInstanceError`.
6.  `replace()` creates a **copy** with the fields changed; the original stays as it is. To
    save the change, go through the builder:
    `db.table("users").where("id", fixed.id).update({"full_name": fixed.name})`.

```text
[User(id=1, name='Ada Lovelace', email=None, created_at=None), User(id=2, name='Alan Turing', email=None, created_at=None)]
User(id=1, name='Ada Lovelace', email='ada@example.com', created_at='2026-12-01')
Ada Lovelace <ada@example.com>, since 2026-12-01
immutable: change it in the database, with update()
Ada King / Ada Lovelace
```

The types follow along: with mypy or your editor, `get()` returns `list[User]` and `first()`
`User | None`: `summary[0].name` is completed, `summary[0].nome` is flagged as an error.

It works with hand-written SQL too: `fetch_all` and `fetch_one` accept `into=`.

```python
users = db.fetch_all(
    "SELECT u.id, u.full_name AS name, u.email FROM users u JOIN teams t ON t.id = u.team_id WHERE t.name = ?",
    ("core",),
    into=User,
)
```

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Select only the class's columns</span>


`User(**row)` receives **every** column that was read: with `SELECT *` and one extra
column (e.g. `updated_at`) a dataclass raises `TypeError`. List the columns with
`select(...)`, or use a Pydantic model, which ignores extra columns.

</div>
</div>

It is not an ORM: the objects don't save themselves and have no relationships. They are the
row's data, with types. To write, you go back to the query builder (`update`, `insert`, ...).

## Conditions

`where` comes in three forms:

```python
q.where("country", "IT")                 # "country" = ?    (equality is implied)
q.where("age", ">=", 18)                 # "age" >= ?
q.where(lambda w: w.where(...).or_where(...))   # a group in parentheses
```

Allowed operators: `=`, `!=`, `<>`, `<`, `<=`, `>`, `>=`, `like`, `not like`, `ilike` and
`not ilike` (these two on PostgreSQL only). Any other operator is an error: it never reaches
the SQL.

Conditions are joined with `AND`; the `or_` versions with `OR`:

| Method | SQL |
|---|---|
| `where("c", v)` / `or_where("c", v)` | `"c" = ?` |
| `where("c", None)` | `"c" IS NULL` (with `!=`: `IS NOT NULL`) |
| `where_in("c", [1, 2])` / `or_where_in(...)` | `"c" IN (?, ?)`; an empty list matches nothing |
| `where_not_in("c", [1, 2])` | `"c" NOT IN (?, ?)` |
| `where_null("c")` / `where_not_null("c")` | `"c" IS NULL` / `IS NOT NULL` (also `or_`) |
| `where_between("c", a, b)` | `"c" BETWEEN ? AND ?` (also `where_not_between`) |
| `where_column("a", ">", "b")` | compares two columns: `"a" > "b"` (also `or_`) |
| `where_raw("lower(c) = ?", [v])` | a hand-written condition (also `or_`) |

```python
recent_active = (
    db.table("users")
    .where("active", True)
    .where_in("role", ["admin", "editor"])
    .where_not_null("email_verified_at")
    .where_between("created_at", "2026-01-01", "2026-12-31")
    .get()
)

edited_later = db.table("posts").where_column("updated_at", ">", "created_at").get()
by_email = db.table("users").where_raw("lower(email) = ?", [email.lower()]).first()
```

### Groups in parentheses

A function in place of the column collects its conditions in parentheses: you need it when
`AND` and `OR` are mixed.

```python
# WHERE "active" = ? AND ("role" = ? OR ("role" = ? AND "verified" = ?))
users = (
    db.table("users")
    .where("active", True)
    .where(lambda w: w.where("role", "admin").or_where(
        lambda w: w.where("role", "editor").where("verified", True)
    ))
    .get()
)
```

### Optional conditions

A query is an object: it is built one piece at a time, `if`s included. It is the natural way
to write search filters.

```python
from remige.modules.database import Connection, escape_like


def search(db: Connection, text: str | None, role: str | None, active_only: bool) -> list[dict]:
    q = db.table("users").order_by("name")
    if text:
        pattern = f"%{escape_like(text)}%"   # what the user typed, % and _ included, as plain text
        q.where(lambda w: w.where("name", "like", pattern).or_where("email", "like", pattern))
    if role:
        q.where("role", role)
    if active_only:
        q.where("active", True)
    return q.get()
```

Methods change the query and return it. To start from a common base and make two variants,
there is `clone()`:

```python
active = db.table("users").where("active", True)
admins = active.clone().where("role", "admin").get()
editors = active.clone().where("role", "editor").get()   # active has not changed
```

### A user's text in `like`

In a `like` pattern two characters are **wildcards**: `%` means "any text" and `_` "any one
character". There are two people writing the pattern:

- **you**, in the code: the `%` on both sides of `f"%{text}%"` mean "contains". They are
  wildcards, and must be;
- **the user**, in the search box: `text`. They don't know what a `LIKE` is: if they type
  `50%`, they are looking for the text "50%".

Without care the user's `%` is a wildcard too. The pattern becomes `%50%%`, "contains 50
followed by anything", and finds `Shoes 500 off` as well. `escape_like(text)` turns the
user's `%` and `_` into plain characters; yours stay wildcards:

<!-- test: run and compare -->
```python
from remige.modules.database import Database, escape_like

db = Database("sqlite:///:memory:").connect()
db.execute("CREATE TABLE products (name TEXT)")
db.table("products").insert([{"name": "Shoes 50% off"}, {"name": "Shoes 500 off"}, {"name": "Bag 20% off"}])

text = "50%"  # what the user typed in the search box

print(db.table("products").where("name", "like", f"%{text}%").pluck("name"))
print(db.table("products").where("name", "like", f"%{escape_like(text)}%").pluck("name"))  # only what contains "50%"
```

```text
['Shoes 50% off', 'Shoes 500 off']
['Shoes 50% off']
```

Whether to call it is your choice: in a search box for everyone, `escape_like`; in an advanced
search where the users **should** use the wildcards, the text as it is.

`escape_like` puts a `\` in front of the user's `%` and `_`. Every `like` and `ilike` of the
builder says `ESCAPE ?` with `\` as a parameter, PostgreSQL's default, so it works the same on
SQLite and on PostgreSQL. In a hand-written `LIKE`, add it yourself:

```python
db.table("products").where_raw("lower(name) LIKE ? ESCAPE ?", [f"%{escape_like(text.lower())}%", "\\"])
```

## Columns

Without `select` every column is read (`*`).

```python
db.table("users").select("id", "name").get()
db.table("users").select("id", "name as author").get()            # alias
db.table("users").select("id").add_select("email").get()          # adds to select
db.table("users").select("team").distinct().get()                 # SELECT DISTINCT
db.table("orders").select("user_id", "sum(total) as spent", "count(*) as orders").group_by("user_id").get()
```

A name can be `column`, `table.column`, `table.*`, with an alias `... as name`, or an
aggregate function over a column: `count(*)`, `count(distinct c)`, `sum(c)`, `avg(c)`,
`min(c)`, `max(c)`. Anything else is an error: for an SQL expression there is `select_raw`
(with `?` as the placeholder) or `Expression`.

```python
from remige.modules.database import Expression

db.table("products").select("name").select_raw("price * ? as gross", [1.22]).get()
db.table("users").select("id", Expression("upper(name) AS display_name")).get()
```

## Joins

```python
orders = (
    db.table("orders")
    .select("orders.id", "orders.total", "users.name as customer")
    .join("users", "users.id", "orders.user_id")              # INNER JOIN, "=" implied
    .where("orders.status", "paid")
    .get()
)

without_orders = (
    db.table("users as u")
    .select("u.id", "u.name")
    .left_join("orders as o", "o.user_id", "=", "u.id")       # LEFT JOIN, explicit operator
    .where_null("o.id")
    .get()
)
```

## Grouping

```python
loyal_customers = (
    db.table("orders")
    .select("user_id", "count(*) as orders", "sum(total) as spent")
    .group_by("user_id")
    .having("count(*)", ">=", 5)                               # also having_raw("...", [...])
    .order_by("spent", "desc")
    .get()
)
```

## Ordering and limiting

```python
db.table("posts").order_by("title").get()                     # ASC
db.table("posts").order_by("published_at", "desc").get()
db.table("posts").order_by("pinned", "desc").order_by("title").get()   # several columns
db.table("posts").latest().first()                            # order_by("created_at", "desc")
db.table("posts").oldest("published_at").first()              # order_by("published_at", "asc")
db.table("posts").order_by("id").limit(10).offset(20).get()   # offset needs limit too
```

### A column chosen by the user

`order_by` accepts any column of the table, even one the query doesn't select. With the name
taken as it is from a request (`?sort=password_hash`), a user could order by a column they
can't see and, page after page, work out its values. Map what the user may choose onto the
columns:

```python
SORTS = {"name": "name", "newest": "created_at", "price": "price"}   # what the user may choose

column = SORTS.get(sort, "name")                 # anything else: the default
direction = "desc" if direction == "desc" else "asc"
products = db.table("products").order_by(column, direction).get()
```

## Aggregates

```python
db.table("users").count()                                  # count(*)
db.table("users").count("email")                           # rows with a non-null email
db.table("orders").where("status", "paid").sum("total")
db.table("products").avg("price")
db.table("events").min("created_at"), db.table("events").max("created_at")
```

On a query with `group_by` or `distinct` the **result** is counted: how many groups, how many
distinct rows.

```python
customers = db.table("orders").group_by("user_id").count()      # how many customers ordered
```

On an empty table `sum`, `avg`, `min` and `max` return `None`, `count` returns `0`.

## Pagination

`paginate(page, per_page)` returns a `Page`: the rows of the page and the total.

| Attribute | |
|---|---|
| `items` | the rows of the page (or the objects, with `into`) |
| `total` | how many rows in total |
| `page`, `per_page` | the requested page and its size |
| `pages` | how many pages in total (at least 1) |
| `has_next`, `has_previous` | whether the next and previous pages exist |
| `to_dict()` | everything in a dictionary, ready for a JSON response |

It is meant to go straight into an endpoint:

```python
from typing import Annotated, Any

from fastapi import Depends, FastAPI

from remige import resolve
from remige.modules.database import Connection

api = FastAPI()  # with RemigeMiddleware: see "Web integration"
Db = Annotated[Connection, Depends(lambda: resolve(Connection))]


@api.get("/posts")
def posts(db: Db, page: int = 1) -> dict[str, Any]:
    result = db.table("posts").where("published", True).latest("published_at").paginate(page, per_page=20)
    return result.to_dict()
    # {"items": [...], "page": 1, "per_page": 20, "total": 134, "pages": 7}
```

How FastAPI and Remige are wired together (`RemigeMiddleware`, `resolve`) is explained in
[Web integration](../modules/web.md).

Remember an `order_by`: without an order the database may return the rows in a different
order on every page.

## Large tables, in chunks

`get()` loads everything into memory. To process many rows, `chunk(size)` reads them in
chunks:

```python
for rows in db.table("events").where("processed", False).order_by("id").chunk(1000):
    for event in rows:
        process(event)
```

`chunk` needs an `order_by` (without one it raises an error): only with a stable order do
chunks neither skip nor repeat rows. If the loop changes the rows it reads so that they no
longer match the condition (e.g. `processed = True`), order them by `id` and filter with
`where("id", ">", last_id)` instead of using `chunk`.

## Writing

```python
db.table("users").insert({"name": "Ada", "email": "ada@example.com"})             # 1
db.table("users").insert([{"name": "Alan"}, {"name": "Grace"}])                   # 2: a single INSERT
new_id = db.table("users").insert_get_id({"name": "Linus"})                       # the row's id

db.table("users").where("id", new_id).update({"name": "Linus T."})                # rows affected
db.table("posts").where("id", 7).increment("views")                               # views = views + 1
db.table("products").where("id", 3).decrement("stock", 2, extra={"updated_at": now})
db.table("sessions").where("expires_at", "<", now).delete()                        # rows deleted
db.table("cache").truncate()                                                       # empties the table
```

- `insert` returns how many rows it inserted. The rows in a list must have the same columns,
  in the same order.
- `insert_get_id(row, key="id")` uses `INSERT ... RETURNING`, available on PostgreSQL and on
  SQLite 3.35 or later (the one bundled with Python 3.12 almost always is).
- `update`, `increment`, `decrement` and `delete` return the rows affected.
- An `Expression` value goes into the SQL as it is:
  `update({"updated_at": Expression("CURRENT_TIMESTAMP")})`.

**Only the columns you choose.** `insert` and `update` write every key of the dictionary. A
dictionary taken as it is from outside (a form, a JSON request, a CSV row) lets whoever sent
it write any column, even one they must not touch (`is_admin`, `balance`). Pick the fields:

```python
data = {"name": "Ada", "email": "ada@example.com", "is_admin": True}   # what arrived

db.table("users").insert(data)                                            # no: is_admin is written too
db.table("users").insert({key: data[key] for key in ("name", "email")})  # only these two
```

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">No tables emptied by mistake</span>


`update`, `increment` and `delete` **without a `where`** raise an error instead of
touching every row. To really empty a table there is `truncate()`, which you have to
write on purpose (it is a `DELETE FROM`: it works inside transactions, on every database).

</div>
</div>

Changes become permanent with `commit()` or with [`@transactional`](transactions.md), just as
with hand-written SQL:

```python title="app/services/warehouse.py"
from remige import transactional
from remige.modules.database import Connection


class Warehouse:
    def __init__(self, db: Connection) -> None:
        self.db = db

    @transactional(Connection)
    def sell(self, product_id: int, quantity: int) -> None:
        in_stock = self.db.table("products").where("id", product_id).value("stock")
        if in_stock is None or in_stock < quantity:
            raise ValueError("quantity not available")
        self.db.table("products").where("id", product_id).decrement("stock", quantity)
        self.db.table("sales").insert({"product_id": product_id, "quantity": quantity})
```

## Async

With `AsyncConnection` the syntax is the same: only the final method gets an `await`.

```python title="app/repositories/post_repository.py"
from remige.modules.database import AsyncConnection


class PostRepository:
    def __init__(self, db: AsyncConnection) -> None:
        self.db = db

    async def published(self, page: int) -> dict[str, object]:
        result = await self.db.table("posts").where("published", True).latest().paginate(page)
        return result.to_dict()

    async def archive_old(self) -> int:
        return await self.db.table("posts").where("published_at", "<", "2020-01-01").update(
            {"archived": True}
        )

    async def export(self) -> None:
        async for rows in self.db.table("posts").order_by("id").chunk(500):
            ...
```

## Placeholders and hand-written SQL

In the builder's hand-written parts (`where_raw`, `or_where_raw`, `select_raw`, `having_raw`)
the placeholder is **always `?`**, on every database: the builder translates it to `%s` for
PostgreSQL. So the same query runs on SQLite in tests and on PostgreSQL in production. A `?`
inside quotes (`'...?...'`) stays text.

```python
db.table("users").where_raw("lower(email) = ? AND age > ?", [email, 18]).get()
```

With `fetch_all`, `fetch_one` and `execute`, on the other hand, the SQL reaches the driver
as it is, with the driver's own placeholders (`?` or `%s`): see
[Parameter placeholders](getting-started.md#parameter-placeholders).

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">`Expression` and `*_raw` go into the SQL as they are</span>


Their text is not checked: never build it from data coming from users. Values always go
in the parameters (`[email]`), never in the text.

</div>
</div>

## Seeing the SQL

`to_sql()` returns the `SELECT`'s SQL and its parameters without running it, with the
placeholder of the connection's driver.

```python
sql, params = db.table("users").where("age", ">=", 18).order_by("name").limit(10).to_sql()
# 'SELECT * FROM "users" WHERE "age" >= ? ORDER BY "name" ASC LIMIT 10', [18]
```

In tests you can check the query that was built without a database, or print it while you
write it.

## What's not there (yet)

Subqueries, `union`, `upsert` (`INSERT ... ON CONFLICT`) and locks (`FOR UPDATE`) are not in
the builder: for now they are written with `fetch_all`/`execute`, or partly with `where_raw`.

## What's next

<div class="cards">
<article class="card">

<p>**[Connections and queries](getting-started.md)**: hand-written SQL, pooling, async.</p>



</article>
<article class="card">

<p>**[Transactions](transactions.md)**: commit and rollback with `@transactional`.</p>



</article>
<article class="card">

<p>**[Schema builder](schema.md)**: tables, in Python.</p>



</article>
<article class="card">

<p>**[Testing](../getting-started/testing.md)**: how to test code that uses the database.</p>



</article>
</div>
