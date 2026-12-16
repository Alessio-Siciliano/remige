---
template: home.html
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

<div class="grid cards" markdown>

-   :material-feather:{ .lg .middle } **Leggero, zero dipendenze**

    ---

    Solo la libreria standard di Python. I driver (PostgreSQL, ...) sono extra facoltativi.

-   :material-code-tags-check:{ .lg .middle } **Tipi veri**

    ---

    `app.resolve(UserService)` restituisce uno `UserService`: niente chiavi di testo, e mypy
    controlla tutto.

-   :material-shield-lock-outline:{ .lg .middle } **Isolamento per richiesta**

    ---

    Lo stato `scoped` vive in un `contextvar`: task asincroni e thread non si pestano mai i piedi.

    [:octicons-arrow-right-24: Scope e isolamento](architecture/scopes.md)

-   :material-alert-decagram-outline:{ .lg .middle } **Errori, non bug**

    ---

    Dipendenze circolari, singleton che catturano una connessione, impostazioni mancanti:
    Remige si ferma all'avvio, con un messaggio chiaro.

-   :material-battery-charging-high:{ .lg .middle } **Tutto incluso**

    ---

    Database con migrazioni e seeder, mail, storage, zip, cache e log, configurati da `.env` e
    sostituibili.

    [:octicons-arrow-right-24: Moduli inclusi](digging-deeper/modules.md)

-   :material-lightning-bolt-outline:{ .lg .middle } **Pronto per l'async**

    ---

    Connessioni asincrone, comandi `async def`, un middleware per FastAPI, Starlette e ogni
    framework ASGI.

    [:octicons-arrow-right-24: Integrazione web](basics/web.md)

</div>

## Come funziona

Tre idee, e hai già capito Remige.

<div class="rm-steps" markdown>

### Le dipendenze stanno nel costruttore

Un servizio dice di cosa ha bisogno con i tipi dei parametri. Niente decoratori, niente
registrazioni per le classi concrete.

```python
class Registration:
    def __init__(self, users: UserRepository, mailer: Mailer) -> None:
        self.users = users
        self.mailer = mailer
```

### Il container costruisce tutto il grafo

`resolve()` legge i tipi, crea le dipendenze (e le loro dipendenze) e te le collega.

```python
app = Application(providers=[DatabaseProvider, MailProvider])

with app.scope():                                   # una "richiesta"
    app.resolve(Registration).register("ada@example.com")
```

### Ogni richiesta ha il suo scope

Dentro uno scope tutti ricevono la stessa connessione. Alla fine dello scope Remige la chiude,
anche se qualcosa è andato storto.

```python
app.scoped(Connection, open_connection)     # una per richiesta, chiusa alla fine
app.singleton(Payments, CardPayments)       # una per applicazione
app.transient(Validator)                    # nuova a ogni richiesta del servizio
```

</div>

## Tutto quello che serve a un'applicazione

<div class="grid cards" markdown>

-   :material-database-outline:{ .lg .middle } **Database**

    ---

    `Connection` per SQLite e PostgreSQL, query con i dizionari, `insert`/`update`/`delete`
    senza SQL, connessioni asincrone e pool.

    [:octicons-arrow-right-24: Connessioni e query](database/getting-started.md)

-   :material-table-cog:{ .lg .middle } **Schema builder e migrazioni**

    ---

    Tabelle, colonne e indici in Python, con l'SQL giusto per ogni database. Migrazioni
    versionate, rollback, `--pretend`.

    [:octicons-arrow-right-24: Migrazioni](database/migrations.md)

-   :material-sprout-outline:{ .lg .middle } **Seeder e dati**

    ---

    Dati iniziali e di prova, import ed export in SQL, anche da un database all'altro.

    [:octicons-arrow-right-24: Import ed export](database/import-export.md)

-   :material-console:{ .lg .middle } **Console**

    ---

    `remige migrate`, `remige db:seed`, ... e i tuoi comandi, come classi con le dipendenze
    nel costruttore.

    [:octicons-arrow-right-24: Console](basics/console.md)

-   :material-email-fast-outline:{ .lg .middle } **Mail, storage, cache, log**

    ---

    Interfacce con implementazioni pronte e finte per i test, scelte dalle impostazioni.

    [:octicons-arrow-right-24: Approfondimenti](digging-deeper/modules.md)

-   :material-test-tube:{ .lg .middle } **Test**

    ---

    `app.override()` sostituisce un servizio con uno finto per un blocco, poi rimette quello
    vero.

    [:octicons-arrow-right-24: Testare un'applicazione](testing/index.md)

</div>

## Un assaggio

=== "Servizio"

    ```python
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

=== "Migrazione"

    ```python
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

=== "Endpoint FastAPI"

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

=== "Terminale"

    ```text
    $ remige make:migration create_accounts_table
    Creata: database/migrations/2026_12_11_090000_create_accounts_table.py
    $ remige migrate --seed
    Eseguita: 2026_12_11_090000_create_accounts_table
    Seeder eseguito: DatabaseSeeder
    ```

<div class="rm-cta" markdown>

## Pronto a decollare?

In cinque minuti hai un'applicazione con database, migrazioni e un comando tuo.

[Installa Remige](getting-started/installation.md){ .md-button .md-button--primary }
[Leggi l'architettura](architecture/lifecycle.md){ .md-button }

</div>
