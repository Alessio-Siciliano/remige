# Decoratori

Tutti i decoratori di Remige sono **async-aware**: applicati a una `async def` restituiscono un
wrapper asincrono che fa `await` della funzione reale, così l'iniezione e il commit/rollback
avvolgono l'esecuzione effettiva e non la semplice creazione della coroutine.

## `@inject(service_name, kwarg_name=None)`

Inietta un servizio risolto dal contesto come argomento keyword.

- `service_name`: nome del servizio registrato nel Container.
- `kwarg_name`: nome dell'argomento da valorizzare (default: `service_name`).
- Se il chiamante passa già quell'argomento, **non** viene sovrascritto (comodo nei test).

```python
@inject("mailer")
def benvenuto(utente, mailer=None):
    mailer.send(utente.email, "Benvenuto!")

# nome dell'argomento diverso dal servizio:
@inject("storage", kwarg_name="fs")
def salva(dati, fs=None):
    fs.write(dati)

# versione async:
@inject("mailer")
async def benvenuto_async(utente, mailer=None):
    await mailer.send_async(utente.email, "Benvenuto!")
```

Va eseguito dentro uno scope attivo, altrimenti solleva `NoActiveScopeError`:

```python
with app.scope():
    benvenuto(utente)
```

## `@with_db(db_key="db", kwarg_name="db")`

Inietta una connessione (tipicamente registrata come `scoped`) e gestisce la transazione:

- `commit()` al termine della funzione;
- `rollback()` + rilancio dell'eccezione in caso di errore.

`commit`/`rollback` vengono chiamati solo se la connessione li espone, così funziona con
`sqlite3` come con altri driver.

```python
@with_db()
def trasferisci(da, a, importo, db=None):
    db.execute("UPDATE conti SET saldo = saldo - ? WHERE id = ?", (importo, da))
    db.execute("UPDATE conti SET saldo = saldo + ? WHERE id = ?", (importo, a))
    # commit automatico; su eccezione -> rollback automatico
```

Più funzioni `@with_db` nello stesso scope ricevono la **stessa** connessione (scope `scoped`):

```python
with app.scope():
    trasferisci(1, 2, 100)   # stessa connessione
    registra_log(...)        # stessa connessione
```

### Driver asincroni

Con driver async (asyncpg, `AsyncSession` di SQLAlchemy, aiosqlite, ...) `commit`/`rollback` sono
coroutine: decora una funzione `async def` e Remige le attende.

```python
@with_db()
async def salva(utente, db=None):
    await db.execute("INSERT INTO users(name) VALUES (?)", (utente,))
    # commit atteso automaticamente
```

Su una funzione `def` con connessione async, `@with_db` solleva `AsyncResourceError` **prima** di
eseguirla: meglio un errore esplicito di un commit perso in silenzio.

> **Nota di design (roadmap).** Oggi `@with_db` fa commit *per funzione decorata*. Per una vera
> *Unit of Work* a livello di richiesta, il commit/rollback andrà spostato sul confine dello scope:
> è nella [roadmap](../CHANGELOG.md).

## Scrivere un proprio decoratore

Il pattern è sempre lo stesso: risolvi dal contesto con `get_active_scope()`.

```python
import functools
from remige import get_active_scope

def with_cache(key="cache"):
    def deco(func):
        @functools.wraps(func)
        def wrapper(*a, **kw):
            kw.setdefault("cache", get_active_scope().resolve(key))
            return func(*a, **kw)
        return wrapper
    return deco
```
