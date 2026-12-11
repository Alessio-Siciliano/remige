# Scope e isolamento

Ogni servizio ha uno **scope**: quanto vive la sua istanza, e chi la condivide. È la decisione
più importante quando si registra un servizio, e la garanzia su cui si regge Remige: due
richieste contemporanee non condividono mai lo stato.

## I tre scope

| Scope | Registrazione | Quanto vive | Usalo per |
|---|---|---|---|
| `transient` | `app.transient(...)` | nuova istanza a ogni risoluzione | validatori, DTO, oggetti senza stato |
| `scoped` | `app.scoped(...)` | una per scope (richiesta, task, comando) | connessioni al database, sessioni, l'utente corrente |
| `app_singleton` | `app.singleton(...)` | una per `Application` | client HTTP, logger, cache, configurazione |

Le classi concrete non registrate sono `transient`.

```python
app.transient(ValidatoreOrdine)               # ogni servizio ne riceve uno nuovo
app.scoped(Connection, apri_connessione)      # tutti, nella stessa richiesta, la stessa
app.singleton(ClientHttp, crea_client)        # una per tutta l'applicazione
```

!!! info "`app_singleton`, non singleton globale"

    Un `app_singleton` è unico **per `Application`**, non per processo: due applicazioni nello
    stesso processo (per esempio in due test) hanno istanze diverse.

### Come scegliere

- Il servizio tiene uno **stato legato alla richiesta** (una connessione, una transazione,
  l'utente)? → `scoped`.
- È **costoso da creare** e sicuro da condividere tra richieste (un client HTTP, un pool)? →
  `app_singleton`.
- Altrimenti → `transient` (o nessuna registrazione).

## Gli errori sugli scope

**`ScopeMismatchError`**: un servizio dipende, anche indirettamente, da uno che vive **meno** di
lui. Il caso classico è un `app_singleton` che riceve una connessione `scoped`: la terrebbe viva
dopo la prima richiesta e la condividerebbe con tutte le altre. È un bug famoso dei container
di dependency injection, e Remige lo blocca:

```python
class CacheUtenti:                       # registrato come app_singleton
    def __init__(self, db: Connection) -> None:   # Connection è scoped
        self.db = db


app.singleton(CacheUtenti)
app.resolve(CacheUtenti)
# ScopeMismatchError: 'CacheUtenti' è app_singleton ma dipende da 'Connection', che è scoped:
# lo terrebbe vivo oltre la fine della richiesta. Registra 'CacheUtenti' come scoped.
```

La soluzione: fai diventare `scoped` il servizio, o passa la connessione ai metodi invece che
al costruttore.

**`NoActiveScopeError`**: si chiede un servizio `scoped` (o si chiama un metodo
[`@transactional`](../database/transactions.md)) fuori da uno scope. Apri uno scope con
`with app.scope():`; nel web lo apre `RemigeMiddleware`, nei comandi la console.

## L'isolamento: perché `contextvars`

Un singleton globale condivide lo stato tra tutte le richieste: due task asincroni o due thread
finirebbero sulla stessa connessione, con *race condition* e dati che passano da una richiesta
all'altra.

Remige mette lo **scope attivo** in un `ContextVar`. Python copia il contesto in ogni task
asincrono, e i `ContextVar` sono già separati tra thread: così ogni richiesta vede solo il suo
scope e le sue istanze `scoped`, anche quando le richieste si alternano.

!!! abstract "Il punto chiave"

    Il `Container` è condiviso, ma lo stato `scoped` **non vive nel container**: vive nello
    `Scope` puntato dal `contextvar`. È questa separazione a rendere l'isolamento reale.

### Vederlo all'opera

Due "richieste" girano **in parallelo** sullo stesso event loop e condividono la stessa
`Application`. Ognuna riceve la sua connessione, e la ritrova dopo l'`await`, anche se nel
frattempo l'altra richiesta è andata avanti:

<!-- test: esegui e confronta -->
```python
import asyncio
import itertools

from remige import Application, resolve

numeri = itertools.count(1)


class Connessione:
    """Una connessione finta: ha un numero, e close() lo stampa."""

    def __init__(self) -> None:
        self.numero = next(numeri)

    def close(self) -> None:  # Remige la chiama alla fine dello scope
        print(f"    chiusa la connessione #{self.numero}")


class Richiesta:
    def __init__(self, db: Connessione) -> None:
        self.db = db

    async def gestisci(self, nome: str) -> None:
        print(f"[{nome}] inizio, connessione #{self.db.numero}")
        await asyncio.sleep(0.05)  # intanto l'event loop esegue l'altra richiesta
        stessa = resolve(Connessione)  # dallo scope di QUESTA richiesta
        print(f"[{nome}] fine, connessione #{stessa.numero} (stessa: {stessa is self.db})")


app = Application()
app.scoped(Connessione)


async def richiesta(nome: str) -> None:
    async with app.scope_async():  # uno scope per richiesta
        await app.resolve(Richiesta).gestisci(nome)


async def main() -> None:
    await asyncio.gather(richiesta("REQ-1"), richiesta("REQ-2"))


asyncio.run(main())
```

```text
[REQ-1] inizio, connessione #1
[REQ-2] inizio, connessione #2
[REQ-1] fine, connessione #1 (stessa: True)
    chiusa la connessione #1
[REQ-2] fine, connessione #2 (stessa: True)
    chiusa la connessione #2
```

Le due richieste si intrecciano, ma ognuna tiene la sua connessione, chiusa alla fine del
suo scope. Questa garanzia è coperta da un test dedicato a ogni modifica del codice.

### Thread

Vale lo stesso con i thread: uno scope aperto in un thread è visibile solo lì. I framework che
eseguono gli endpoint `def` in un threadpool (come FastAPI) copiano il contesto nel thread, quindi
`resolve()` e `@transactional` vedono lo scope della richiesta. Vedi
[Integrazione web](../basics/web.md#endpoint-sincroni-e-thread).

## Uno scope a mano

Nel web e nella console gli scope si aprono da soli. In uno script, in un worker o in un test lo
apri tu:

```python
with app.scope():                     # codice sincrono
    app.resolve(Fatturazione).chiudi_mese()

async with app.scope_async():         # codice asincrono, con chiusure asincrone
    await app.resolve(Notifiche).invia_tutte()
```

Uno scope per **unità di lavoro**: un messaggio di una coda, un job, un file da importare. Così
ogni unità ha la sua connessione e le sue transazioni.
