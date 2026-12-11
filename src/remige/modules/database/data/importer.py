"""Il :class:`DataImporter`: esegue un file SQL nel database, in un'unica transazione.

``remige db:import backup.sql`` esegue il file istruzione per istruzione: se una fallisce,
non resta nulla. Il file dice per quale database è scritto (l'intestazione
``-- remige: dialect=...`` di ``db:export`` e ``migrate --pretend --output``, o
``--dialect`` da riga di comando): se non è quello della connessione, l'import si ferma
prima di eseguire qualcosa.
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
    """Esegue file SQL.

    Args:
        db: la connessione su cui eseguire.
        scheme: il database della connessione (``sqlite``, ``postgresql``, ...).
    """

    def __init__(self, db: Connection, scheme: str) -> None:
        self.db = db
        self.scheme = scheme

    def run(self, sql: str, dialect: str | None = None, source: str = "SQL") -> int:
        """Esegue ``sql`` e restituisce quante istruzioni ha eseguito.

        Args:
            sql: il contenuto del file.
            dialect: per quale database è scritto (default: quello dell'intestazione, se c'è).
            source: il nome del file, per i messaggi d'errore.

        Raises:
            DataTransferError: se il file è per un altro database o un'istruzione fallisce;
                in quel caso il database resta com'era.
        """
        return self.run_scripts([(source, sql)], dialect, source)

    def run_scripts(
        self, scripts: Sequence[tuple[str, str]], dialect: str | None = None, name: str = "SQL"
    ) -> int:
        """Esegue più file ``(nome, sql)``, in ordine, in un'unica transazione.

        È l'import di una cartella (``db:import`` di un ``db:export --per-table``): se un file
        fallisce, non resta nulla nemmeno dei file prima. Il database di ogni file si controlla
        prima di eseguire qualcosa. ``name`` è il nome dell'insieme, per i messaggi d'errore.
        """
        for source, sql in scripts:
            self.check_dialect(sql, dialect, source)
        batches = [(source, script.executable(script.split_statements(sql))) for source, sql in scripts]
        with self._foreign_keys() as check_foreign_keys:
            source, position = name, 0
            try:
                for current, statements in batches:
                    source = current  # per il messaggio d'errore: il file e l'istruzione in corso
                    for number, statement in enumerate(statements, start=1):
                        position = number
                        self.db.execute(statement)
                source, position = name, 0  # il controllo finale non è di un'istruzione
                check_foreign_keys()
                self.db.commit()
            except Exception as exc:
                self.db.rollback()
                where = f" (istruzione {position})" if position else ""
                raise DataTransferError(f"Import di {source} fallito{where}: {exc}") from exc
        return sum(len(statements) for _, statements in batches)

    def check_dialect(self, sql: str, dialect: str | None, source: str) -> None:
        """Si ferma se il file è scritto per un altro database."""
        declared = dialect or script.file_dialect(sql)
        if declared is None:
            return
        if declared not in Schema.dialects:
            raise DataTransferError(
                f"{source}: database '{declared}' sconosciuto "
                f"(disponibili: {', '.join(sorted(Schema.dialects))})."
            )
        if not Schema.same_database(declared, self.scheme):
            current = Schema.database_name(self.scheme)
            raise DataTransferError(
                f"{source} è SQL per {Schema.database_name(declared)}, ma il database è {current}: "
                f"rigeneralo con `remige db:export FILE --dialect {current}` "
                f"(o `remige migrate --pretend --output FILE --dialect {current}`)."
            )

    def _foreign_keys(self) -> AbstractContextManager[Callable[[], None]]:
        """Su SQLite le chiavi esterne restano sospese e si controllano alla fine, come nelle migrazioni."""
        if Schema.same_database(self.scheme, "sqlite"):
            return foreign_keys_suspended(self.db)
        return nullcontext(lambda: None)
