---
title: "Testare un'applicazione"
---

Remige è fatto per essere testato. Le dipendenze stanno nel costruttore, quindi un servizio si
prova anche **senza container**, passandogli oggetti finti a mano. Quando serve tutta
l'applicazione, `app.override()` sostituisce un servizio solo per la durata di un blocco.

Gli esempi usano [pytest](https://docs.pytest.org/), ma valgono con qualsiasi strumento.

## Senza container

Il modo più semplice: costruisci il servizio a mano.

```python
from remige.modules.mail import FakeMailer


def test_welcome_sends_the_email() -> None:
    mailer = FakeMailer()  # un Mailer che tiene le email invece di inviarle
    Welcome(mailer).send("ada@example.com", "Ada")   # niente Application
    mailer.assert_sent(to="ada@example.com", subject="Welcome!")
```

Va bene per la logica di un servizio. Quando entrano in gioco scope, transazioni o molte
dipendenze, conviene l'applicazione vera.

## Un'applicazione per i test

Una fixture crea un'applicazione con una [`Config`](../getting-started/configuration.md#una-config-scritta-a-mano)
scritta a mano: niente `.env`, niente email vere, e l'unico file è il database, nella cartella
temporanea di pytest (`tmp_path`).

```python title="tests/conftest.py"
from pathlib import Path

import pytest

from bootstrap.app import ENABLED_PROVIDERS
from remige import Application, Config


@pytest.fixture
def app(tmp_path: Path) -> Application:
    config = Config(
        {
            "APP_ENV": "testing",
            "DATABASE_URL": f"sqlite:///{tmp_path / 'database.sqlite3'}",
            "MAIL_DRIVER": "log",
            "STORAGE_ROOT": str(tmp_path / "storage"),
        }
    )
    application = Application(providers=ENABLED_PROVIDERS, config=config)
    yield application
    application.shutdown()
```

Ogni test riceve un'applicazione nuova: singleton, cache e file dello storage non passano da un
test all'altro. I provider sono gli stessi di `bootstrap/app.py` (`ENABLED_PROVIDERS`), quindi i
test hanno gli stessi moduli dell'applicazione; le impostazioni di un modulo non attivo vengono
semplicemente ignorate. Un progetto creato con [`remige new`](../getting-started/installation.md#creare-un-progetto-remige-new)
ha già questa fixture, in `tests/conftest.py`.

## Sostituire un servizio: `override`

`app.override(Type, obj)` sostituisce un servizio **solo dentro il blocco `with`**: chi lo
chiede (anche indirettamente, via autowiring) riceve l'oggetto finto. All'uscita torna quello
vero.

```python
from remige.modules.mail import FakeMailer, Mailer


def test_sign_up_sends_the_email(app: Application) -> None:
    fake = FakeMailer()
    with app.override(Mailer, fake), app.scope():
        app.resolve(SignUp).register("ada@example.com")
    assert fake.sent_to("ada@example.com")
```

- L'oggetto mantiene lo scope del servizio originale: un `override` di `Connection` vale per
  lo scope, e `@transactional` continua a funzionare.
- Remige non lo chiude e non lo mette in cache: lo possiede il test.
- Se il tipo non è un `Protocol`, l'oggetto deve esserne un'istanza (`TypeError` altrimenti).
- `with app.override(...) as fake:` restituisce l'oggetto, comodo per crearlo al volo.

## I finti dei moduli inclusi

| Modulo | Per i test | Cosa controlli |
|---|---|---|
| Mail | `FakeMailer` | `sent`, `queued`, `sent_to(address)`, `assert_sent(...)`, `assert_queued(...)` ([dettagli](../digging-deeper/mail.md#nei-test)) |
| Storage | `STORAGE_ROOT` in `tmp_path`: file veri, in una cartella nuova per ogni test | `files(...)`, `path(...).read_text()` ([dettagli](../digging-deeper/storage.md#nei-test)) |
| Cache | `MemoryCache(clock=...)`; `DatabaseCache` su SQLite per `add` e lucchetti tra processi | il tempo che passa, senza aspettare ([dettagli](../digging-deeper/cache.md#nei-test)) |
| Log | `app.override(logging.Logger, logging.getLogger("test"))` + `caplog` | le righe scritte ([dettagli](../digging-deeper/logging.md#nei-test)) |
| Database | un file SQLite in `tmp_path` | le righe, con `fetch_all` |
| Eventi | `app.override(Events, FakeEvents())` | `assert_dispatched(...)` ([dettagli](../digging-deeper/events.md#10-nei-test-fakeevents)) |
| Code | `app.override(Queue, FakeQueue())` | `assert_pushed(...)` ([dettagli](../digging-deeper/queues.md#9-nei-test-fakequeue)) |
| Scheduler | `app.resolve(Schedule).due(datetime(...))` | quali attività partono a quell'ora ([dettagli](../digging-deeper/scheduling.md#10-nei-test)) |
| Salute | `app.resolve(Health).run()` | `report.ready`: l'app parte e i suoi servizi rispondono ([dettagli](../digging-deeper/health.md#9-nei-test)) |
| Sicurezza | `APP_KEY` qualsiasi e `HASH_SCRYPT_N=1024`; `Signer(..., clock=...)` | password veloci, link che scadono senza aspettare ([dettagli](../digging-deeper/security.md#8-nei-test)) |

## Il database nei test

Il database è un file SQLite nella cartella temporanea del test: ogni test parte con un
database nuovo e vuoto, e tutte le connessioni del test vedono lo stesso (quella del test,
quelle delle richieste all'API, quelle dei comandi). Dentro lo scope crea le tabelle con le
migrazioni, poi prova il codice.

```python
from remige.modules.database import Connection, Migrator


def test_catalog(app: Application) -> None:
    with app.scope():
        app.resolve(Migrator).migrate()          # le tabelle del progetto
        catalog = app.resolve(Catalog)
        catalog.add("Pencil", 120)
        assert catalog.all() == [{"name": "Pencil", "price": 120}]
```

Per i dati di partenza usa un [seeder](../database/seeding.md#7-nei-test):

```python
from remige.modules.database import SeederRunner

with app.scope():
    app.resolve(Migrator).migrate()
    app.resolve(SeederRunner).seed("CatalogSeeder")
```

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">PostgreSQL vero solo dove serve</span>


Tieni i test di tutti i giorni su SQLite: sono veloci e non chiedono server. I
test sull'SQL specifico di PostgreSQL mettili a parte (per esempio in `tests/integration`,
con un marker di pytest) e lanciali con un database vero, in CI o quando servono.

</div>
</div>

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">Perché non `sqlite:///:memory:`</span>


Con `:memory:` ogni **connessione** ha un suo database vuoto. Ogni richiesta all'API e ogni
comando apre la sua connessione, quindi non vedrebbero le tabelle create dal test.

</div>
</div>

## Un'API web, con FastAPI

Solo se il tuo progetto ne ha una: Remige non ha bisogno di un framework web, e funziona allo
stesso modo in comandi, worker e script. Con `--fastapi`, `remige new` costruisce l'API in una
funzione, `create_api(application)`: l'applicazione la chiama con l'app di `bootstrap/app.py`,
i test con la loro. La fixture `client` di `tests/conftest.py` esegue le migrazioni e ti dà il
`TestClient` di FastAPI:

```python title="tests/conftest.py"
@pytest.fixture
def client(app: Application) -> Iterator[TestClient]:
    with app.scope():
        app.resolve(Migrator).migrate()  # le tabelle del progetto, dalle migrazioni
    with TestClient(create_api(app)) as client:
        yield client
```

Ogni richiesta passa da `RemigeMiddleware`, con il suo scope, e usa il database del test.
Con un altro framework ASGI l'idea è la stessa: costruisci l'app web con l'applicazione del
test, e chiamala con il client di test di quel framework.

```python
def test_add_a_product(app: Application, client: TestClient) -> None:
    response = client.post("/products", json={"name": "Pencil", "price": 120})
    assert response.status_code == 201
    with app.scope():  # quello che l'API ha salvato, letto direttamente dal database
        assert app.resolve(Connection).table("products").count() == 1
```

## I comandi

Un comando è una classe come le altre: si costruisce con le sue dipendenze e si chiama
`handle()`.

```python
import argparse


def test_add_product(app: Application, capsys: pytest.CaptureFixture[str]) -> None:
    with app.scope():
        app.resolve(Migrator).migrate()
        command = app.resolve(AddProductCommand)
        code = command.handle(argparse.Namespace(name="Pencil", price=120))
    assert code == 0
    assert "Pencil: 1.20 €" in capsys.readouterr().out
```

Per provare anche il parsing degli argomenti c'è `app.console.run(["catalog:add",
"Pencil", "--price", "120"])`, che restituisce il codice di uscita. Apre **il suo** scope,
come `remige`, e vede il database del test perché è un file.

## Codice asincrono

Con [pytest-asyncio](https://pytest-asyncio.readthedocs.io/) i test `async def` usano
`scope_async()`:

```python
import pytest


@pytest.mark.asyncio
async def test_catalog_async(app: Application) -> None:
    async with app.scope_async():
        products = await app.resolve(AsyncCatalog).all()
    assert products == []
```
