"""Importare ed esportare schema e dati in SQL: ``remige db:export`` e ``remige db:import``.

- ``script.py``: i file SQL (dividerli in istruzioni, i parametri, l'intestazione);
- ``exporter.py``: il :class:`DataExporter`, che scrive schema e dati per un database a scelta;
- ``importer.py``: il :class:`DataImporter`, che esegue un file SQL in una transazione;
- ``files.py``: :class:`SqlFiles`, le cartelle dei file SQL (``database/imports`` e
  ``database/exports``).
"""

from __future__ import annotations

from .exporter import DataExporter
from .files import SqlFiles
from .importer import DataImporter
from .script import SqlRecorder, file_dialect, header, inline, split_statements

__all__ = [
    "DataExporter",
    "DataImporter",
    "SqlFiles",
    "SqlRecorder",
    "file_dialect",
    "header",
    "inline",
    "split_statements",
]
