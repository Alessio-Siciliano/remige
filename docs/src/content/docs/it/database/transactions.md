---
title: "Transazioni"
---

Le dipendenze di Remige si dichiarano nel costruttore. `@transactional` è l'unico decoratore
perché fa una cosa diversa: aggiunge un **comportamento** attorno al metodo, cioè commit e
rollback.

```python title="app/services/account.py"
from remige import transactional
from remige.modules.database import Connection


class AccountService:
    def __init__(self, db: Connection) -> None:
        self.db = db

    @transactional(Connection)
    def transfer(self, source: int, target: int, amount: int) -> None:
        self.db.execute("UPDATE accounts SET balance = balance - ? WHERE id = ?", (amount, source))
        self.db.execute("UPDATE accounts SET balance = balance + ? WHERE id = ?", (amount, target))
        # commit automatico; su eccezione -> rollback e rilancio
```

- `commit()` al termine del metodo;
- `rollback()` + rilancio dell'eccezione in caso di errore;
- i due metodi vengono chiamati solo se la connessione li ha, così `@transactional` funziona
  anche con una connessione tua (`sqlite3`, `psycopg`, la `Session` di SQLAlchemy, ...).

| Funzione | Async | Cosa fa |
|---|---|---|
| `transactional(connection)` | — | decora un metodo: `commit()` alla fine, `rollback()` e rilancio dell'eccezione in caso di errore. `connection` è la classe con cui la connessione è registrata (`Connection`, `AsyncConnection` o una tua). Su un metodo `async def` attende `commit` e `rollback` |

## La connessione deve essere `scoped`

`@transactional(Connection)` prende la connessione dallo scope attivo. Perché sia la **stessa**
che il servizio ha ricevuto nel costruttore, deve essere registrata come `scoped`.
`DatabaseProvider` registra già così `Connection` e `AsyncConnection`. Con una connessione tua,
la registri tu:

```python
app.scoped(MyConnection, make_connection)
```

Con un altro scope solleva `ScopeMismatchError`; fuori da uno scope `NoActiveScopeError`.

## Transazioni annidate

Se un metodo `@transactional` ne chiama un altro sulla stessa connessione, quello interno si
unisce alla transazione esterna: il commit avviene **una volta sola**, alla fine del metodo più
esterno.

```python
@transactional(Connection)
def close_month(self) -> None:
    self.transfer(1, 2, 100)   # nessun commit qui
    self.transfer(2, 3, 50)    # né qui
# commit unico alla fine di close_month
```

Se il metodo interno solleva un'eccezione e quello esterno la lascia propagare, il rollback
annulla tutto. Se invece quello esterno la intercetta e prosegue, il suo commit include anche le
modifiche fatte fin lì dal metodo interno.

## Dopo il commit: job ed eventi

Alcune azioni dentro una transazione aspettano il commit, così nessuno vede dati che potrebbero
ancora essere annullati:

- un job messo in coda con `queue.push(...)` ([Code](../modules/queues.md#2-mettere-in-coda-un-job));
- un listener con `after_commit = True` ([Eventi](../modules/events.md#5-dopo-il-commit-after_commit)).

Partono dopo il commit del metodo più esterno, nell'ordine in cui sono stati chiesti. Con un
rollback vengono scartati: nessuna email per un ordine che non esiste. Fuori da una transazione
partono subito.

## Driver asincroni

Con `AsyncConnection` (e altri driver async: asyncpg, `AsyncSession` di SQLAlchemy, aiosqlite,
...) `commit`/`rollback` sono coroutine: decora un metodo `async def` e Remige le attende.

```python
@transactional(AsyncConnection)
async def save(self, name: str) -> None:
    await self.db.execute("INSERT INTO users(name) VALUES (?)", (name,))
```

Su un metodo `def` con connessione async, `@transactional` solleva `AsyncResourceError` **prima**
di eseguirlo: meglio un errore esplicito di un commit perso in silenzio. Lo stesso succede se,
dopo il commit di un metodo `def`, aspetta un listener con `async def handle`: il metodo deve
essere `async def`.

> **Roadmap.** Oggi la transazione è delimitata dal metodo. Una *Unit of Work* a livello di
> richiesta sposterà commit/rollback sul confine dello scope: vedi il [CHANGELOG](../project/changelog.md).
