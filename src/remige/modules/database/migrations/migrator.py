"""Il :class:`Migrator`: esegue, annulla e mostra le migrazioni, e ne crea di nuove."""

from __future__ import annotations

import importlib.util
import inspect
import sqlite3
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager, nullcontext
from datetime import datetime
from pathlib import Path

from ....config import Config
from ....exceptions import MigrationError
from ..connection import Connection, Params
from ..data import script
from ..data.script import SqlRecorder
from ..database import Database
from ..errors import IntegrityError, NotNullViolation, UniqueViolation
from ..schema import Schema
from ..schema.dialects import Dialect
from ..schema.dialects.sqlite import foreign_keys_suspended
from ..schema.inspection import dependency_order
from ..schema.reflect import portable, read_tables, reflect
from .generator import MigrationCreator, MigrationGenerator
from .migration import NAME, Migration, MigrationRepository, MigrationStatus


class Migrator:
    """Esegue, annulla e mostra le migrazioni. Si chiede nel costruttore, come ogni servizio."""

    def __init__(self, db: Connection, config: Config, database: Database) -> None:
        self.db = db
        self.database = database
        self.path = config.get_path("MIGRATIONS_PATH", "database/migrations")
        self.schema_path = config.get_path("SCHEMA_PATH", "database/schema")
        self.stubs_path = config.get_path("STUBS_PATH", "stubs")
        self.repository = MigrationRepository(
            db, database.scheme, config.get_str("MIGRATIONS_TABLE", "migrations")
        )
        #: il file dello schema caricato dall'ultimo :meth:`migrate`, se c'era.
        self.loaded_schema: Path | None = None

    # -- lettura -------------------------------------------------------------

    def files(self) -> dict[str, Path]:
        """Le migrazioni nella cartella, in ordine di esecuzione: ``{nome: percorso}``."""
        if not self.path.is_dir():
            return {}
        found: dict[str, Path] = {}
        for file in sorted(self.path.glob("*.py")):
            if file.name.startswith("_"):
                continue
            if not NAME.match(file.stem):
                raise MigrationError(
                    f"Nome di migrazione non valido: '{file.name}'. Usa lettere, cifre e '_'."
                )
            found[file.stem] = file
        return found

    @property
    def table(self) -> str:
        """La tabella che registra le migrazioni eseguite (``MIGRATIONS_TABLE``)."""
        return self.repository.table

    def ran(self) -> dict[str, int]:
        """Le migrazioni già eseguite: ``{nome: batch}``. Non scrive nulla nel database."""
        return self.repository.ran()

    def pending(self) -> list[str]:
        """Le migrazioni non ancora eseguite, in ordine."""
        ran = self.ran()
        return [name for name in self.files() if name not in ran]

    def status(self) -> list[MigrationStatus]:
        """Tutte le migrazioni, eseguite e in sospeso."""
        ran = self.ran()
        names = sorted({*self.files(), *ran})
        return [MigrationStatus(name, ran.get(name)) for name in names]

    # -- esecuzione -------------------------------------------------------

    def migrate(self, step: bool = False) -> list[str]:
        """Esegue le migrazioni in sospeso e restituisce i nomi.

        Args:
            step: se ``True`` ogni migrazione ha il suo batch, così ``rollback`` le annulla
                una alla volta (``migrate --step``). Di default formano un batch solo.

        Su un database vuoto carica prima il file dello schema, se c'è (vedi :meth:`dump`).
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
        """Annulla migrazioni già eseguite, dalla più recente, e restituisce i nomi.

        Args:
            steps: ``None`` annulla l'ultimo batch; un numero annulla le ultime ``steps``
                migrazioni, di qualunque batch (``migrate:rollback --step N``).
        """
        return self._undo(self._to_roll_back(steps))

    def reset(self) -> list[str]:
        """Annulla tutte le migrazioni eseguite (``migrate:reset``)."""
        ran = self.ran()
        return self._undo(sorted(ran, key=lambda name: (ran[name], name), reverse=True))

    def refresh(self, steps: int | None = None) -> tuple[list[str], list[str]]:
        """Annulla le migrazioni (tutte, o le ultime ``steps``) e le riesegue (``migrate:refresh``).

        Returns:
            ``(annullate, eseguite)``.
        """
        undone = self.reset() if steps is None else self.rollback(steps)
        return undone, self.migrate()

    def fresh(self) -> tuple[list[str], list[str]]:
        """Elimina **tutte le tabelle** del database e riesegue le migrazioni (``migrate:fresh``).

        Non usa i ``down()``: è il modo più rapido per ripartire da zero in sviluppo.

        Returns:
            ``(tabelle eliminate, migrazioni eseguite)``.
        """
        dropped = self._drop_all_tables()
        return dropped, self.migrate()

    # -- prova (--pretend) ----------------------------------------------------

    def pretend_migrate(self, dialect: str | None = None) -> list[tuple[str, list[str]]]:
        """L'SQL che :meth:`migrate` eseguirebbe, senza eseguirlo: ``[(migrazione, [sql])]``.

        Su SQLite le migrazioni girano su una copia in memoria dello schema, senza i dati:
        l'SQL è esattamente quello che verrebbe eseguito (anche le ricostruzioni delle
        tabelle dello schema builder) e le letture danno risultati vuoti. Sugli altri
        database le query sono solo registrate e le letture danno risultati vuoti.

        Args:
            dialect: l'SQL di un altro database (``postgresql``, ``sqlite``): le migrazioni
                sono tutte, come su un database vuoto. Vedi :meth:`migrate_script`.
        """
        return [(name, _text(statements)) for name, statements in self._pretend_migrate(dialect)]

    def pretend_rollback(self, steps: int | None = None) -> list[tuple[str, list[str]]]:
        """L'SQL che :meth:`rollback` eseguirebbe, senza eseguirlo."""
        return [(name, _text(statements)) for name, statements in self._pretend_rollback(steps)]

    def migrate_script(self, dialect: str | None = None) -> str:
        """Un file SQL che fa quello che farebbe :meth:`migrate`: da eseguire con ``psql``,
        ``sqlite3`` o ``remige db:import`` (``migrate --pretend --output FILE``).

        Contiene anche la tabella delle migrazioni e le righe che le registrano, così dopo
        averlo eseguito ``remige migrate:status`` le vede eseguite.

        Args:
            dialect: per un altro database: il file crea tutto da zero, come
                ``migrate`` su un database vuoto (es. lo script di installazione su
                PostgreSQL scritto da uno sviluppo su SQLite).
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
        """Un file SQL che fa quello che farebbe :meth:`rollback` (``rollback --pretend --output``)."""
        sections = [
            (name, [*statements, (self.repository.delete_sql(name), ())])
            for name, statements in self._pretend_rollback(steps)
        ]
        return self._script(self.database.scheme, "migrate:rollback", sections)

    # -- schema --------------------------------------------------------------

    @property
    def schema_file(self) -> Path:
        """Il file dello schema di questo database, es. ``database/schema/sqlite-schema.sql``."""
        return self.schema_path / f"{Schema.database_name(self.database.scheme)}-schema.sql"

    def dump(self, prune: bool = False) -> tuple[Path, list[str]]:
        """Salva lo schema attuale e le migrazioni eseguite in :attr:`schema_file`.

        Args:
            prune: cancella i file delle migrazioni già eseguite: da ora sono nello schema.

        Returns:
            ``(file dello schema, migrazioni cancellate)``.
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

    # -- creazione -----------------------------------------------------------

    def make(self, name: str, now: datetime | None = None) -> Path:
        """Crea il file di una nuova migrazione, es. ``make("create_users_table")``.

        Dal nome sceglie il modello: vedi :class:`MigrationCreator`.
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
        """Scrive una migrazione che crea tabelle che esistono già (``remige schema:import``).

        Args:
            name: il nome della migrazione.
            tables: solo queste tabelle (default: tutte, tranne quella delle migrazioni).
            file: le tabelle sono in questo file SQL, non nel database (es. uno schema
                scritto a mano o di un altro progetto).
            dialect: per quale database è scritto ``file`` (default: quello della sua
                intestazione, o quello della connessione).

        Le tabelle lette dal database ci sono già: la migrazione è registrata come eseguita,
        così ``migrate`` non prova a ricrearle. Quella scritta da un file no.

        Returns:
            ``(file della migrazione, tabelle, registrata come eseguita)``.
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
        comment = f"Le tabelle {', '.join(order)}: generata da `remige schema:import`."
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
        """Esegue ``sql`` dove si può leggere senza toccare il database, e ne dà il dialetto.

        SQL per SQLite: in un database in memoria. SQL per il database della connessione
        (PostgreSQL): in uno schema temporaneo, dentro una transazione annullata alla fine.
        """
        statements = script.executable(script.split_statements(sql))
        if Schema.same_database(scheme, "sqlite"):
            memory = Connection(sqlite3.connect(":memory:", autocommit=False))
            try:
                for statement in statements:
                    memory.execute(statement)
                yield Schema(memory, "sqlite").dialect
            except MigrationError:
                raise
            except Exception as exc:
                raise MigrationError(f"{name}: {exc}") from exc
            finally:
                memory.close()
            return
        if not Schema.same_database(scheme, self.database.scheme):
            current = Schema.database_name(self.database.scheme)
            raise MigrationError(
                f"{name} è SQL per {Schema.database_name(scheme)}: si legge solo su SQLite (in memoria) "
                f"o sul database della connessione ({current})."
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

    # -- interni -------------------------------------------------------------

    def _undo(self, names: list[str]) -> list[str]:
        files = self.files()
        for name in names:
            if name not in files:
                raise MigrationError(
                    f"Il file della migrazione '{name}' non esiste più: impossibile annullarla."
                )
            self._run(name, files[name], "down", self.repository.delete_sql(name))
        return names

    def _to_roll_back(self, steps: int | None) -> list[str]:
        """Le migrazioni da annullare, dalla più recente: l'ultimo batch o le ultime ``steps``."""
        if steps is not None and steps < 1:
            raise ValueError("steps deve essere almeno 1.")
        ran = self.ran()
        newest_first = sorted(ran, key=lambda name: (ran[name], name), reverse=True)
        if steps is None:
            last_batch = max(ran.values(), default=0)
            return [name for name in newest_first if ran[name] == last_batch]
        return newest_first[:steps]

    def _load_schema(self) -> Path | None:
        """Su un database senza migrazioni, carica il file dello schema se esiste."""
        file = self.schema_file
        if not file.is_file() or self.repository.exists():
            return None
        sql = file.read_text(encoding="utf-8")
        Schema(self.db, self.database.scheme).load(self.database.url, sql, str(file))
        return file

    def _drop_all_tables(self) -> list[str]:
        schema = Schema(self.db, self.database.scheme)
        if self.database.scheme not in schema.dialects:
            raise MigrationError(f"migrate:fresh non è supportato per il database '{self.database.scheme}'.")
        try:
            tables = schema.drop_all_tables()
            self.db.commit()
        except Exception as exc:
            self.db.rollback()
            raise MigrationError(f"Impossibile eliminare le tabelle: {exc}") from exc
        return tables

    def _run(self, name: str, file: Path, direction: str, record_sql: str) -> None:
        """Esegue ``up``/``down`` di una migrazione e aggiorna la tabella, in un'unica transazione."""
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
                message = f"La migrazione '{name}' ({direction}) è fallita: {exc}{_hint(exc)}"
                raise MigrationError(message) from exc

    def _foreign_keys(self) -> AbstractContextManager[Callable[[], None]]:
        """Su SQLite le chiavi esterne restano sospese durante la migrazione.

        Vedi :func:`foreign_keys_suspended` in ``schema/dialects/sqlite/dialect.py``.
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
            raise MigrationError(f"Il file della migrazione '{missing[0]}' non esiste più.")
        return self._pretend([(name, files[name]) for name in names], "down", self.database.scheme)

    def _pretend(
        self, migrations: list[tuple[str, Path]], direction: str, scheme: str
    ) -> list[tuple[str, list[tuple[str, Params]]]]:
        result: list[tuple[str, list[tuple[str, Params]]]] = []
        placeholder = Database.placeholders.get(scheme, self.db.placeholder)
        with self._sandbox(scheme) as (target, reader):
            for name, file in migrations:
                recorder = SqlRecorder(target, placeholder)
                # senza un database da cui leggere, le letture danno risultati vuoti (e non si registrano)
                source = reader or SqlRecorder(placeholder=placeholder)
                try:
                    migration = _load(name, file)
                    migration.schema = Schema(recorder, scheme, reader=source)
                    getattr(migration, direction)(recorder)
                except Exception as exc:
                    raise MigrationError(f"La migrazione '{name}' ({direction}) è fallita: {exc}") from exc
                result.append((name, recorder.statements))
        return result

    @contextmanager
    def _sandbox(self, scheme: str) -> Iterator[tuple[Connection | None, Connection | None]]:
        """Dove esegue ``--pretend``: ``(connessione su cui eseguire, connessione da cui leggere)``.

        Su SQLite, una copia in memoria dello schema (vuota se l'SQL è per SQLite ma il
        database è un altro). Sugli altri database non si esegue nulla: lo schema builder
        legge dal database vero, o (per un altro database) da nessuna parte.
        """
        same = Schema.same_database(scheme, self.database.scheme)
        if scheme != "sqlite":
            yield None, (self.db if same else None)
            return
        copy = Connection(sqlite3.connect(":memory:", autocommit=False))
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
                # le tabelle virtuali creano da sole le loro tabelle interne: si saltano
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
        """Il file SQL di ``--pretend --output``: intestazione, transazione, una sezione per migrazione."""
        dialect = Schema.dialect_class(scheme)(self.db, self.db)
        sqlite = Schema.same_database(scheme, "sqlite")
        lines = [
            script.header(Schema.database_name(scheme)),
            f"-- remige {command} --pretend --output: "
            f"{len(sections)} {'migrazione' if len(sections) == 1 else 'migrazioni'}.",
            "",
        ]
        if sqlite:  # come durante le migrazioni: chiavi esterne sospese (fuori dalla transazione)
            lines.append("PRAGMA foreign_keys = OFF;")
        lines.append("BEGIN;")
        lines.extend(f"{statement};" for statement in setup or [])
        for name, statements in sections:
            lines += ["", f"-- {name}"]
            lines.extend(f"{script.inline(sql, params, dialect)};" for sql, params in statements)
        lines += ["", "COMMIT;"]
        if sqlite:
            lines.append("PRAGMA foreign_keys = ON;")
        return "\n".join(lines) + "\n"


def _text(statements: list[tuple[str, Params]]) -> list[str]:
    """Le query di ``--pretend`` come testo, con i parametri in un commento."""
    return [f"{sql}  -- parametri: {params!r}" if params else sql for sql, params in statements]


def _load(name: str, file: Path) -> Migration:
    """Importa il file e istanzia la sua sottoclasse di :class:`Migration`."""
    spec = importlib.util.spec_from_file_location(f"remige_migration_{name}", file)
    assert spec is not None and spec.loader is not None  # sempre vero per un file .py
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    classes = [
        obj
        for obj in vars(module).values()
        if inspect.isclass(obj) and issubclass(obj, Migration) and obj.__module__ == module.__name__
    ]
    if len(classes) != 1:
        raise MigrationError(
            f"'{file.name}' deve definire una sola sottoclasse di Migration (trovate: {len(classes)})."
        )
    return classes[0]()


def _hint(exc: Exception) -> str:
    """Per un errore di integrità in una migrazione, la causa tipica e cosa fare.

    Quasi sempre il vincolo è nuovo, e sono le righe già nella tabella a non rispettarlo: il
    messaggio del database dice solo quale vincolo, non perché.
    """
    if isinstance(exc, NotNullViolation):
        return (
            " Le righe già nella tabella hanno bisogno di un valore: a una colonna nuova dai un"
            " default(...) o nullable(); prima di rendere obbligatoria una colonna con change(),"
            " riempi le righe in cui è vuota."
        )
    if isinstance(exc, UniqueViolation):
        return (
            " Se aggiungi un vincolo unico o una chiave primaria, le righe già nella tabella hanno"
            " dei valori ripetuti: sistemali prima del vincolo."
        )
    if isinstance(exc, IntegrityError):
        return (
            " Se aggiungi un vincolo, le righe già nella tabella non lo rispettano: sistemale prima"
            " del vincolo."
        )
    return ""
