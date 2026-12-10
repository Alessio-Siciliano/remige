"""La classe base delle migrazioni e lo stato di ognuna."""

from __future__ import annotations

from dataclasses import dataclass

from ..connection import Connection


class Migration:
    """Una modifica allo schema del database, con il modo per annullarla."""

    def up(self, db: Connection) -> None:
        """Applica la modifica (es. ``CREATE TABLE``)."""
        raise NotImplementedError(f"{type(self).__name__} deve implementare up().")

    def down(self, db: Connection) -> None:
        """Annulla la modifica di :meth:`up` (es. ``DROP TABLE``)."""
        raise NotImplementedError(f"{type(self).__name__} non sa annullarsi: manca down().")


@dataclass(frozen=True)
class MigrationStatus:
    """Lo stato di una migrazione: eseguita (con il suo batch) o in sospeso."""

    name: str
    batch: int | None

    @property
    def ran(self) -> bool:
        return self.batch is not None
