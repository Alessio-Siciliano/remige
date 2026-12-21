"""The :class:`Migrator`: runs, rolls back and lists the migrations, and creates new ones."""

from __future__ import annotations

import importlib.util
import inspect
import sqlite3
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager, nullcontext
from datetime import datetime
from pathlib import Path

from ....config import Config
from ....exceptions import DataTransferError, MigrationError
from ..connection import Connection, Params
from ..data import script
from ..data.script import SqlRecorder
from ..database import Database, identifiers_only
from ..errors import IntegrityError, NotNullViolation, UniqueViolation
from ..schema import Schema
from ..schema.dialects import Dialect
from ..schema.dialects.sqlite import foreign_keys_suspended
from ..schema.inspection import dependency_order
from ..schema.reflect import portable, read_tables, reflect
from .generator import MigrationCreator, MigrationGenerator
from .migration import NAME, Migration, MigrationRepository, MigrationStatus


class Migrator:
    """Runs, rolls back and lists the migrations. Ask for it in the constructor, like any service."""

    def __init__(self, db: Connection, config: Config, database: Database) -> None:
        self.db = db
        self.database = database
        self.path = config.get_path("MIGRATIONS_PATH", "database/migrations")
        self.schema_path = config.get_path("SCHEMA_PATH", "database/schema")
        self.stubs_path = config.get_path("STUBS_PATH", "stubs")
        self.repository = MigrationRepository(
            db, database.scheme, config.get_str("MIGRATIONS_TABLE", "migrations")
        )
        #: the schema file loaded by the last :meth:`migrate`, if there was one.
        self.loaded_schema: Path | None = None

    # -- reading ----------------------------------------------------------

    def files(self) -> dict[str, Path]:
        """The migrations in the folder, in the order they run: ``{name: path}``."""
        if not self.path.is_dir():
            return {}
        found: dict[str, Path] = {}
        for file in sorted(self.path.glob("*.py")):
            if file.name.startswith("_"):
                continue
            if not NAME.fullmatch(file.stem):
                raise MigrationError(f"Invalid migration name: '{file.name}'. Use letters, digits and '_'.")
            found[file.stem] = file
        return found

    @property
    def table(self) -> str:
        """The table that records the migrations that ran (``MIGRATIONS_TABLE``)."""
        return self.repository.table

    def ran(self) -> dict[str, int]:
        """The migrations that already ran: ``{name: batch}``. Writes nothing to the database."""
        return self.repository.ran()

    def pending(self) -> list[str]:
        """The migrations that haven't run yet, in order."""
        ran = self.ran()
        return [name for name in self.files() if name not in ran]

    def status(self) -> list[MigrationStatus]:
        """All the migrations, ran and pending."""
        ran = self.ran()
        names = sorted({*self.files(), *ran})
        return [MigrationStatus(name, ran.get(name)) for name in names]

    # -- running ----------------------------------------------------------

    def migrate(self, step: bool = False) -> list[str]:
        """Runs the pending migrations and returns their names.

        Args:
            step: if ``True`` each migration gets its own batch, so ``rollback`` undoes them
                one at a time (``migrate --step``). By default they form a single batch.

        On an empty database it loads the schema file first, if there is one (see :meth:`dump`).
        """
        self.loaded_schema = self._load_schema()
        self.repository.create()
        pending = self.pending()
        if not pending:
            return []
        batch = max(self.ran().values(), default=0) + 1
        files = self.files()
        for name in pending:
            self._run(name, files[name], "up", self.repository.log_sql(name, batch))
            if step:
                batch += 1
        return pending

    def rollback(self, steps: int | None = None) -> list[str]:
        """Rolls back migrations that already ran, newest first, and returns their names.

        Args:
            steps: ``None`` rolls back the last batch; a number rolls back the last ``steps``
                migrations, whatever their batch (``migrate:rollback --step N``).
        """
        return self._undo(self._to_roll_back(steps))

    def reset(self) -> list[str]:
        """Rolls back all the migrations that ran (``migrate:reset``)."""
        ran = self.ran()
        return self._undo(sorted(ran, key=lambda name: (ran[name], name), reverse=True))

    def refresh(self, steps: int | None = None) -> tuple[list[str], list[str]]:
        """Rolls back the migrations (all of them, or the last ``steps``) and runs them again
        (``migrate:refresh``).

        Returns:
            ``(rolled back, ran)``.
        """
        undone = self.reset() if steps is None else self.rollback(steps)
        return undone, self.migrate()

    def fresh(self) -> tuple[list[str], list[str]]:
        """Drops **all the tables** of the database and runs the migrations again (``migrate:fresh``).

        It doesn't use the ``down()`` methods: it's the quickest way to start over in development.

        Returns:
            ``(dropped tables, migrations that ran)``.
        """
        dropped = self._drop_all_tables()
        return dropped, self.migrate()

    # -- dry run (--pretend) ----------------------------------------------

    def pretend_migrate(self, dialect: str | None = None) -> list[tuple[str, list[str]]]:
        """The SQL that :meth:`migrate` would run, without running it: ``[(migration, [sql])]``.

        On SQLite the migrations run on an in-memory copy of the schema, without the data:
        the SQL is exactly what would run (including the schema builder's table rebuilds)
        and reads return empty results. On other databases the queries are only recorded
        and reads return empty results.

        Args:
            dialect: the SQL of another database (``postgresql``, ``sqlite``): all the
                migrations, as on an empty database. See :meth:`migrate_script`.
        """
        return [(name, _text(statements)) for name, statements in self._pretend_migrate(dialect)]

    def pretend_rollback(self, steps: int | None = None) -> list[tuple[str, list[str]]]:
        """The SQL that :meth:`rollback` would run, without running it."""
        return [(name, _text(statements)) for name, statements in self._pretend_rollback(steps)]

    def migrate_script(self, dialect: str | None = None) -> str:
        """An SQL file that does what :meth:`migrate` would do: to run with ``psql``,
        ``sqlite3`` or ``remige db:import`` (``migrate --pretend --output FILE``).

        It also contains the migrations table and the rows that record them, so after
        running it ``remige migrate:status`` shows them as ran.

        Args:
            dialect: for another database: the file creates everything from scratch, like
                ``migrate`` on an empty database (e.g. the PostgreSQL install script
                written from a development setup on SQLite).
        """
        scheme = dialect or self.database.scheme
        ran = {} if not Schema.same_database(scheme, self.database.scheme) else self.ran()
        batch = max(ran.values(), default=0) + 1
        sections = [
            (name, [*statements, (self.repository.log_sql(name, batch), ())])
            for name, statements in self._pretend_migrate(dialect)
        ]
        return self._script(scheme, "migrate", sections, setup=[self.repository.create_sql()])

    def rollback_script(self, steps: int | None = None) -> str:
        """An SQL file that does what :meth:`rollback` would do (``rollback --pretend --output``)."""
        sections = [
            (name, [*statements, (self.repository.delete_sql(name), ())])
            for name, statements in self._pretend_rollback(steps)
        ]
        return self._script(self.database.scheme, "migrate:rollback", sections)

    # -- schema -----------------------------------------------------------

    @property
    def schema_file(self) -> Path:
        """The schema file of this database, e.g. ``database/schema/sqlite-schema.sql``."""
        return self.schema_path / f"{Schema.database_name(self.database.scheme)}-schema.sql"

    def dump(self, prune: bool = False) -> tuple[Path, list[str]]:
        """Saves the current schema and the migrations that ran in :attr:`schema_file`.

        Args:
            prune: deletes the files of the migrations that already ran: from now on they're in
                the schema.

        Returns:
            ``(schema file, deleted migrations)``.
        """
        ran = self.ran()
        content = Schema(self.db, self.database.scheme).dump(self.database.url, self.table, ran)
        self.schema_path.mkdir(parents=True, exist_ok=True)
        self.schema_file.write_text(content, encoding="utf-8")
        pruned: list[str] = []
        if prune:
            for name, file in self.files().items():
                if name in ran:
                    file.unlink()
                    pruned.append(name)
        return self.schema_file, pruned

    # -- creating ---------------------------------------------------------

    def make(self, name: str, now: datetime | None = None) -> Path:
        """Creates the file of a new migration, e.g. ``make("create_users_table")``.

        It picks the template from the name: see :class:`MigrationCreator`.
        """
        return MigrationCreator(self.path, self.stubs_path).create(name, now)

    def generate(
        self,
        name: str = "import_schema",
        tables: Sequence[str] | None = None,
        file: Path | None = None,
        dialect: str | None = None,
        now: datetime | None = None,
    ) -> tuple[Path, list[str], bool]:
        """Writes a migration that creates tables that already exist (``remige schema:import``).

        Args:
            name: the name of the migration.
            tables: only these tables (default: all of them, except the migrations table).
            file: the tables are in this SQL file, not in the database (e.g. a schema
                written by hand or from another project).
            dialect: which database ``file`` is written for (default: the one in its
                header, or the connection's).

        The tables read from the database are already there: the migration is recorded as
        ran, so ``migrate`` doesn't try to create them again. The one written from a file isn't.

        Returns:
            ``(migration file, tables, recorded as ran)``.
        """
        if file is None:
            source = Schema(self.db, self.database.scheme).dialect
            infos = read_tables(source, tables, skip=self.table)
        else:
            sql = file.read_text(encoding="utf-8")
            scheme = dialect or script.file_dialect(sql) or self.database.scheme
            with self._load_sql(sql, scheme, str(file)) as source:
                infos = read_tables(source, tables, skip=self.table)
        order = dependency_order(infos)
        definitions = [reflect(portable(infos[table], source), source) for table in order]
        comment = f"The tables {', '.join(order)}: generated by `remige schema:import`."
        content = MigrationGenerator(definitions, comment).source(MigrationCreator.class_name(name))
        path = MigrationCreator(self.path, self.stubs_path).write(name, content, now)
        if file is not None:
            return path, order, False
        self.repository.create()
        batch = max(self.ran().values(), default=0) + 1
        self.db.execute(self.repository.log_sql(path.stem, batch))
        self.db.commit()
        return path, order, True

    @contextmanager
    def _load_sql(self, sql: str, scheme: str, name: str) -> Iterator[Dialect]:
        """Runs ``sql`` where it can be read without touching the database, and gives its dialect.

        SQL for SQLite: in an in-memory database. SQL for the connection's database
        (PostgreSQL): in a temporary schema, inside a transaction rolled back at the end.
        """
        try:
            statements = script.executable(script.split_statements(sql), name)
        except DataTransferError as exc:
            raise MigrationError(str(exc)) from None
        if Schema.same_database(scheme, "sqlite"):
            raw = identifiers_only(sqlite3.connect(":memory:", autocommit=False))
            raw.set_authorizer(_in_memory_only)
            memory = Connection(raw)
            try:
                for statement in statements:
                    memory.execute(statement)
                yield Schema(memory, "sqlite").dialect
            except MigrationError:
                raise
            except Exception as exc:
                if isinstance(exc, sqlite3.DatabaseError) and "authoriz" in str(exc):
                    raise MigrationError(
                        f"{name}: ATTACH, DETACH and VACUUM INTO aren't allowed: the file is read "
                        "in an in-memory database and must not touch other files."
                    ) from None
                raise MigrationError(f"{name}: {exc}") from exc
            finally:
                memory.close()
            return
        if not Schema.same_database(scheme, self.database.scheme):
            current = Schema.database_name(self.database.scheme)
            raise MigrationError(
                f"{name} is SQL for {Schema.database_name(scheme)}: it can only be read on SQLite "
                f"(in memory) or on the connection's database ({current})."
            )
        try:
            self.db.execute("CREATE SCHEMA remige_schema_import")
            self.db.execute("SET LOCAL search_path TO remige_schema_import")
            for statement in statements:
                self.db.execute(statement)
            yield Schema(self.db, self.database.scheme).dialect
        except MigrationError:
            raise
        except Exception as exc:
            raise MigrationError(f"{name}: {exc}") from exc
        finally:
            self.db.rollback()

    # -- internals --------------------------------------------------------

    def _undo(self, names: list[str]) -> list[str]:
        files = self.files()
        for name in names:
            if name not in files:
                raise MigrationError(
                    f"The file of the migration '{name}' no longer exists: it can't be rolled back."
                )
            self._run(name, files[name], "down", self.repository.delete_sql(name))
        return names

    def _to_roll_back(self, steps: int | None) -> list[str]:
        """The migrations to roll back, newest first: the last batch or the last ``steps``."""
        if steps is not None and steps < 1:
            raise ValueError("steps must be at least 1.")
        ran = self.ran()
        newest_first = sorted(ran, key=lambda name: (ran[name], name), reverse=True)
        if steps is None:
            last_batch = max(ran.values(), default=0)
            return [name for name in newest_first if ran[name] == last_batch]
        return newest_first[:steps]

    def _load_schema(self) -> Path | None:
        """On a database without migrations, loads the schema file if it exists."""
        file = self.schema_file
        if not file.is_file() or self.repository.exists():
            return None
        sql = file.read_text(encoding="utf-8")
        Schema(self.db, self.database.scheme).load(self.database.url, sql, str(file))
        return file

    def _drop_all_tables(self) -> list[str]:
        schema = Schema(self.db, self.database.scheme)
        if self.database.scheme not in schema.dialects:
            raise MigrationError(f"migrate:fresh isn't supported for the database '{self.database.scheme}'.")
        try:
            tables = schema.drop_all_tables()
            self.db.commit()
        except Exception as exc:
            self.db.rollback()
            raise MigrationError(f"Couldn't drop the tables: {exc}") from exc
        return tables

    def _run(self, name: str, file: Path, direction: str, record_sql: str) -> None:
        """Runs ``up``/``down`` of a migration and updates the table, in a single transaction."""
        migration = _load(name, file)
        migration.schema = Schema(self.db, self.database.scheme)
        with self._foreign_keys() as check_foreign_keys:
            try:
                getattr(migration, direction)(self.db)
                check_foreign_keys()
                self.db.execute(record_sql)
                self.db.commit()
            except Exception as exc:
                self.db.rollback()
                message = f"The migration '{name}' ({direction}) failed: {exc}{_hint(exc)}"
                raise MigrationError(message) from exc

    def _foreign_keys(self) -> AbstractContextManager[Callable[[], None]]:
        """On SQLite the foreign keys stay suspended during the migration.

        See :func:`foreign_keys_suspended` in ``schema/dialects/sqlite/dialect.py``.
        """
        if self.database.scheme == "sqlite":
            return foreign_keys_suspended(self.db)
        return nullcontext(lambda: None)

    def _pretend_migrate(self, dialect: str | None) -> list[tuple[str, list[tuple[str, Params]]]]:
        files = self.files()
        scheme = dialect or self.database.scheme
        if Schema.same_database(scheme, self.database.scheme):
            names = self.pending()
        else:
            names = list(files)
        return self._pretend([(name, files[name]) for name in names], "up", scheme)

    def _pretend_rollback(self, steps: int | None) -> list[tuple[str, list[tuple[str, Params]]]]:
        names = self._to_roll_back(steps)
        files = self.files()
        missing = [name for name in names if name not in files]
        if missing:
            raise MigrationError(f"The file of the migration '{missing[0]}' no longer exists.")
        return self._pretend([(name, files[name]) for name in names], "down", self.database.scheme)

    def _pretend(
        self, migrations: list[tuple[str, Path]], direction: str, scheme: str
    ) -> list[tuple[str, list[tuple[str, Params]]]]:
        result: list[tuple[str, list[tuple[str, Params]]]] = []
        placeholder = Database.placeholders.get(scheme, self.db.placeholder)
        with self._sandbox(scheme) as (target, reader):
            for name, file in migrations:
                recorder = SqlRecorder(target, placeholder)
                # with no database to read from, reads return empty results (and aren't recorded)
                source = reader or SqlRecorder(placeholder=placeholder)
                try:
                    migration = _load(name, file)
                    migration.schema = Schema(recorder, scheme, reader=source)
                    getattr(migration, direction)(recorder)
                except Exception as exc:
                    raise MigrationError(f"The migration '{name}' ({direction}) failed: {exc}") from exc
                result.append((name, recorder.statements))
        return result

    @contextmanager
    def _sandbox(self, scheme: str) -> Iterator[tuple[Connection | None, Connection | None]]:
        """Where ``--pretend`` runs: ``(connection to run on, connection to read from)``.

        On SQLite, an in-memory copy of the schema (empty if the SQL is for SQLite but the
        database is another one). On other databases nothing runs: the schema builder
        reads from the real database, or (for another database) from nowhere.
        """
        same = Schema.same_database(scheme, self.database.scheme)
        if scheme != "sqlite":
            yield None, (self.db if same else None)
            return
        copy = Connection(identifiers_only(sqlite3.connect(":memory:", autocommit=False)))
        try:
            rows = (
                self.db.fetch_all(
                    "SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL "
                    "AND name NOT LIKE 'sqlite_%' ORDER BY rowid"
                )
                if same
                else []
            )
            for row in rows:
                # virtual tables create their internal tables on their own: skip those
                if not copy.fetch_value("SELECT count(*) FROM sqlite_master WHERE name = ?", (row["name"],)):
                    copy.execute(row["sql"])
            yield copy, copy
        finally:
            copy.close()

    def _script(
        self,
        scheme: str,
        command: str,
        sections: list[tuple[str, list[tuple[str, Params]]]],
        setup: list[str] | None = None,
    ) -> str:
        """The SQL file of ``--pretend --output``: header, transaction, one section per migration."""
        dialect = Schema.dialect_class(scheme)(self.db, self.db)
        sqlite = Schema.same_database(scheme, "sqlite")
        lines = [
            script.header(Schema.database_name(scheme)),
            f"-- remige {command} --pretend --output: "
            f"{len(sections)} {'migration' if len(sections) == 1 else 'migrations'}.",
            "",
        ]
        if sqlite:  # as during migrations: foreign keys suspended (outside the transaction)
            lines.append("PRAGMA foreign_keys = OFF;")
        lines.append("BEGIN;")
        lines.extend(f"{statement};" for statement in setup or [])
        for name, statements in sections:
            lines += ["", script.comment(name)]
            lines.extend(f"{script.inline(sql, params, dialect)};" for sql, params in statements)
        lines += ["", "COMMIT;"]
        if sqlite:
            lines.append("PRAGMA foreign_keys = ON;")
        return "\n".join(lines) + "\n"


def _text(statements: list[tuple[str, Params]]) -> list[str]:
    """The ``--pretend`` queries as text, with the parameters in a comment."""
    return [f"{sql}  -- parameters: {params!r}" if params else sql for sql, params in statements]


def _load(name: str, file: Path) -> Migration:
    """Imports the file and instantiates its subclass of :class:`Migration`."""
    spec = importlib.util.spec_from_file_location(f"remige_migration_{name}", file)
    assert spec is not None and spec.loader is not None  # always true for a .py file
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    classes = [
        obj
        for obj in vars(module).values()
        if inspect.isclass(obj) and issubclass(obj, Migration) and obj.__module__ == module.__name__
    ]
    if len(classes) != 1:
        raise MigrationError(
            f"'{file.name}' must define exactly one subclass of Migration (found: {len(classes)})."
        )
    return classes[0]()


def _hint(exc: Exception) -> str:
    """For an integrity error in a migration, the typical cause and what to do.

    Almost always the constraint is new, and it's the rows already in the table that break it:
    the database message only says which constraint, not why.
    """
    if isinstance(exc, NotNullViolation):
        return (
            " The rows already in the table need a value: give a new column a default(...) or"
            " nullable(); before making a column required with change(), fill in the rows where"
            " it's empty."
        )
    if isinstance(exc, UniqueViolation):
        return (
            " If you're adding a unique constraint or a primary key, the rows already in the table"
            " have repeated values: fix them before adding the constraint."
        )
    if isinstance(exc, IntegrityError):
        return (
            " If you're adding a constraint, the rows already in the table break it: fix them before"
            " adding the constraint."
        )
    return ""


def _in_memory_only(action: int, *details: object) -> int:
    """SQLite authorizer of ``schema:import --file``: the file stays in its in-memory database.

    ``ATTACH DATABASE '/path'`` would create or change a file on the disk (``VACUUM INTO`` goes
    through an ``ATTACH`` too); everything else only touches the in-memory database.
    """
    if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH):
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK
