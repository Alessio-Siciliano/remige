"""Seeder: classi che riempiono il database di dati iniziali o di prova.

Ogni seeder è una sottoclasse di :class:`Seeder` in ``database/seeders/`` (impostazione
``SEEDERS_PATH``), con le dipendenze nel costruttore. ``remige db:seed`` esegue
``DatabaseSeeder``, che di solito chiama gli altri::

    # database/seeders/database_seeder.py
    from .utenti_seeder import UtentiSeeder

    class DatabaseSeeder(Seeder):
        def run(self) -> None:
            self.call(UtentiSeeder)

Tutti i seeder di un ``db:seed`` girano in un'unica transazione: se uno fallisce, non
resta nulla. Guida completa: ``docs/seeder.md``.

Il pacchetto è diviso in:

- ``seeder``: :class:`Seeder`, la classe base;
- ``runner``: :class:`SeederRunner`, che trova i seeder e li esegue;
- ``commands``: i comandi ``db:seed`` e ``make:seeder``.
"""

from __future__ import annotations

from .commands import SEEDER_COMMANDS, MakeSeederCommand, SeedCommand, SeederCommand
from .runner import DEFAULT_SEEDER, SeederRunner
from .seeder import Seeder

__all__ = [
    "Seeder",
    "SeederRunner",
    "DEFAULT_SEEDER",
    "SEEDER_COMMANDS",
    "SeedCommand",
    "MakeSeederCommand",
    "SeederCommand",
]
