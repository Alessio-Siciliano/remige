---
title: "Scope e isolamento"
---

Ogni servizio ha uno **scope**: quanto vive la sua istanza, e chi la condivide. È la decisione
più importante quando si registra un servizio, e la garanzia su cui si regge Remige: due
richieste contemporanee non condividono mai lo stato.

## Perché esistono gli scope

Immagina un server web che gestisce due richieste nello stesso istante — una di Ada e una di Bob:

- Se entrambe le richieste condividessero **una sola connessione globale al database**, un
  `ROLLBACK` quando la richiesta di Bob fallisce annullerebbe anche l'`INSERT` appena eseguito da
  Ada.
- Al contrario, se ogni classe dentro la richiesta di Ada aprisse **una connessione diversa**
  (`UserRepository` ne apre una, `OrderRepository` ne apre un'altra), una transazione nella
  richiesta di Ada non potrebbe confermarle o annullarle insieme.

Quello che serve è **una connessione per richiesta**: condivisa da tutti i servizi che lavorano
alla richiesta di Ada, invisibile alla richiesta di Bob, e chiusa automaticamente appena la
richiesta di Ada finisce. In Remige questo confine — una richiesta HTTP, un comando CLI, un job
della coda — si chiama **scope** (`with app.scope():`).

## I tre scope

| Scope | Registrazione | Quanto vive | Usalo per |
|---|---|---|---|
| `transient` | `app.transient(...)` | nuova istanza a ogni risoluzione | validatori, DTO, oggetti senza stato |
| `scoped` | `app.scoped(...)` | una per scope (richiesta, task, comando) | connessioni al database, sessioni, l'utente corrente |
| `app_singleton` | `app.singleton(...)` | una per `Application` | client HTTP, logger, cache, configurazione |

Le classi concrete non registrate sono `transient`.

```python
app.transient(OrderValidator)                 # ogni servizio ne riceve uno nuovo
app.scoped(Connection, open_connection)       # tutti, nella stessa richiesta, la stessa
app.singleton(HttpClient, make_client)        # una per tutta l'applicazione
```

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">`app_singleton`, non singleton globale</span>


Un `app_singleton` è unico **per `Application`**, non per processo: due applicazioni nello
stesso processo (per esempio in due test) hanno istanze diverse.

</div>
</div>

### Come scegliere

- Il servizio tiene uno **stato legato alla richiesta** (una connessione, una transazione,
  l'utente)? → `scoped`.
- È **costoso da creare** e sicuro da condividere tra richieste (un client HTTP, un pool)? →
  `app_singleton`.
- Altrimenti → `transient` (o nessuna registrazione).

### Un esempio completo: un ristorante

Le tre durate una accanto all'altra, in un ristorante. Il forno (`Oven`) e la cassa
(`CashRegister`) servono tutto il ristorante per tutto il giorno: `singleton`. Ogni cliente ha il
suo conto (`Bill`), condiviso dal cameriere (`Waiter`) e dal cuoco (`Cook`) di quel tavolo e
chiuso quando il cliente se ne va: `scoped`. Ognuno prende un tovagliolo nuovo (`Napkin`):
`transient`. Ogni cliente è uno scope: in un'applicazione, una richiesta, un comando o un job.

<!-- test: run and compare -->
```python title="example.py"
from remige import Application, Config

PRICES = {"pizza": 8, "beer": 5, "cover charge": 2}


class Oven:
    def __init__(self, gas_code: str) -> None:
        print(f"    [oven lit with code {gas_code}]")

    def bake(self, dish: str) -> str:
        return f"baked {dish}"


class CashRegister:
    def __init__(self) -> None:
        print("    [cash register opened]")
        self.takings = 0

    def take(self, euros: int) -> None:
        self.takings += euros


class Bill:
    def __init__(self, register: CashRegister) -> None:
        print("    [bill opened]")
        self.register = register
        self.items: list[str] = []

    def add(self, item: str) -> None:
        self.items.append(item)

    def close(self) -> None:  # Remige la chiama alla fine dello scope
        total = sum(PRICES[item] for item in self.items)
        self.register.take(total)
        print(f"    [bill closed: {self.items} = {total} euros, into the register]")


class Napkin:
    taken = 0  # quanti, in tutta la giornata

    def __init__(self) -> None:
        Napkin.taken += 1
        self.number = Napkin.taken
        print(f"    [napkin #{self.number}]")


class Waiter:
    def __init__(self, bill: Bill, napkin: Napkin) -> None:
        self.bill = bill
        self.napkin = napkin

    def order(self, dish: str) -> None:
        self.bill.add(dish)

    def serve(self, dish: str) -> None:
        print(f"    the waiter serves the {dish} with napkin #{self.napkin.number}")


class Cook:
    def __init__(self, oven: Oven, bill: Bill, napkin: Napkin) -> None:
        self.oven = oven
        self.bill = bill
        self.napkin = napkin

    def prepare(self, dish: str) -> str:
        print(f"    the cook wipes their hands with napkin #{self.napkin.number}")
        self.bill.add("cover charge")
        return self.oven.bake(dish)


# le istruzioni: una volta, all'avvio (in un progetto, nel register() di un provider)
app = Application(config=Config({"OVEN_GAS_CODE": "1234"}))
app.singleton(Oven, lambda: Oven(gas_code=app.config.require("OVEN_GAS_CODE")))
app.singleton(CashRegister)
app.scoped(Bill)
# Napkin, Waiter e Cook: nessuna riga, quindi sono transient (uno nuovo ogni volta)

# la giornata: ogni cliente è uno scope (in un progetto: una richiesta, un comando, un job)
orders = {"Ada": ["pizza"], "Bob": ["pizza", "beer"]}
for customer, dishes in orders.items():
    print(f"{customer} arrives")
    with app.scope():
        waiter = app.resolve(Waiter)
        cook = app.resolve(Cook)
        for dish in dishes:
            waiter.order(dish)
        waiter.serve(cook.prepare("pizza"))
        print("    same bill?", waiter.bill is cook.bill)
        print("    same napkin?", waiter.napkin is cook.napkin)
    print(f"{customer} leaves\n")

register = app.resolve(CashRegister)
print(f"End of the day: {register.takings} euros in the register, {Napkin.taken} napkins")
```

```text
Ada arrives
    [cash register opened]
    [bill opened]
    [napkin #1]
    [oven lit with code 1234]
    [napkin #2]
    the cook wipes their hands with napkin #2
    the waiter serves the baked pizza with napkin #1
    same bill? True
    same napkin? False
    [bill closed: ['pizza', 'cover charge'] = 10 euros, into the register]
Ada leaves

Bob arrives
    [bill opened]
    [napkin #3]
    [napkin #4]
    the cook wipes their hands with napkin #4
    the waiter serves the baked pizza with napkin #3
    same bill? True
    same napkin? False
    [bill closed: ['pizza', 'beer', 'cover charge'] = 15 euros, into the register]
Bob leaves

End of the day: 25 euros in the register, 4 napkins
```

Cosa mostra l'output:

| Classe | Registrazione | Quanti oggetti nella giornata |
|---|---|---|
| `Oven`, `CashRegister` | `app.singleton(...)` | uno per classe, condiviso da tutti |
| `Bill` | `app.scoped(Bill)` | uno per cliente, condiviso al suo tavolo |
| `Napkin`, `Waiter`, `Cook` | nessuna: `transient` di default | uno nuovo ogni volta che serve |

- **`singleton`**: il forno e la cassa nascono una volta sola, la prima volta che una classe ne
  ha bisogno, non quando si esegue `app.singleton`. Bob paga nella stessa cassa di Ada: a fine
  giornata contiene 25 euro. `Oven` va registrato comunque: chiede una `str`, che Remige non può
  inventarsi.
- **`scoped`**: il cameriere e il cuoco dello stesso cliente ricevono lo stesso conto
  (`same bill? True`), e quello di Bob riparte vuoto. Quando il blocco `with` finisce, Remige
  chiama `close()`, anche se qualcosa è andato storto.
- **`transient`**: niente da registrare, è ciò che succede a ogni classe senza una riga. Ogni
  classe che chiede un tovagliolo ne riceve uno suo:
  il n. 1 al cameriere, il n. 2 al cuoco (`same napkin? False`).

`Bill` vive meno di `CashRegister` e la riceve: si può. Il contrario, una cassa che tiene un
conto, passerebbe il conto di Ada a tutti i clienti dopo di lei: Remige lo blocca con
[`ScopeMismatchError`](#gli-errori-sugli-scope).

## Gli errori sugli scope

**`ScopeMismatchError`**: un servizio dipende, anche indirettamente, da uno che vive **meno** di
lui. Il caso classico è un `app_singleton` che riceve una connessione `scoped`: la terrebbe viva
dopo la prima richiesta e la condividerebbe con tutte le altre. È un bug famoso dei container
di dependency injection, e Remige lo blocca:

```python title="app/services/user_cache.py"
class UserCache:                         # registrato come app_singleton
    def __init__(self, db: Connection) -> None:   # Connection è scoped
        self.db = db


app.singleton(UserCache)
app.resolve(UserCache)
# ScopeMismatchError: 'UserCache' is app_singleton but depends on 'Connection', which is scoped:
# it would keep it alive past the end of the request. Register 'UserCache' as scoped.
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

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">Il punto chiave</span>


Il `Container` è condiviso, ma lo stato `scoped` **non vive nel container**: vive nello
`Scope` puntato dal `contextvar`. È questa separazione a rendere l'isolamento reale.

</div>
</div>

### Vederlo all'opera

Due "richieste" girano **in parallelo** sullo stesso event loop e condividono la stessa
`Application`. Ognuna riceve la sua connessione, e la ritrova dopo l'`await`, anche se nel
frattempo l'altra richiesta è andata avanti:

<!-- test: run and compare -->
```python title="example.py"
import asyncio
import itertools

from remige import Application, resolve

numbers = itertools.count(1)


class DbConnection:
    """Una connessione finta: ha un numero, e close() lo stampa."""

    def __init__(self) -> None:
        self.number = next(numbers)

    def close(self) -> None:  # Remige la chiama alla fine dello scope
        print(f"    closed connection #{self.number}")


class Request:
    def __init__(self, db: DbConnection) -> None:
        self.db = db

    async def handle(self, name: str) -> None:
        print(f"[{name}] start, connection #{self.db.number}")
        await asyncio.sleep(0.05)  # intanto l'event loop esegue l'altra richiesta
        same = resolve(DbConnection)  # dallo scope di QUESTA richiesta
        print(f"[{name}] end, connection #{same.number} (same: {same is self.db})")


app = Application()
app.scoped(DbConnection)


async def request(name: str) -> None:
    async with app.scope_async():  # uno scope per richiesta
        await app.resolve(Request).handle(name)


async def main() -> None:
    await asyncio.gather(request("REQ-1"), request("REQ-2"))


asyncio.run(main())
```

```text
[REQ-1] start, connection #1
[REQ-2] start, connection #2
[REQ-1] end, connection #1 (same: True)
    closed connection #1
[REQ-2] end, connection #2 (same: True)
    closed connection #2
```

Le due richieste si intrecciano, ma ognuna tiene la sua connessione, chiusa alla fine del
suo scope. Questa garanzia è coperta da un test dedicato a ogni modifica del codice.

### Thread

Vale lo stesso con i thread: uno scope aperto in un thread è visibile solo lì. I framework che
eseguono gli endpoint `def` in un threadpool (come FastAPI) copiano il contesto nel thread, quindi
`resolve()` e `@transactional` vedono lo scope della richiesta. Vedi
[Integrazione web](../modules/web.md#endpoint-sincroni-e-thread).

## Uno scope a mano

Nel web e nella console gli scope si aprono da soli. In uno script, in un worker o in un test lo
apri tu:

```python
with app.scope():                     # codice sincrono
    app.resolve(Billing).close_month()

async with app.scope_async():         # codice asincrono, con chiusure asincrone
    await app.resolve(Notifications).send_all()
```

Uno scope per **unità di lavoro**: un messaggio di una coda, un job, un file da importare. Così
ogni unità ha la sua connessione e le sue transazioni.
