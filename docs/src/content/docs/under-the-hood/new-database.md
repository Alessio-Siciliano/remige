---
title: "Adding a SQL database"
---

Remige ships with SQLite and PostgreSQL. This guide shows how to add another one, step by step,
with a complete example: an imaginary database **MyDB** (similar to MySQL), with URLs like
`mydb://user:password@host/name`.

First read [How the database module works](database-internals.md), at least the sections on
[`Table`](database-internals.md#4-what-the-table-does) and [`Dialect`](database-internals.md#5-what-the-dialect-does):
here you write a `Dialect`.

## 1. What you need, and what for

Each step unlocks something; only the first two are needed to work with migrations.

| Step | What you write | What works afterwards |
|---|---|---|
| 1. driver | a function that opens the connection, `Database.register_driver(...)` | `Connection`, transactions, `db.insert/update/delete`, migrations and seeders written with `db.execute(...)` |
| 2. dialect | a subclass of `Dialect`, `Schema.register_dialect(...)` | `self.schema` in migrations and seeders, `migrate:fresh`, `migrate --pretend --output --dialect mydb` |
| 3. reading | `inspect()` and `abstract_type()` in the dialect | `db:export`, `schema:import`, `make:seeder --from-table`, `db:export --dialect` **from** MyDB to the others |
| 4. dump | `dump_schema()` and `load_schema()` in the dialect | `schema:dump` and loading the schema in `migrate` |
| 5. tests | unit tests with a fake connection, integration tests with MyDB in Docker | the certainty that it works |

Without step 3, `db:export --dialect mydb` already works (writing SQL **for** MyDB only needs
step 2); step 3 is what lets Remige read **from** MyDB.

## 2. Where the code goes

**In Remige** (to include the database in the framework), one folder per database, with the
same file names as the others:

<!-- test: translated -->
```
src/remige/modules/database/schema/dialects/mydb/
├── __init__.py          exports MyDbDialect
├── dialect.py           MyDbDialect(Dialect): types, columns, changes, schema:dump (step 4)
└── inspection.py        reads a table from the MyDB catalog (step 3)

tests/modules/database/schema/dialects/mydb/
├── test_dialect.py
└── test_inspection.py
```

The dialect is added to the `Schema.dialects` dictionary in `schema/schema.py`, and the driver
goes in `database.py` next to `connect_sqlite` and `connect_postgres`.

**In your project** (without touching Remige) the dialect can live wherever you like, for example
`app/database/mydb.py`, and is registered from a provider (see the [final step](#8-the-complete-provider)).

## 3. Step 1: the driver

The driver is a function that receives the URL and returns a **DB-API 2.0** connection (PEP 249):
an object with `cursor()`, `commit()`, `rollback()`, `close()`. Almost every database has a
Python package that provides one.

```python
from urllib.parse import urlsplit

from remige.modules.database import Database


def connect_mydb(url: str):
    import mydb_driver                           # imported here: only needed if you use it

    parts = urlsplit(url)
    connection = mydb_driver.connect(
        host=parts.hostname,
        port=parts.port or 3306,
        user=parts.username,
        password=parts.password,
        database=parts.path.lstrip("/"),
    )
    connection.autocommit(False)                 # Remige manages transactions
    return connection


Database.register_driver(
    "mydb",
    connect_mydb,
    requires=("mydb_driver", "pip install mydb-driver"),
    placeholder="%s",
)
```

- **`placeholder`** is the driver's parameter placeholder: `"?"` (`paramstyle = "qmark"`,
  like sqlite3 and pyodbc) or `"%s"` (`"format"`, like psycopg and pymysql). You'll find it in the
  driver's documentation or in `mydb_driver.paramstyle`. It is used by `db.insert`, `db.update`,
  `db.delete` and `migrate --pretend`, so it must be right.
- **`requires`** makes Remige check at startup that the package is installed, with a message
  explaining how to install it.
- Optional: `async_driver=` for `AsyncConnection`, `pool=`/`async_pool=` for `DB_POOL=true`.

From here this already works:

```text
$ DATABASE_URL=mydb://app:secret@localhost/app remige migrate
```

with migrations that use `db.execute(...)`, and seeders. `self.schema`, on the other hand,
answers: *"The schema builder has no dialect for the database 'mydb'"*.

## 4. Step 2: the dialect

The dialect translates the `Table` (what the migration **wants**) into MyDB's SQL. The `Dialect`
base class already does the common part: the `CREATE TABLE`, the order of changes, defaults,
`CHECK` constraints, foreign keys as table constraints, indexes. The subclass says what is
different.

### The minimum

```python title="app/database/my_db_dialect.py"
from typing import ClassVar

from remige.modules.database import Column, Dialect, Operation


class MyDbDialect(Dialect):
    """The schema builder on MyDB."""

    # the database name in SQL files (-- remige: dialect=mydb, mydb-schema.sql)
    name = "mydb"

    # 1. types: from the Table's abstract type to the SQL type.
    #    {length}, {precision}, {scale} come from the parameters; {fsp} is the seconds precision.
    types: ClassVar[dict[str, str]] = {
        "increments": "INT",
        "big_increments": "BIGINT",
        "integer": "INT",
        "big_integer": "BIGINT",
        "small_integer": "SMALLINT",
        "tiny_integer": "TINYINT",
        "boolean": "BOOLEAN",
        "string": "VARCHAR({length})",
        "char": "CHAR({length})",
        "text": "TEXT",
        "medium_text": "MEDIUMTEXT",
        "long_text": "LONGTEXT",
        "enum": "VARCHAR(255)",
        "decimal": "DECIMAL({precision}, {scale})",
        "float": "DOUBLE",
        "date": "DATE",
        "time": "TIME{fsp}",
        "datetime": "DATETIME{fsp}",
        "datetime_tz": "TIMESTAMP{fsp}",
        "year": "YEAR",
        "json": "JSON",
        "uuid": "CHAR(36)",
        "binary": "BLOB",
        "ip_address": "VARCHAR(45)",
        "mac_address": "VARCHAR(17)",
    }

    # 2. reading the catalog: from `reader`, not from `db` (they differ in --pretend)
    def has_table(self, table: str) -> bool:
        return bool(
            self.reader.fetch_value(
                "SELECT count(*) FROM information_schema.tables "
                "WHERE table_schema = database() AND table_name = %s",
                (table,),
            )
        )

    def columns(self, table: str) -> list[str]:
        rows = self.reader.fetch_all(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = database() AND table_name = %s ORDER BY ordinal_position",
            (table,),
        )
        return [row["column_name"] for row in rows]

    def tables(self) -> list[str]:
        rows = self.reader.fetch_all(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = database() ORDER BY table_name"
        )
        return [row["table_name"] for row in rows]

    # 3. the definition of a column
    def column_sql(self, column: Column, creating: bool = False) -> str:
        sql = f"{self.quote(column.name)} {self.type_sql(column)}"
        if column.auto_increment:
            return sql + " AUTO_INCREMENT PRIMARY KEY"
        if column.generated is not None:
            expression, stored = column.generated
            sql += f" AS ({expression}) {'STORED' if stored else 'VIRTUAL'}"
        if not column.is_nullable:
            sql += " NOT NULL"
        if column.comment_text is not None:
            sql += f" COMMENT {self.string(column.comment_text)}"
        return sql + self.default_sql(column) + self.enum_check_sql(column)

    # 4. changes: one `_<kind>` method for each Operation
    def run_operations(self, table: str, operations: list[Operation]) -> None:
        for operation in operations:
            getattr(self, f"_{operation.kind}")(table, operation)

    def _alter(self, table: str, action: str) -> None:
        self.execute(f"ALTER TABLE {self.quote(table)} {action}")

    def _add(self, table: str, operation: Operation) -> None:
        assert operation.column is not None
        self._alter(table, f"ADD COLUMN {self.column_sql(operation.column)}")

    def _change(self, table: str, operation: Operation) -> None:
        assert operation.column is not None
        self._alter(table, f"MODIFY COLUMN {self.column_sql(operation.column)}")

    def _drop_column(self, table: str, operation: Operation) -> None:
        self._alter(table, ", ".join(f"DROP COLUMN {self.quote(c)}" for c in operation.columns))

    def _rename_column(self, table: str, operation: Operation) -> None:
        assert operation.to is not None
        old, new = self.quote(operation.columns[0]), self.quote(operation.to)
        self._alter(table, f"RENAME COLUMN {old} TO {new}")

    def _primary(self, table: str, operation: Operation) -> None:
        self._alter(table, f"ADD PRIMARY KEY ({self.quote_list(operation.columns)})")

    def _drop_primary(self, table: str, operation: Operation) -> None:
        self._alter(table, "DROP PRIMARY KEY")

    def _foreign(self, table: str, operation: Operation) -> None:
        assert operation.foreign is not None
        self._alter(table, f"ADD {self.foreign_sql(operation.foreign)}")

    def _drop_foreign(self, table: str, operation: Operation) -> None:
        assert operation.name is not None
        self._alter(table, f"DROP FOREIGN KEY {self.quote(operation.name)}")

    def _unique(self, table: str, operation: Operation) -> None:
        self.create_index(table, operation)

    _index = _unique

    def _fulltext(self, table: str, operation: Operation) -> None:
        name = operation.name or f"{table}_fulltext"
        self.execute(
            f"CREATE FULLTEXT INDEX {self.quote(name)} ON {self.quote(table)} "
            f"({self.quote_list(operation.columns)})"
        )

    def _drop_index(self, table: str, operation: Operation) -> None:
        assert operation.name is not None
        self.execute(f"DROP INDEX {self.quote(operation.name)} ON {self.quote(table)}")

    def _rename_index(self, table: str, operation: Operation) -> None:
        assert operation.name is not None and operation.to is not None
        self._alter(table, f"RENAME INDEX {self.quote(operation.name)} TO {self.quote(operation.to)}")

    def _check(self, table: str, operation: Operation) -> None:
        self._alter(table, f"ADD {self.check_sql(operation)}")

    def _drop_check(self, table: str, operation: Operation) -> None:
        assert operation.name is not None
        self._alter(table, f"DROP CHECK {self.quote(operation.name)}")
```

The operation `kind`s are the ones listed in [How it works](database-internals.md#5-what-the-dialect-does):
if one is missing, a migration that uses it fails with an `AttributeError` that names it.

### Where MyDB differs: override the base class

```python
    def quote(self, name: str) -> str:               # names in backticks
        return "`" + name.replace("`", "``") + "`"

    def boolean(self, value: bool) -> str:           # booleans as 1 and 0
        return "1" if value else "0"

    def binary(self, value: bytes) -> str:           # binary values as X'00ff'
        return f"X'{value.hex()}'"

    def table_suffix(self, options: set[str]) -> list[str]:
        return ["ENGINE = InnoDB", "DEFAULT CHARSET = utf8mb4"]

    def index_algorithm(self, algorithm: str) -> str:
        if algorithm.lower() not in ("btree", "hash"):
            raise MigrationError(f"MyDB has no '{algorithm}' indexes.")
        return algorithm.upper()

    def comments(self, definition: Table, table: str) -> None:   # the table comment
        if definition.table_comment is not None:
            self.execute(f"ALTER TABLE {self.quote(table)} COMMENT = {self.string(definition.table_comment)}")

    def sync_auto_increment_sql(self, table: str, column: str) -> list[str]:
        # after rows inserted with their own id; used by Schema.sync_auto_increment and db:export
        return []   # MyDB, like SQLite, restarts from the highest value on its own
```

`literal()` (Python values written as SQL in defaults, in `db:export` and in `--pretend
--output`) uses `string()`, `boolean()`, `binary()` and `expression()`: overriding these is
usually enough.

### Registering it

```python
from remige.modules.database import Schema

Schema.register_dialect("mydb", MyDbDialect)
```

From here:

```python title="database/migrations/2026_12_11_090000_create_orders_table.py"
class CreateOrdersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("orders") as table:
            table.id()
            table.string("code", 20).unique()
            table.boolean("paid").default(False)
```

becomes, on MyDB:

```sql
CREATE TABLE `orders` (
    `id` BIGINT AUTO_INCREMENT PRIMARY KEY,
    `code` VARCHAR(20) NOT NULL,
    `paid` BOOLEAN NOT NULL DEFAULT 0
) ENGINE = InnoDB, DEFAULT CHARSET = utf8mb4
CREATE UNIQUE INDEX `orders_code_unique` ON `orders` (`code`)
```

And these work too:

```text
$ remige migrate --pretend --output install-mydb.sql --dialect mydb    # from SQLite or PostgreSQL
$ remige db:export move.sql --dialect mydb                             # schema and data for MyDB
```

### Transactions

If MyDB, like MySQL, **does not roll back schema changes** (`CREATE`/`ALTER TABLE` perform an
implicit commit), a migration that fails halfway leaves behind the changes made up to that
point. Remige cannot prevent this: say so in your dialect's documentation and recommend small
migrations, one change each.

## 5. Step 3: reading tables (import and export)

For `db:export`, `schema:import` and `make:seeder --from-table` the dialect must be able to
**read** an existing table and describe it with a `TableInfo`:

```python
from remige.modules.database.schema import CheckInfo, ColumnInfo, ForeignKeyInfo, IndexInfo, TableInfo
```

| Class | What it describes |
|---|---|
| `TableInfo(name, columns, primary, primary_name, indexes, foreign_keys, checks, comment)` | the table |
| `ColumnInfo(name, sql_type, nullable, default, auto_increment, generated, collation, comment)` | a column: the type as it appears in the catalog, the default **as SQL** (`'draft'`, `0`, `CURRENT_TIMESTAMP`) |
| `IndexInfo(name, columns, unique, where, algorithm)` | an index: columns (names, or `Expression` for expressions), condition, method |
| `ForeignKeyInfo(name, columns, on_table, on_columns, on_delete, on_update)` | a foreign key; actions in lowercase, `None` for the default one |
| `CheckInfo(name, expression)` | a `CHECK` constraint, without the surrounding `CHECK (...)` |

The dialect implements three methods:

```python
    # schema/dialects/mydb/dialect.py
    def inspect(self, table: str) -> TableInfo:
        return inspection.inspect_table(self.reader, table)

    def abstract_type(self, column: ColumnInfo) -> tuple[str, dict[str, Any]]:
        return inspection.abstract_type(column)

    def portable_expression(self, sql: str) -> str:   # optional
        return sql
```

- **`inspect(table)`** reads from the catalog. On MyDB, from `information_schema`:

  ```python
  # schema/dialects/mydb/inspection.py
  def inspect_table(reader: Connection, table: str) -> TableInfo:
      rows = reader.fetch_all(
          "SELECT column_name, column_type, is_nullable, column_default, extra, column_comment "
          "FROM information_schema.columns WHERE table_schema = database() AND table_name = %s "
          "ORDER BY ordinal_position",
          (table,),
      )
      if not rows:
          raise MigrationError(f"The table '{table}' doesn't exist.")
      info = TableInfo(table)
      for row in rows:
          info.columns.append(
              ColumnInfo(
                  row["column_name"],
                  row["column_type"],                       # e.g. "varchar(80)", "decimal(10,2)"
                  nullable=row["is_nullable"] == "YES",
                  default=_default_sql(row["column_default"]),
                  auto_increment="auto_increment" in row["extra"],
                  comment=row["column_comment"] or None,
              )
          )
      info.primary = [
          row["column_name"]
          for row in reader.fetch_all(
              "SELECT column_name FROM information_schema.key_column_usage "
              "WHERE table_schema = database() AND table_name = %s AND constraint_name = 'PRIMARY' "
              "ORDER BY ordinal_position",
              (table,),
          )
      ]
      # ... indexes from information_schema.statistics, foreign keys from
      #     information_schema.referential_constraints + key_column_usage, CHECKs from check_constraints
      return info
  ```

- **`abstract_type(column)`** recognizes the type: from the catalog type to the `Table` type with
  its parameters. Anything it doesn't recognize comes back as `("custom", {"sql_type": ...})`,
  which stays as it is.

  ```python
  def abstract_type(column: ColumnInfo) -> tuple[str, dict[str, Any]]:
      sql_type = column.sql_type.lower()
      if column.auto_increment:
          return ("big_increments" if sql_type.startswith("bigint") else "increments"), {}
      if match := re.fullmatch(r"varchar\((\d+)\)", sql_type):
          return "string", {"length": int(match.group(1))}
      if match := re.fullmatch(r"decimal\((\d+),(\d+)\)", sql_type):
          return "decimal", {"precision": int(match.group(1)), "scale": int(match.group(2))}
      if sql_type in ("tinyint(1)", "boolean"):
          return "boolean", {}
      simple = {"int": "integer", "bigint": "big_integer", "text": "text", "json": "json",
                "date": "date", "datetime": "datetime", "double": "float", "blob": "binary"}
      if sql_type in simple:
          return simple[sql_type], {}
      return "custom", {"sql_type": column.sql_type}
  ```

  The `boolean` type matters for data too: `db:export` writes the values of those columns as
  booleans (MyDB, like SQLite, returns 1 and 0).

- **`portable_expression(sql)`** rewrites an expression read from MyDB (from a `CHECK`, an index,
  a generated column) for another database, removing whatever exists only on MyDB. It is used
  only when the SQL goes to a different database. PostgreSQL, for example, removes `::text`
  casts.

With these, `reflect(dialect.inspect("orders"), dialect)` gives the `Table` that recreates
`orders`, and from there go `schema:import` (which writes it as Python) and `db:export --dialect`
(which has another dialect write it). The most useful test is exactly this: create tables with
the schema builder, read them, recreate them with `reflect` in another database (or schema) and
compare the two `inspect()` results. They must be identical.

## 6. Step 4: `schema:dump`

`remige schema:dump` saves the schema with the database's own tool (`pg_dump`, `mysqldump`) and
`migrate` loads it back into an empty database. Two methods in the dialect are enough, modeled on
`PostgresDialect` (which uses `pg_dump` and `psql`):

```python title="app/database/my_db_dialect.py"
class MyDbDialect(Dialect):
    name = "mydb"   # the name in files: mydb-schema.sql, -- remige: dialect=mydb

    def dump_schema(self, url: str) -> str:
        """The schema (no data) as SQL: e.g. `mysqldump --no-data`."""

    def load_schema(self, url: str, sql: str, file: str) -> None:
        """Runs the schema file in a single transaction: e.g. with the `mysql` client."""

    def schema_table(self, table: str) -> str:
        """Optional: the name of the migrations table in the file's INSERTs."""
        return table
```

Without them, `schema:dump` says the database is not supported; everything else works.

## 7. Step 5: tests

As for the built-in dialects:

- **unit tests**, in `tests/modules/database/schema/dialects/mydb/`, **without a server**: the
  dialect receives a fake connection that records the SQL and answers reads with prepared
  values. It's the pattern of `FintoPostgres` in `tests/modules/database/schema/conftest.py`:

  ```python
  def test_creates_a_table_with_a_unique_index() -> None:
      db = FintoPostgres()
      schema = Schema(db, "mydb")
      with schema.create("orders") as table:
          table.id()
          table.string("code", 20).unique()
      assert db.sql == [
          "CREATE TABLE `orders` (\n    `id` BIGINT AUTO_INCREMENT PRIMARY KEY,\n"
          "    `code` VARCHAR(20) NOT NULL\n) ENGINE = InnoDB, DEFAULT CHARSET = utf8mb4",
          "CREATE UNIQUE INDEX `orders_code_unique` ON `orders` (`code`)",
      ]
  ```

  For `inspect()` the fake connection returns catalog rows
  (`tests/modules/database/schema/dialects/postgres/test_inspection.py` does this).

- **integration tests**, in `tests/integration/`, against a real MyDB in Docker: migrations with
  the schema builder, `inspect` + `reflect` recreating the same tables, `db:export --dialect` to
  and from SQLite, `db.insert/update/delete` with the driver's placeholder. The model is
  `tests/integration/test_postgres_data.py`.

## 8. The complete provider

In your project, the driver and the dialect are registered together, in a provider:

```python title="providers/my_db_provider.py"
# app/providers/mydb.py
from remige import ServiceProvider
from remige.modules.database import Database, Schema

from app.database.mydb import MyDbDialect, connect_mydb


class MyDbProvider(ServiceProvider):
    def register(self) -> None:
        Database.register_driver(
            "mydb",
            connect_mydb,
            requires=("mydb_driver", "pip install mydb-driver"),
            placeholder="%s",
        )
        Schema.register_dialect("mydb", MyDbDialect)
```

```python
# bootstrap/app.py
from app.providers.mydb import MyDbProvider
from providers.app_provider import AppProvider
from remige import Application, DatabaseProvider

ENABLED_PROVIDERS = [
    MyDbProvider,      # before DatabaseProvider
    DatabaseProvider,
    AppProvider,
]

app = Application(providers=ENABLED_PROVIDERS)
```

The provider goes **before** `DatabaseProvider`, which checks `DATABASE_URL` and the driver at
startup.

## 9. Checklist

- [ ] `Database.register_driver("mydb", ..., placeholder=...)` with the driver's placeholder
- [ ] `types`: an SQL type for **every** abstract type (see `PostgresDialect.types`)
- [ ] `has_table`, `columns`, `tables` from the `reader`
- [ ] `column_sql`: type, auto-increment, generated columns, `NOT NULL`, default, `enum`
- [ ] one `_<kind>` method for each operation
- [ ] `quote`, `boolean`, `binary`, `string` if they differ from SQLite/PostgreSQL
- [ ] `sync_auto_increment_sql` if the counter doesn't restart on its own after hand-written ids
- [ ] `Schema.register_dialect("mydb", MyDbDialect)`
- [ ] (import/export) `inspect`, `abstract_type`, and `portable_expression` if needed
- [ ] `name = "mydb"`: the database name in SQL files
- [ ] (optional) `dump_schema` and `load_schema` for `schema:dump`
- [ ] unit tests with a fake connection; integration tests with the real database
- [ ] a line in `README.md` and in `CHANGELOG.md`
