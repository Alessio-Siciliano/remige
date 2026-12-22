---
template: splash
title: Remige
head_title: Leggero come una piuma, solido come un'ala
hide:
  - navigation
  - toc
eyebrow: Framework Python · 3.12+
hero_title: Leggero come una piuma, solido come un'ala.
hero_tagline: Remige è un framework Python modulare. I servizi dichiarano le dipendenze nel costruttore, il container le costruisce leggendo i tipi, e ogni richiesta vive nel suo scope isolato. Database, migrazioni, mail, cache e CLI sono già inclusi.
primary_label: Inizia
primary_link: getting-started/installation/
secondary_label: Il primo progetto
secondary_link: getting-started/first-project/
install_hint: Senza dipendenze. Con PostgreSQL pip install "remige[postgres]"
---

## Perché Remige

Le *remiganti* sono le penne dell'ala che danno la spinta al volo. Remige vuole essere questo
per la tua applicazione: niente codice di contorno, solo quello che serve.

<div class="cards">
<article class="card">

<h3>Leggero, zero dipendenze</h3>

Solo la libreria standard di Python. I driver (PostgreSQL, ...) sono extra facoltativi.

</article>
<article class="card">

<h3>Tipi veri</h3>

`app.resolve(UserService)` restituisce uno `UserService`: niente chiavi di testo, e mypy
controlla tutto.

</article>
<article class="card">

<h3>Isolamento per richiesta</h3>

Lo stato `scoped` vive in un `contextvar`: task asincroni e thread non si pestano mai i piedi.

[→ Scope e isolamento](under-the-hood/scopes.md)

</article>
<article class="card">

<h3>Errori, non bug</h3>

Dipendenze circolari, singleton che catturano una connessione, impostazioni mancanti:
Remige si ferma all'avvio, con un messaggio chiaro.

</article>
<article class="card">

<h3>Tutto incluso</h3>

Database con migrazioni e seeder, mail, storage, cache e log, configurati da `.env` e
sostituibili.

[→ Moduli inclusi](modules/index.md)

</article>
<article class="card">

<h3>Pronto per l'async</h3>

Connessioni asincrone, comandi `async def`, un middleware per FastAPI, Starlette e ogni
framework ASGI.

[→ Integrazione web](modules/web.md)

</article>
</div>

## Come funziona

Quattro idee, e hai già capito Remige.

<div class="rm-steps">

### Scrivi classi normali

Un servizio dice cosa gli serve con i tipi dei parametri del costruttore. Nessun decoratore,
nessuna registrazione.

```python title="app/services/registration.py"
class Registration:
    def __init__(self, users: UserRepository, mailer: Mailer) -> None:
        self.users = users
        self.mailer = mailer

    def register(self, email: str) -> None:
        self.users.add(email)
        self.mailer.send(Message(to=email, subject="Welcome!", text="Thanks for signing up."))
```

### `resolve()` costruisce l'oggetto per te

Senza Remige crei a mano ogni pezzo, nell'ordine giusto, ovunque ti serva. Con Remige chiedi
l'oggetto finito:

```python
# a mano: ogni pezzo, nell'ordine giusto, ovunque ti serva
registration = Registration(UserRepository(connection), Mailer(transport))

# con Remige: lo stesso oggetto, pronto da usare
registration = app.resolve(Registration)
registration.register("ada@example.com")
```

`resolve()` esegue i costruttori che servono, prima le dipendenze, e restituisce l'oggetto
finito. Non chiama altro: `register()` lo chiami tu.

### Registri solo quello che Remige non può indovinare

Una classe che chiede solo altre classi non ha bisogno di niente: Remige ne crea una nuova ogni
volta (`transient`). Un valore, come la chiave di un servizio di pagamento, Remige non può
inventarselo: gli dici tu come creare l'oggetto, una volta, all'avvio.

```python title="providers/app_provider.py"
class AppProvider(ServiceProvider):
    def register(self) -> None:
        config = self.app.config
        self.app.singleton(Payments, lambda: CardPayments(api_key=config.require("PAYMENTS_KEY")))
```

`singleton` non crea ancora niente: dice che ce n'è uno solo, creato la prima volta che serve e
poi condiviso da tutti. Chi chiede `Payments` riceve quel `CardPayments`; nei test
`app.override()` lo sostituisce con uno finto, senza toccare le classi che lo usano.

### Ogni richiesta ha il suo scope

Dentro uno scope (una richiesta web, un comando, un job) chi chiede la connessione al database
riceve sempre la stessa, così tutta la richiesta è una sola transazione. Alla fine dello scope
Remige la chiude, anche se qualcosa è andato storto. `DatabaseProvider` la registra già così
(`scoped`).

```python
with app.scope():                                     # una "richiesta"
    app.resolve(Registration).register("ada@example.com")
# qui la connessione è già chiusa
```

Le tre durate una accanto all'altra, in un ristorante:
[Scope e isolamento](under-the-hood/scopes.md#un-esempio-completo-un-ristorante).

</div>

## Tutto quello che serve a un'applicazione

<div class="cards">
<article class="card">

<h3>Database</h3>

`Connection` per SQLite e PostgreSQL, query con i dizionari, `insert`/`update`/`delete`
senza SQL, connessioni asincrone e pool.

[→ Connessioni e query](database/getting-started.md)

</article>
<article class="card">

<h3>Schema builder e migrazioni</h3>

Tabelle, colonne e indici in Python, con l'SQL giusto per ogni database. Migrazioni
versionate, rollback, `--pretend`.

[→ Migrazioni](database/migrations.md)

</article>
<article class="card">

<h3>Seeder e dati</h3>

Dati iniziali e di prova, import ed export in SQL, anche da un database all'altro.

[→ Import ed export](database/import-export.md)

</article>
<article class="card">

<h3>Console</h3>

`remige migrate`, `remige db:seed`, ... e i tuoi comandi, come classi con le dipendenze
nel costruttore.

[→ Console](modules/console.md)

</article>
<article class="card">

<h3>Mail, storage, cache, log</h3>

Interfacce con implementazioni pronte e finte per i test, scelte dalle impostazioni.

[→ Approfondimenti](modules/index.md)

</article>
<article class="card">

<h3>Test</h3>

`app.override()` sostituisce un servizio con uno finto per un blocco, poi rimette quello
vero.

[→ Testare un'applicazione](getting-started/testing.md)

</article>
</div>

## Un assaggio

<div class="tabset">
<div class="tablist" role="tablist">
<button role="tab" id="tg1-t0" aria-selected="true" aria-controls="tg1-p0">Servizio</button>
<button role="tab" id="tg1-t1" aria-selected="false" aria-controls="tg1-p1" tabindex="-1">Migrazione</button>
<button role="tab" id="tg1-t2" aria-selected="false" aria-controls="tg1-p2" tabindex="-1">Endpoint FastAPI</button>
<button role="tab" id="tg1-t3" aria-selected="false" aria-controls="tg1-p3" tabindex="-1">Terminale</button>
</div>
<div role="tabpanel" id="tg1-p0" aria-labelledby="tg1-t0">


```python title="app/services/account.py"
from remige import transactional
from remige.modules.database import Connection


class AccountService:
    def __init__(self, db: Connection) -> None:
        self.db = db

    @transactional(Connection)        # commit alla fine, rollback se fallisce
    def transfer(self, source: int, target: int, amount: int) -> None:
        self.db.execute("UPDATE accounts SET balance = balance - ? WHERE id = ?", (amount, source))
        self.db.execute("UPDATE accounts SET balance = balance + ? WHERE id = ?", (amount, target))
```

</div>
<div role="tabpanel" id="tg1-p1" aria-labelledby="tg1-t1" hidden>


```python title="database/migrations/2026_12_11_090000_create_accounts_table.py"
from remige.modules.database import Connection, Migration


class CreateAccountsTable(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("accounts") as table:
            table.id()
            table.string("owner")
            table.integer("balance").default(0)
            table.timestamps()

    def down(self, db: Connection) -> None:
        with self.schema.table("accounts") as table:
            table.drop()
```

</div>
<div role="tabpanel" id="tg1-p2" aria-labelledby="tg1-t2" hidden>


```python
from typing import Annotated

from fastapi import Depends, FastAPI
from remige import resolve
from remige.asgi import RemigeMiddleware

api = FastAPI()
api.add_middleware(RemigeMiddleware, application=app)   # uno scope per richiesta

Accounts = Annotated[AccountService, Depends(lambda: resolve(AccountService))]


@api.post("/transfers")
def transfer(accounts: Accounts) -> dict[str, str]:
    accounts.transfer(1, 2, 100)
    return {"status": "done"}
```

</div>
<div role="tabpanel" id="tg1-p3" aria-labelledby="tg1-t3" hidden>


```text
$ remige make:migration create_accounts_table
Created: database/migrations/2026_12_11_090000_create_accounts_table.py
$ remige migrate --seed
Migrated: 2026_12_11_090000_create_accounts_table
Seeded: DatabaseSeeder
```

</div>
</div>
