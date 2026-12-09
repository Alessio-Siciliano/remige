"""Due 'richieste' concorrenti che condividono la stessa Application.

Dimostra l'isolamento degli scope: ogni richiesta ottiene la propria connessione
``scoped``, anche se girano in parallelo sullo stesso event loop.

Esegui con:  python examples/02_web_simulato.py
"""

from __future__ import annotations

import asyncio
import itertools

from remige import Application, get_active_scope, inject

_ids = itertools.count(1)


class Connessione:
    """Finta connessione con id univoco, per vedere quale richiesta la usa."""

    def __init__(self) -> None:
        self.uid = next(_ids)

    def close(self) -> None:
        print(f"    [teardown] chiusa connessione #{self.uid}")


app = Application()
app.register("db", Connessione, scope="scoped")


@inject("db")
async def gestisci_richiesta(nome: str, db: Connessione | None = None) -> None:
    assert db is not None  # iniettata da @inject
    print(f"[{nome}] inizio, uso connessione #{db.uid}")
    await asyncio.sleep(0.05)  # simula I/O: cede il controllo all'altra richiesta
    # Ri-risolvendo nello stesso scope si ottiene la STESSA connessione.
    stessa = get_active_scope().resolve("db")
    print(f"[{nome}] fine,   ancora connessione #{stessa.uid}  (stessa: {db.uid == stessa.uid})")


async def richiesta(nome: str) -> None:
    await app.run_in_context_async(gestisci_richiesta, nome)


async def main() -> None:
    # Due richieste in parallelo: gli id delle connessioni devono essere diversi.
    await asyncio.gather(richiesta("REQ-1"), richiesta("REQ-2"))


if __name__ == "__main__":
    asyncio.run(main())
