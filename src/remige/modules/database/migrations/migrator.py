"""Il :class:`Migrator`: esegue, annulla e mostra le migrazioni, e ne crea di nuove."""

from __future__ import annotations

import importlib.util
import inspect
import re
import textwrap
from datetime import datetime
from pathlib import Path
from typing import Any

from ....config import Config
from ....exceptions import MigrationError
from ..connection import Connection
from ..drivers import Database
from . import schema
from .migration import Migration, MigrationStatus
from .stubs import stub

#: nomi ammessi per migrazioni e tabella: finiscono dentro l'SQL, quindi solo lettere, cifre e "_".
_NAME = re.compile(r"^[A-Za-z0-9_]+$")
_NEW_NAME = re.compile(r"^[a-z][a-z0-9_]*$")


class Migrator:
    """Esegue, annulla e mostra le migrazioni. Si chiede nel costruttore, come ogni servizio."""

    def __init__(self, db: Connection, config: Config, database: Database) -> None:
        self.db = db
        self.database = database
        self.path = config.get_path("MIGRATIONS_PATH", "database/migrations")
        self.schema_path = config.get_path("SCHEMA_PATH", "database/schema")
        self.table = config.get_str("MIGRATIONS_TABLE", "migrations")
        if not _NAME.match(self.table):
            raise MigrationError(f"MIGRATIONS_TABLE '{self.table}' non valido: solo lettere, cifre e '_'.")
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
            if not _NAME.match(file.stem):
                raise MigrationError(
                    f"Nome di migrazione non valido: '{file.name}'. Usa lettere, cifre e '_'."
                )
            found[file.stem] = file
        return found

    def ran(self) -> dict[str, int]:
        """Le migrazioni già eseguite: ``{nome: batch}``. Non scrive nulla nel database."""
        if not schema.table_exists(self.db, self.database.scheme, self.table):
            return {}
        rows = self.db.fetch_all(f"SELECT migration, batch FROM {self.table} ORDER BY batch, migration")
        return {row["migration"]: row["batch"] for row in rows}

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
        self._ensure_table()
        pending = self.pending()
        if not pending:
            return []
        batch = max(self.ran().values(), default=0) + 1
        files = self.files()
        for name in pending:
            record = f"INSERT INTO {self.table} (migration, batch) VALUES ('{name}', {batch})"
            self._run(name, files[name], "up", record)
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

    def pretend_migrate(self) -> list[tuple[str, list[str]]]:
        """L'SQL che :meth:`migrate` eseguirebbe, senza eseguirlo: ``[(migrazione, [sql])]``.

        Le migrazioni ricevono una connessione finta che registra le query: quelle che
        leggono dati ricevono risultati vuoti.
        """
        files = self.files()
        return [(name, _capture(name, files[name], "up")) for name in self.pending()]

    def pretend_rollback(self, steps: int | None = None) -> list[tuple[str, list[str]]]:
        """L'SQL che :meth:`rollback` eseguirebbe, senza eseguirlo."""
        names = self._to_roll_back(steps)
        files = self.files()
        missing = [name for name in names if name not in files]
        if missing:
            raise MigrationError(f"Il file della migrazione '{missing[0]}' non esiste più.")
        return [(name, _capture(name, files[name], "down")) for name in names]

    # -- schema --------------------------------------------------------------

    @property
    def schema_file(self) -> Path:
        """Il file dello schema di questo database, es. ``database/schema/sqlite-schema.sql``."""
        return self.schema_path / f"{schema.dialect(self.database.scheme)}-schema.sql"

    def dump(self, prune: bool = False) -> tuple[Path, list[str]]:
        """Salva lo schema attuale e le migrazioni eseguite in :attr:`schema_file`.

        Args:
            prune: cancella i file delle migrazioni già eseguite: da ora sono nello schema.

        Returns:
            ``(file dello schema, migrazioni cancellate)``.
        """
        ran = self.ran()
        content = schema.dump(self.db, self.database.url, self.database.scheme, self.table, ran)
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

        Dal nome capisce la tabella e precompila il file:
        ``create_users_table`` (o ``crea_tabella_users``) prepara ``CREATE TABLE users``,
        ``add_email_to_users_table`` prepara ``ALTER TABLE users``.
        """
        if not _NEW_NAME.match(name):
            raise MigrationError(
                f"Nome '{name}' non valido: usa lettere minuscole, cifre e '_' (es. create_users_table)."
            )
        stamp = (now or datetime.now()).strftime("%Y_%m_%d_%H%M%S")
        file = self.path / f"{stamp}_{name}.py"
        if file.exists():
            raise MigrationError(f"La migrazione '{file}' esiste già.")
        class_name = "".join(part.capitalize() for part in name.split("_") if part)
        self.path.mkdir(parents=True, exist_ok=True)
        file.write_text(stub(name, class_name), encoding="utf-8")
        return file

    # -- interni -------------------------------------------------------------

    def _undo(self, names: list[str]) -> list[str]:
        files = self.files()
        for name in names:
            if name not in files:
                raise MigrationError(
                    f"Il file della migrazione '{name}' non esiste più: impossibile annullarla."
                )
            self._run(name, files[name], "down", f"DELETE FROM {self.table} WHERE migration = '{name}'")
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
        if not file.is_file() or schema.table_exists(self.db, self.database.scheme, self.table):
            return None
        sql = file.read_text(encoding="utf-8")
        schema.load(self.db, self.database.url, self.database.scheme, sql, str(file))
        return file

    def _drop_all_tables(self) -> list[str]:
        scheme = self.database.scheme
        if scheme == "sqlite":
            query = (
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
            drop = 'DROP TABLE IF EXISTS "{}"'
        elif scheme in ("postgresql", "postgres"):
            query = (
                "SELECT tablename AS name FROM pg_tables WHERE schemaname = current_schema() "
                "ORDER BY tablename"
            )
            drop = 'DROP TABLE IF EXISTS "{}" CASCADE'
        else:
            raise MigrationError(f"migrate:fresh non è supportato per il database '{scheme}'.")
        tables: list[str] = [row["name"] for row in self.db.fetch_all(query)]
        try:
            for table in tables:
                self.db.execute(drop.format(table.replace('"', '""')))
            self.db.commit()
        except Exception as exc:
            self.db.rollback()
            raise MigrationError(f"Impossibile eliminare le tabelle: {exc}") from exc
        return tables

    def _ensure_table(self) -> None:
        self.db.execute(
            f"CREATE TABLE IF NOT EXISTS {self.table} "
            "(migration VARCHAR(255) PRIMARY KEY, batch INTEGER NOT NULL)"
        )
        self.db.commit()

    def _run(self, name: str, file: Path, direction: str, record_sql: str) -> None:
        """Esegue ``up``/``down`` di una migrazione e aggiorna la tabella, in un'unica transazione."""
        migration = _load(name, file)
        try:
            getattr(migration, direction)(self.db)
            self.db.execute(record_sql)
            self.db.commit()
        except Exception as exc:
            self.db.rollback()
            raise MigrationError(f"La migrazione '{name}' ({direction}) è fallita: {exc}") from exc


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


class _RecordingConnection(Connection):
    """Una connessione finta per ``--pretend``: registra le query invece di eseguirle."""

    def __init__(self) -> None:
        super().__init__(raw=None)  # type: ignore[arg-type]  # non tocca mai il database
        self.queries: list[str] = []

    def execute(self, sql: str, params: Any = ()) -> Any:
        query = textwrap.dedent(sql).strip()
        self.queries.append(f"{query}  -- parametri: {params!r}" if params else query)
        return _EmptyCursor()

    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        pass


class _EmptyCursor:
    description = None

    def fetchall(self) -> list[Any]:
        return []

    def fetchone(self) -> None:
        return None


def _capture(name: str, file: Path, direction: str) -> list[str]:
    """L'SQL di ``up``/``down`` di una migrazione, registrato senza eseguirlo."""
    db = _RecordingConnection()
    try:
        getattr(_load(name, file), direction)(db)
    except Exception as exc:
        raise MigrationError(f"La migrazione '{name}' ({direction}) è fallita: {exc}") from exc
    return db.queries
