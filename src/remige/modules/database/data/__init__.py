"""Importing and exporting schema and data as SQL: ``remige db:export`` and ``remige db:import``.

- ``script.py``: the SQL files (splitting them into statements, the parameters, the header);
- ``exporter.py``: the :class:`DataExporter`, which writes schema and data for a database of choice;
- ``importer.py``: the :class:`DataImporter`, which runs an SQL file in one transaction;
- ``files.py``: :class:`SqlFiles`, the folders of the SQL files (``database/imports`` and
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
