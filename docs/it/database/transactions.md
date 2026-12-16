# Transazioni

Le dipendenze di Remige si dichiarano nel costruttore. `@transactional` è l'unico decoratore
perché fa una cosa diversa: aggiunge un **comportamento** attorno al metodo, cioè commit e
rollback.

```python
class AccountService:
    def __init__(self, db: DbConnection) -> None:
        self.db = db

    @transactional(DbConnection)
    def transfer(self, source: int, target: int, amount: int) -> None:
        self.db.execute("UPDATE accounts SET balance = balance - ? WHERE id = ?", (amount, source))
        self.db.execute("UPDATE accounts SET balance = balance + ? WHERE id = ?", (amount, target))
        # commit automatico; su eccezione -> rollback e rilancio
```

- `commit()` al termine del metodo;
- `rollback()` + rilancio dell'eccezione in caso di errore;
- i due metodi vengono chiamati solo se la connessione li espone, così funziona con `sqlite3`,
  `psycopg`, la `Session` di SQLAlchemy e altri driver.

## La connessione deve essere `scoped`

`@transactional(DbConnection)` prende la connessione dallo scope attivo. Perché sia la **stessa**
che il servizio ha ricevuto nel costruttore, deve essere registrata come `scoped`:

```python
app.scoped(DbConnection, make_connection)
```

Con un altro scope solleva `ScopeMismatchError`; fuori da uno scope `NoActiveScopeError`.

## Transazioni annidate

Se un metodo `@transactional` ne chiama un altro sulla stessa connessione, quello interno si
unisce alla transazione esterna: il commit avviene **una volta sola**, alla fine del metodo più
esterno.

```python
@transactional(DbConnection)
def close_month(self) -> None:
    self.transfer(1, 2, 100)   # nessun commit qui
    self.transfer(2, 3, 50)    # né qui
# commit unico alla fine di close_month
```

Se il metodo interno solleva un'eccezione e quello esterno la lascia propagare, il rollback
annulla tutto. Se invece quello esterno la intercetta e prosegue, il suo commit include anche le
modifiche fatte fin lì dal metodo interno.

## Driver asincroni

Con driver async (asyncpg, `AsyncSession` di SQLAlchemy, aiosqlite, ...) `commit`/`rollback` sono
coroutine: decora un metodo `async def` e Remige le attende.

```python
@transactional(DbConnection)
async def save(self, name: str) -> None:
    await self.db.execute("INSERT INTO users(name) VALUES (?)", (name,))
```

Su un metodo `def` con connessione async, `@transactional` solleva `AsyncResourceError` **prima**
di eseguirlo: meglio un errore esplicito di un commit perso in silenzio.

> **Roadmap.** Oggi la transazione è delimitata dal metodo. Una *Unit of Work* a livello di
> richiesta sposterà commit/rollback sul confine dello scope: vedi il [CHANGELOG](../prologue/changelog.md).
