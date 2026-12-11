"""La classe base dei seeder: riempiono il database di dati iniziali o di prova."""

from __future__ import annotations

from contextvars import ContextVar
from pathlib import Path
from typing import TYPE_CHECKING

from ....container import resolve

if TYPE_CHECKING:
    from .runner import SeederRunner

#: il :class:`SeederRunner` che sta eseguendo i seeder, per :meth:`Seeder.call`.
current_runner: ContextVar[SeederRunner | None] = ContextVar("remige_seeder_runner", default=None)


class Seeder:
    """Un seeder: :meth:`run` inserisce i dati.

    Le dipendenze si chiedono nel costruttore, come in ogni servizio::

        class UtentiSeeder(Seeder):
            def __init__(self, db: Connection) -> None:
                self.db = db

            def run(self) -> None:
                self.db.execute("INSERT INTO users (name) VALUES ('Ada')")

    Il seeder principale, ``DatabaseSeeder``, di solito chiama gli altri con :meth:`call`.
    """

    def run(self) -> None:
        """Inserisce i dati."""
        raise NotImplementedError(f"{type(self).__name__} deve implementare run().")

    def run_sql_file(self, path: str | Path, dialect: str | None = None) -> int:
        """Esegue un file SQL, o tutti i ``.sql`` di una cartella; restituisce le istruzioni eseguite.

        ``self.run_sql_file("comuni.sql")`` esegue un file, ``self.run_sql_file("catalogo")``
        tutti i ``.sql`` di quella cartella, in ordine di nome. Il percorso relativo si cerca
        nella cartella dei seeder (``SEEDERS_PATH``) e poi in quella degli import
        (``IMPORTS_PATH``, default ``database/imports``). Tutto gira nella stessa
        transazione degli altri seeder: se qualcosa fallisce, non resta nulla. Con ``dialect``
        (o l'intestazione ``-- remige: dialect=...``) si ferma se un file è per un altro database.
        """
        from .runner import SeederRunner  # import qui: runner importa questo modulo

        runner = current_runner.get() or resolve(SeederRunner)
        return runner.run_sql_file(path, dialect)

    def call(self, *seeders: type[Seeder]) -> None:
        """Esegue altri seeder, in ordine, costruiti con le loro dipendenze."""
        runner = current_runner.get()
        for seeder in seeders:
            if runner is None:  # usato fuori da `remige db:seed`, es. in un test
                resolve(seeder).run()
            else:
                runner.run_class(seeder)
