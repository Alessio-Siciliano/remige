# Aggiungere un database SQL

Remige include SQLite e PostgreSQL. Questa guida mostra come aggiungerne un altro, passo per
passo, con un esempio completo: un database immaginario **MioDB** (simile a MySQL), con URL
`miodb://utente:password@host/nome`.

Prima leggi [Com'è fatto il modulo database](database.md), almeno le sezioni su
[`Table`](database.md#4-cosa-fa-la-table) e [`Dialect`](database.md#5-cosa-fa-il-dialect): qui si
scrive un `Dialect`.

## Indice

1. [Cosa serve, e per cosa](#1-cosa-serve-e-per-cosa)
2. [Dove si scrive](#2-dove-si-scrive)
3. [Passo 1: il driver](#3-passo-1-il-driver)
4. [Passo 2: il dialetto](#4-passo-2-il-dialetto)
5. [Passo 3: leggere le tabelle (import ed export)](#5-passo-3-leggere-le-tabelle-import-ed-export)
6. [Passo 4: `schema:dump`](#6-passo-4-schemadump)
7. [Passo 5: i test](#7-passo-5-i-test)
8. [Il provider completo](#8-il-provider-completo)
9. [Lista di controllo](#9-lista-di-controllo)

## 1. Cosa serve, e per cosa

Ogni passo sblocca qualcosa; solo i primi due sono necessari per lavorare con le migrazioni.

| Passo | Cosa scrivi | Cosa funziona dopo |
|---|---|---|
| 1. driver | una funzione che apre la connessione, `Database.register_driver(...)` | `Connection`, transazioni, `db.insert/update/delete`, migrazioni e seeder scritti con `db.execute(...)` |
| 2. dialetto | una sottoclasse di `Dialect`, `Schema.register_dialect(...)` | `self.schema` nelle migrazioni e nei seeder, `migrate:fresh`, `migrate --pretend --output --dialect miodb` |
| 3. lettura | `inspect()` e `abstract_type()` nel dialetto | `db:export`, `schema:import`, `make:seeder --from-table`, `db:export --dialect` **da** MioDB verso gli altri |
| 4. dump | `dump_schema()` e `load_schema()` nel dialetto | `schema:dump` e il caricamento dello schema in `migrate` |
| 5. test | test unitari con una connessione finta, test d'integrazione con MioDB in Docker | la certezza che funzioni |

Senza il passo 3, `db:export --dialect miodb` funziona già (scrivere SQL **per** MioDB usa solo
il passo 2); serve per leggere **da** MioDB.

## 2. Dove si scrive

**In Remige** (per includere il database nel framework), una cartella per database, con gli
stessi nomi delle altre:

```
src/remige/modules/database/schema/dialects/miodb/
├── __init__.py          esporta MioDbDialect
├── dialect.py           MioDbDialect(Dialect): tipi, colonne, modifiche, schema:dump (passo 4)
└── inspection.py        legge una tabella dal catalogo di MioDB (passo 3)

tests/modules/database/schema/dialects/miodb/
├── test_dialect.py
└── test_inspection.py
```

e il dialetto si aggiunge al dizionario `Schema.dialects` in `schema/schema.py`, il driver in
`database.py` accanto a `connect_sqlite` e `connect_postgres`.

**Nel tuo progetto** (senza toccare Remige) il dialetto può stare dove vuoi, per esempio
`app/database/miodb.py`, e si registra da un provider (vedi il [passo finale](#8-il-provider-completo)).

## 3. Passo 1: il driver

Il driver è una funzione che riceve l'URL e restituisce una connessione **DB-API 2.0** (PEP 249):
un oggetto con `cursor()`, `commit()`, `rollback()`, `close()`. Quasi ogni database ha un
pacchetto Python che la fornisce.

```python
from urllib.parse import urlsplit

from remige.modules.database import Database


def connect_miodb(url: str):
    import miodb_driver                          # importato qui: serve solo se lo usi

    parti = urlsplit(url)
    connessione = miodb_driver.connect(
        host=parti.hostname,
        port=parti.port or 3306,
        user=parti.username,
        password=parti.password,
        database=parti.path.lstrip("/"),
    )
    connessione.autocommit(False)                # Remige gestisce le transazioni
    return connessione


Database.register_driver(
    "miodb",
    connect_miodb,
    requires=("miodb_driver", "pip install miodb-driver"),
    placeholder="%s",
)
```

- **`placeholder`** è il segnaposto dei parametri del driver: `"?"` (`paramstyle = "qmark"`,
  come sqlite3 e pyodbc) o `"%s"` (`"format"`, come psycopg e pymysql). Lo trovi nella
  documentazione del driver o in `miodb_driver.paramstyle`. Lo usano `db.insert`, `db.update`,
  `db.delete` e `migrate --pretend`, quindi deve essere giusto.
- **`requires`** fa controllare all'avvio che il pacchetto sia installato, con un messaggio che
  dice come installarlo.
- Facoltativi: `async_driver=` per `AsyncConnection`, `pool=`/`async_pool=` per `DB_POOL=true`.

Da qui funziona già:

```text
$ DATABASE_URL=miodb://app:segreto@localhost/app remige migrate
```

con migrazioni che usano `db.execute(...)`, e i seeder. `self.schema` invece risponde: *"Lo
schema builder non ha un dialetto per il database 'miodb'"*.

## 4. Passo 2: il dialetto

Il dialetto traduce la `Table` (quello che la migrazione **vuole**) nell'SQL di MioDB. La classe
base `Dialect` fa già la parte comune: la `CREATE TABLE`, l'ordine delle modifiche, i default, i
vincoli `CHECK`, le chiavi esterne come vincoli di tabella, gli indici. La sottoclasse dice cosa
cambia.

### Il minimo

```python
from typing import ClassVar

from remige.modules.database import Column, Dialect, Operation


class MioDbDialect(Dialect):
    """Lo schema builder su MioDB."""

    # il nome del database nei file SQL (-- remige: dialect=miodb, miodb-schema.sql)
    name = "miodb"

    # 1. i tipi: dal tipo astratto della Table al tipo SQL.
    #    {length}, {precision}, {scale} vengono dai parametri; {fsp} è la precisione dei secondi.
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

    # 2. leggere il catalogo: dal `reader`, non da `db` (in --pretend sono diversi)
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

    # 3. la definizione di una colonna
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

    # 4. le modifiche: un metodo `_<kind>` per ogni Operation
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

I `kind` delle operazioni sono quelli elencati in [database.md](database.md#5-cosa-fa-il-dialect):
se ne manca uno, la migrazione che lo usa fallisce con un `AttributeError` che ne dice il nome.

### Dove MioDB è diverso: si sovrascrive la base

```python
    def quote(self, name: str) -> str:               # i nomi tra apici inversi
        return "`" + name.replace("`", "``") + "`"

    def boolean(self, value: bool) -> str:           # i booleani come 1 e 0
        return "1" if value else "0"

    def binary(self, value: bytes) -> str:           # i binari come X'00ff'
        return f"X'{value.hex()}'"

    def table_suffix(self, options: set[str]) -> list[str]:
        return ["ENGINE = InnoDB", "DEFAULT CHARSET = utf8mb4"]

    def index_algorithm(self, algorithm: str) -> str:
        if algorithm.lower() not in ("btree", "hash"):
            raise MigrationError(f"MioDB non ha indici '{algorithm}'.")
        return algorithm.upper()

    def comments(self, definition: Table, table: str) -> None:   # il commento della tabella
        if definition.table_comment is not None:
            self.execute(f"ALTER TABLE {self.quote(table)} COMMENT = {self.string(definition.table_comment)}")

    def sync_auto_increment_sql(self, table: str, column: str) -> list[str]:
        # dopo righe inserite con il loro id; serve a Schema.sync_auto_increment e a db:export
        return []   # MioDB, come SQLite, riparte da solo dal valore più alto
```

`literal()` (i valori Python scritti come SQL nei default, in `db:export` e in `--pretend
--output`) usa `string()`, `boolean()`, `binary()` ed `expression()`: di solito basta sovrascrivere
questi.

### Registrarlo

```python
from remige.modules.database import Schema

Schema.register_dialect("miodb", MioDbDialect)
```

Da qui:

```python
class CreateOrdersTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("orders") as table:
            table.id()
            table.string("codice", 20).unique()
            table.boolean("pagato").default(False)
```

diventa, su MioDB:

```sql
CREATE TABLE `orders` (
    `id` BIGINT AUTO_INCREMENT PRIMARY KEY,
    `codice` VARCHAR(20) NOT NULL,
    `pagato` BOOLEAN NOT NULL DEFAULT 0
) ENGINE = InnoDB, DEFAULT CHARSET = utf8mb4
CREATE UNIQUE INDEX `orders_codice_unique` ON `orders` (`codice`)
```

E funzionano anche:

```text
$ remige migrate --pretend --output install-miodb.sql --dialect miodb    # da SQLite o PostgreSQL
$ remige db:export trasloco.sql --dialect miodb                          # schema e dati per MioDB
```

### Le transazioni

Se MioDB, come MySQL, **non annulla le modifiche allo schema** in un rollback (`CREATE`/`ALTER
TABLE` fanno un commit implicito), una migrazione fallita a metà lascia le modifiche fatte fino
a lì. Remige non può evitarlo: scrivilo nella documentazione del tuo dialetto e consiglia
migrazioni piccole, una modifica ciascuna.

## 5. Passo 3: leggere le tabelle (import ed export)

Per `db:export`, `schema:import` e `make:seeder --from-table` il dialetto deve saper **leggere**
una tabella esistente e descriverla con una `TableInfo`:

```python
from remige.modules.database.schema import CheckInfo, ColumnInfo, ForeignKeyInfo, IndexInfo, TableInfo
```

| Classe | Cosa descrive |
|---|---|
| `TableInfo(name, columns, primary, primary_name, indexes, foreign_keys, checks, comment)` | la tabella |
| `ColumnInfo(name, sql_type, nullable, default, auto_increment, generated, collation, comment)` | una colonna: il tipo com'è nel catalogo, il default **come SQL** (`'bozza'`, `0`, `CURRENT_TIMESTAMP`) |
| `IndexInfo(name, columns, unique, where, algorithm)` | un indice: colonne (nomi, o `Expression` per le espressioni), condizione, metodo |
| `ForeignKeyInfo(name, columns, on_table, on_columns, on_delete, on_update)` | una chiave esterna; le azioni in minuscolo, `None` per quella di default |
| `CheckInfo(name, expression)` | un vincolo `CHECK`, senza `CHECK (...)` intorno |

Il dialetto implementa tre metodi:

```python
    # schema/dialects/miodb/dialect.py
    def inspect(self, table: str) -> TableInfo:
        return inspection.inspect_table(self.reader, table)

    def abstract_type(self, column: ColumnInfo) -> tuple[str, dict[str, Any]]:
        return inspection.abstract_type(column)

    def portable_expression(self, sql: str) -> str:   # facoltativo
        return sql
```

- **`inspect(table)`** legge dal catalogo. Su MioDB, da `information_schema`:

  ```python
  # schema/dialects/miodb/inspection.py
  def inspect_table(reader: Connection, table: str) -> TableInfo:
      rows = reader.fetch_all(
          "SELECT column_name, column_type, is_nullable, column_default, extra, column_comment "
          "FROM information_schema.columns WHERE table_schema = database() AND table_name = %s "
          "ORDER BY ordinal_position",
          (table,),
      )
      if not rows:
          raise MigrationError(f"La tabella '{table}' non esiste.")
      info = TableInfo(table)
      for row in rows:
          info.columns.append(
              ColumnInfo(
                  row["column_name"],
                  row["column_type"],                       # es. "varchar(80)", "decimal(10,2)"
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
      # ... indici da information_schema.statistics, chiavi esterne da
      #     information_schema.referential_constraints + key_column_usage, CHECK da check_constraints
      return info
  ```

- **`abstract_type(column)`** riconosce il tipo: dal tipo del catalogo al tipo della `Table` con i
  suoi parametri. Quello che non riconosce torna `("custom", {"sql_type": ...})`, che resta
  com'è.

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

  Il tipo `boolean` conta anche per i dati: `db:export` scrive come booleani i valori di quelle
  colonne (MioDB, come SQLite, restituisce 1 e 0).

- **`portable_expression(sql)`** riscrive un'espressione letta da MioDB (di un `CHECK`, di un
  indice, di una colonna calcolata) per un altro database, togliendo quello che esiste solo su
  MioDB. È usato solo quando l'SQL va a un database diverso. PostgreSQL, per esempio, toglie i
  cast `::text`.

Con questi, `reflect(dialect.inspect("orders"), dialect)` dà la `Table` che ricrea `orders`, e
da lì passano `schema:import` (che la scrive in Python) e `db:export --dialect` (che la fa
scrivere a un altro dialetto). Il test più utile è proprio questo: crea tabelle con lo schema
builder, leggile, ricreale con `reflect` in un altro database (o schema) e confronta le due
`inspect()`. Deve risultare uguale.

## 6. Passo 4: `schema:dump`

`remige schema:dump` salva lo schema con lo strumento del database (`pg_dump`, `mysqldump`) e
`migrate` lo ricarica su un database vuoto. Bastano due metodi nel dialetto, sul modello di
`PostgresDialect` (che usa `pg_dump` e `psql`):

```python
class MioDbDialect(Dialect):
    name = "miodb"   # il nome nei file: miodb-schema.sql, -- remige: dialect=miodb

    def dump_schema(self, url: str) -> str:
        """Lo schema (senza dati) come SQL: es. `mysqldump --no-data`."""

    def load_schema(self, url: str, sql: str, file: str) -> None:
        """Esegue il file dello schema in un'unica transazione: es. con il client `mysql`."""

    def schema_table(self, table: str) -> str:
        """Facoltativo: il nome della tabella delle migrazioni negli INSERT del file."""
        return table
```

Senza, `schema:dump` dice che il database non è supportato; tutto il resto funziona.

## 7. Passo 5: i test

Come per i dialetti inclusi:

- **test unitari**, in `tests/modules/database/schema/dialects/miodb/`, **senza un server**: il
  dialetto riceve una connessione finta che registra l'SQL e risponde alle letture con valori
  preparati. È lo schema di `FintoPostgres` in `tests/modules/database/schema/conftest.py`:

  ```python
  def test_crea_una_tabella_con_un_indice_unico() -> None:
      db = FintoPostgres()
      schema = Schema(db, "miodb")
      with schema.create("orders") as table:
          table.id()
          table.string("codice", 20).unique()
      assert db.sql == [
          "CREATE TABLE `orders` (\n    `id` BIGINT AUTO_INCREMENT PRIMARY KEY,\n"
          "    `codice` VARCHAR(20) NOT NULL\n) ENGINE = InnoDB, DEFAULT CHARSET = utf8mb4",
          "CREATE UNIQUE INDEX `orders_codice_unique` ON `orders` (`codice`)",
      ]
  ```

  Per `inspect()` la connessione finta restituisce le righe del catalogo
  (`tests/modules/database/schema/dialects/postgres/test_inspection.py` fa così).

- **test d'integrazione**, in `tests/integration/`, su un MioDB vero in Docker: migrazioni con lo
  schema builder, `inspect` + `reflect` che ricreano le stesse tabelle, `db:export --dialect` da e
  verso SQLite, `db.insert/update/delete` con il segnaposto del driver. Il modello è
  `tests/integration/test_postgres_dati.py`.

## 8. Il provider completo

Nel tuo progetto, driver e dialetto si registrano insieme, in un provider:

```python
# app/providers/miodb.py
from remige import ServiceProvider
from remige.modules.database import Database, Schema

from app.database.miodb import MioDbDialect, connect_miodb


class MioDbProvider(ServiceProvider):
    def register(self) -> None:
        Database.register_driver(
            "miodb",
            connect_miodb,
            requires=("miodb_driver", "pip install miodb-driver"),
            placeholder="%s",
        )
        Schema.register_dialect("miodb", MioDbDialect)
```

```python
# bootstrap/app.py
from remige import Application
from remige.modules import DEFAULT_PROVIDERS

from app.providers.miodb import MioDbProvider

app = Application(providers=[MioDbProvider, *DEFAULT_PROVIDERS])
```

Il provider va **prima** di `DatabaseProvider`, che all'avvio controlla `DATABASE_URL` e il driver.

## 9. Lista di controllo

- [ ] `Database.register_driver("miodb", ..., placeholder=...)` con il segnaposto del driver
- [ ] `types`: un tipo SQL per **ogni** tipo astratto (vedi `PostgresDialect.types`)
- [ ] `has_table`, `columns`, `tables` dal `reader`
- [ ] `column_sql`: tipo, auto-incremento, colonne calcolate, `NOT NULL`, default, `enum`
- [ ] un metodo `_<kind>` per ogni operazione
- [ ] `quote`, `boolean`, `binary`, `string` se diversi da SQLite/PostgreSQL
- [ ] `sync_auto_increment_sql` se il contatore non riparte da solo dopo id scritti a mano
- [ ] `Schema.register_dialect("miodb", MioDbDialect)`
- [ ] (import/export) `inspect`, `abstract_type`, eventualmente `portable_expression`
- [ ] `name = "miodb"`: il nome del database nei file SQL
- [ ] (facoltativo) `dump_schema` e `load_schema` per `schema:dump`
- [ ] test unitari con una connessione finta; test d'integrazione con il database vero
- [ ] una riga in `README.md` e in `CHANGELOG.md`
