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
resta nulla. Guida completa: ``docs/it/database/seeding.md``.

Il pacchetto è diviso in:

- ``seeder``: :class:`Seeder`, la classe base;
- ``runner``: :class:`SeederRunner`, che trova i seeder, li esegue (anche file SQL:
  :meth:`Seeder.run_sql_file`) e ne crea di nuovi dai modelli in ``stubs/``;
- ``generator``: :class:`SeederGenerator`, un seeder con le righe di tabelle esistenti
  (``make:seeder Nome --from-table tabella``).

I comandi ``db:seed`` e ``make:seeder`` sono in :mod:`remige.modules.database.commands`.
"""

from __future__ import annotations

from .generator import SeederGenerator
from .runner import DEFAULT_SEEDER, SeederRunner
from .seeder import Seeder

__all__ = ["DEFAULT_SEEDER", "Seeder", "SeederGenerator", "SeederRunner"]
