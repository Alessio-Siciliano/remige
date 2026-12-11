# Transazioni

Le dipendenze di Remige si dichiarano nel costruttore. `@transactional` è l'unico decoratore
perché fa una cosa diversa: aggiunge un **comportamento** attorno al metodo, cioè commit e
rollback.

```python
class ContiService:
    def __init__(self, db: Connessione) -> None:
        self.db = db

    @transactional(Connessione)
    def trasferisci(self, da: int, a: int, importo: int) -> None:
        self.db.execute("UPDATE conti SET saldo = saldo - ? WHERE id = ?", (importo, da))
        self.db.execute("UPDATE conti SET saldo = saldo + ? WHERE id = ?", (importo, a))
        # commit automatico; su eccezione -> rollback e rilancio
```

- `commit()` al termine del metodo;
- `rollback()` + rilancio dell'eccezione in caso di errore;
- i due metodi vengono chiamati solo se la connessione li espone, così funziona con `sqlite3`,
  `psycopg`, la `Session` di SQLAlchemy e altri driver.

## La connessione deve essere `scoped`

`@transactional(Connessione)` prende la connessione dallo scope attivo. Perché sia la **stessa**
che il servizio ha ricevuto nel costruttore, deve essere registrata come `scoped`:

```python
app.scoped(Connessione, crea_connessione)
```

Con un altro scope solleva `ScopeMismatchError`; fuori da uno scope `NoActiveScopeError`.

## Transazioni annidate

Se un metodo `@transactional` ne chiama un altro sulla stessa connessione, quello interno si
unisce alla transazione esterna: il commit avviene **una volta sola**, alla fine del metodo più
esterno.

```python
@transactional(Connessione)
def chiudi_mese(self) -> None:
    self.trasferisci(1, 2, 100)   # nessun commit qui
    self.trasferisci(2, 3, 50)    # né qui
# commit unico alla fine di chiudi_mese
```

Se il metodo interno solleva un'eccezione e quello esterno la lascia propagare, il rollback
annulla tutto. Se invece quello esterno la intercetta e prosegue, il suo commit include anche le
modifiche fatte fin lì dal metodo interno.

## Driver asincroni

Con driver async (asyncpg, `AsyncSession` di SQLAlchemy, aiosqlite, ...) `commit`/`rollback` sono
coroutine: decora un metodo `async def` e Remige le attende.

```python
@transactional(Connessione)
async def salva(self, nome: str) -> None:
    await self.db.execute("INSERT INTO users(name) VALUES (?)", (nome,))
```

Su un metodo `def` con connessione async, `@transactional` solleva `AsyncResourceError` **prima**
di eseguirlo: meglio un errore esplicito di un commit perso in silenzio.

> **Roadmap.** Oggi la transazione è delimitata dal metodo. Una *Unit of Work* a livello di
> richiesta sposterà commit/rollback sul confine dello scope: vedi il [CHANGELOG](../prologue/changelog.md).
