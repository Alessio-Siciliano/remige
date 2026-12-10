"""Esempio 02 — Richieste concorrenti isolate.

Cosa mostra
-----------
Due "richieste web" girano IN PARALLELO sullo stesso event loop e condividono la
stessa ``Application``. Ognuna deve avere la propria connessione: è la garanzia
più importante di Remige.

    Connessione   una finta connessione con un numero progressivo, per vedere chi usa cosa
    Richiesta     il "controller" di una richiesta: riceve la connessione nel costruttore

Come funziona: ogni richiesta apre il proprio scope (``app.scope_async()``). Lo
scope vive in un ``contextvar``, e asyncio dà a ogni task la propria copia del
contesto: così le due richieste non vedono mai lo scope dell'altra, anche
mentre si alternano durante l'``await``.

Esegui con (dalla radice del progetto)::

    python examples/02_web_simulato.py

Output atteso (le due richieste si intrecciano, ma ognuna tiene la sua connessione)::

    [REQ-1] inizio, uso connessione #1
    [REQ-2] inizio, uso connessione #2
    [REQ-1] fine,   ancora connessione #1  (stessa: True)
        [teardown] chiusa connessione #1
    [REQ-2] fine,   ancora connessione #2  (stessa: True)
        [teardown] chiusa connessione #2
"""

from __future__ import annotations

import asyncio
import itertools

from remige import Application, resolve

_numeri = itertools.count(1)


class Connessione:
    """Finta connessione: ha solo un numero univoco e un ``close()`` che lo stampa.

    Remige chiama ``close()`` da solo alla fine dello scope che l'ha creata.
    """

    def __init__(self) -> None:
        self.numero = next(_numeri)

    def close(self) -> None:
        print(f"    [teardown] chiusa connessione #{self.numero}")


class Richiesta:
    """Il "controller": riceve nel costruttore la connessione della PROPRIA richiesta."""

    def __init__(self, db: Connessione) -> None:
        self.db = db

    async def gestisci(self, nome: str) -> None:
        print(f"[{nome}] inizio, uso connessione #{self.db.numero}")

        # Simula un'operazione di I/O: durante l'attesa l'event loop esegue l'altra richiesta.
        await asyncio.sleep(0.05)

        # `resolve()` chiede di nuovo la connessione allo scope attivo: è la STESSA di prima,
        # non quella dell'altra richiesta, anche se nel frattempo l'altra è andata avanti.
        stessa = resolve(Connessione)
        print(f"[{nome}] fine,   ancora connessione #{stessa.numero}  (stessa: {stessa is self.db})")


# Una sola Application per tutto il programma. La connessione è SCOPED: una per richiesta.
# Richiesta non va registrata: è una classe concreta e il container la costruisce da solo.
app = Application()
app.scoped(Connessione)


async def richiesta(nome: str) -> None:
    """Una richiesta: apre il suo scope, ci lavora dentro, e alla fine lo chiude."""
    async with app.scope_async():
        await app.resolve(Richiesta).gestisci(nome)


async def main() -> None:
    # Le due richieste partono insieme e si alternano.
    await asyncio.gather(richiesta("REQ-1"), richiesta("REQ-2"))


if __name__ == "__main__":
    asyncio.run(main())
