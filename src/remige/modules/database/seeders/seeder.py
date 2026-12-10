"""La classe base dei seeder: riempiono il database di dati iniziali o di prova."""

from __future__ import annotations

from contextvars import ContextVar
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

    def call(self, *seeders: type[Seeder]) -> None:
        """Esegue altri seeder, in ordine, costruiti con le loro dipendenze."""
        runner = current_runner.get()
        for seeder in seeders:
            if runner is None:  # usato fuori da `remige db:seed`, es. in un test
                resolve(seeder).run()
            else:
                runner.run_class(seeder)
