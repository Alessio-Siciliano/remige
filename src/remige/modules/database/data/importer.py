"""The :class:`DataImporter`: runs an SQL file in the database, in a single transaction.

``remige db:import backup.sql`` runs the file statement by statement: if one fails,
nothing is left. The file says which database it is written for (the
``-- remige: dialect=...`` header of ``db:export`` and ``migrate --pretend --output``, or
``--dialect`` on the command line): if it isn't the one of the connection, the import stops
before running anything.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager, nullcontext

from ....exceptions import DataTransferError
from ..connection import Connection
from ..schema import Schema
from ..schema.dialects.sqlite import foreign_keys_suspended
from . import script


class DataImporter:
    """Runs SQL files.

    Args:
        db: the connection to run on.
        scheme: the database of the connection (``sqlite``, ``postgresql``, ...).
    """

    def __init__(self, db: Connection, scheme: str) -> None:
        self.db = db
        self.scheme = scheme

    def run(self, sql: str, dialect: str | None = None, source: str = "SQL") -> int:
        """Runs ``sql`` and returns how many statements it ran.

        Args:
            sql: the content of the file.
            dialect: the database it is written for (default: the one in the header, if any).
            source: the name of the file, for the error messages.

        Raises:
            DataTransferError: if the file is for another database or a statement fails;
                in that case the database stays as it was.
        """
        return self.run_scripts([(source, sql)], dialect, source)

    def run_scripts(
        self, scripts: Sequence[tuple[str, str]], dialect: str | None = None, name: str = "SQL"
    ) -> int:
        """Runs several ``(name, sql)`` files, in order, in a single transaction.

        It is the import of a folder (``db:import`` of a ``db:export --per-table``): if a file
        fails, nothing is left, not even of the files before it. The database of every file is
        checked before running anything. ``name`` is the name of the whole set, for the error messages.
        """
        for source, sql in scripts:
            self.check_dialect(sql, dialect, source)
        batches = [
            (source, script.executable(script.split_statements(sql), source)) for source, sql in scripts
        ]
        with self._foreign_keys() as check_foreign_keys:
            source, position = name, 0
            try:
                for current, statements in batches:
                    source = current  # for the error message: the current file and statement
                    for number, statement in enumerate(statements, start=1):
                        position = number
                        self.db.execute(statement)
                source, position = name, 0  # the final check isn't a statement
                check_foreign_keys()
                self.db.commit()
            except Exception as exc:
                self.db.rollback()
                where = f" (statement {position})" if position else ""
                raise DataTransferError(f"Import of {source} failed{where}: {exc}") from exc
        return sum(len(statements) for _, statements in batches)

    def check_dialect(self, sql: str, dialect: str | None, source: str) -> None:
        """Stops if the file is written for another database."""
        declared = dialect or script.file_dialect(sql)
        if declared is None:
            return
        if declared not in Schema.dialects:
            raise DataTransferError(
                f"{source}: unknown database '{declared}' (available: {', '.join(sorted(Schema.dialects))})."
            )
        if not Schema.same_database(declared, self.scheme):
            current = Schema.database_name(self.scheme)
            raise DataTransferError(
                f"{source} is SQL for {Schema.database_name(declared)}, but the database is {current}: "
                f"generate it again with `remige db:export FILE --dialect {current}` "
                f"(or `remige migrate --pretend --output FILE --dialect {current}`)."
            )

    def _foreign_keys(self) -> AbstractContextManager[Callable[[], None]]:
        """On SQLite the foreign keys stay suspended and are checked at the end, as in the migrations."""
        if Schema.same_database(self.scheme, "sqlite"):
            return foreign_keys_suspended(self.db)
        return nullcontext(lambda: None)
