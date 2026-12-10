"""I modelli dei nuovi file di migrazione, precompilati dal nome.

``create_users_table`` (o ``crea_tabella_users``) prepara ``CREATE TABLE users``;
``add_email_to_users_table`` (``..._from_...``, ``..._in_...``) prepara ``ALTER TABLE users``;
qualsiasi altro nome un modello vuoto.
"""

from __future__ import annotations

import re

_CREATE = re.compile(r"^(?:create_(?P<en>\w+?)_table|crea_tabella_(?P<it>\w+))$")
_ALTER = re.compile(r"^\w+_(?:to|from|in)_(?P<table>\w+?)_table$")

_HEADER = '''"""Migrazione: {name}."""

from remige.modules.database import Connection, Migration


class {class_name}(Migration):
'''

_CREATE_BODY = '''    def up(self, db: Connection) -> None:
        db.execute("""
            CREATE TABLE {table} (
                id INTEGER PRIMARY KEY
            )
        """)

    def down(self, db: Connection) -> None:
        db.execute("DROP TABLE {table}")
'''

_ALTER_BODY = """    def up(self, db: Connection) -> None:
        db.execute("ALTER TABLE {table} ADD COLUMN ...")

    def down(self, db: Connection) -> None:
        db.execute("ALTER TABLE {table} DROP COLUMN ...")
"""

_BLANK_BODY = """    def up(self, db: Connection) -> None:
        db.execute("...")

    def down(self, db: Connection) -> None:
        db.execute("...")
"""


def stub(name: str, class_name: str) -> str:
    """Il contenuto del nuovo file, precompilato dal nome (``make:migration``)."""
    header = _HEADER.format(name=name, class_name=class_name)
    if match := _CREATE.match(name):
        return header + _CREATE_BODY.format(table=match["en"] or match["it"])
    if match := _ALTER.match(name):
        return header + _ALTER_BODY.format(table=match["table"])
    return header + _BLANK_BODY
