# Testare un'applicazione

Remige è fatto per essere testato. Le dipendenze stanno nel costruttore, quindi un servizio si
prova anche **senza container**, passandogli oggetti finti a mano. Quando serve tutta
l'applicazione, `app.override()` sostituisce un servizio solo per la durata di un blocco.

Gli esempi usano [pytest](https://docs.pytest.org/), ma valgono con qualsiasi strumento.

## Senza container

Il modo più semplice: costruisci il servizio a mano.

```python
from remige.modules.mail import FakeMailer


def test_benvenuto_manda_la_mail() -> None:
    mailer = FakeMailer()  # un Mailer che tiene le email invece di inviarle
    Benvenuto(mailer).invia("ada@example.com", "Ada")   # niente Application
    mailer.assert_sent(to="ada@example.com", subject="Benvenuta!")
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
            "STORAGE_DRIVER": "memory",
        }
    )
    application = Application(providers=ENABLED_PROVIDERS, config=config)
    yield application
    application.shutdown()
```

Ogni test riceve un'applicazione nuova: singleton, cache e storage in memoria non passano da un
test all'altro. I provider sono gli stessi di `bootstrap/app.py` (`ENABLED_PROVIDERS`), quindi i
test hanno gli stessi moduli dell'applicazione; le impostazioni di un modulo non attivo vengono
semplicemente ignorate. Un progetto creato con [`remige new`](../getting-started/installation.md#creare-un-progetto-remige-new)
ha già questa fixture, in `tests/conftest.py`.

## Sostituire un servizio: `override`

`app.override(Tipo, oggetto)` sostituisce un servizio **solo dentro il blocco `with`**: chi lo
chiede (anche indirettamente, via autowiring) riceve l'oggetto finto. All'uscita torna quello
vero.

```python
from remige.modules.mail import FakeMailer, Mailer


def test_registrazione_manda_la_mail(app: Application) -> None:
    finto = FakeMailer()
    with app.override(Mailer, finto), app.scope():
        app.resolve(Registrazione).registra("ada@example.com")
    assert finto.sent_to("ada@example.com")
```

- L'oggetto mantiene lo scope del servizio originale: un `override` di `Connection` vale per
  lo scope, e `@transactional` continua a funzionare.
- Remige non lo chiude e non lo mette in cache: lo possiede il test.
- Se il tipo non è un `Protocol`, l'oggetto deve esserne un'istanza (`TypeError` altrimenti).
- `with app.override(...) as finto:` restituisce l'oggetto, comodo per crearlo al volo.

## I finti dei moduli inclusi

| Modulo | Per i test | Cosa controlli |
|---|---|---|
| Mail | `FakeMailer` | `sent`, `queued`, `sent_to(indirizzo)`, `assert_sent(...)`, `assert_queued(...)` ([dettagli](../digging-deeper/mail.md#nei-test)) |
| Storage | `MemoryStorage`, o `STORAGE_DRIVER=memory` | `get_text(...)`, `files(...)` |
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


def test_catalogo(app: Application) -> None:
    with app.scope():
        app.resolve(Migrator).migrate()          # le tabelle del progetto
        catalogo = app.resolve(Catalogo)
        catalogo.aggiungi("Matita", 120)
        assert catalogo.tutti() == [{"nome": "Matita", "prezzo": 120}]
```

Per i dati di partenza usa un [seeder](../database/seeding.md#7-nei-test):

```python
from remige.modules.database import SeederRunner

with app.scope():
    app.resolve(Migrator).migrate()
    app.resolve(SeederRunner).seed("CatalogoSeeder")
```

!!! tip "PostgreSQL vero solo dove serve"

    Tieni i test di tutti i giorni su SQLite: sono veloci e non chiedono server. I
    test sull'SQL specifico di PostgreSQL mettili a parte (per esempio in `tests/integration`,
    con un marker di pytest) e lanciali con un database vero, in CI o quando servono.

!!! warning "Perché non `sqlite:///:memory:`"

    Con `:memory:` ogni **connessione** ha un suo database vuoto. Ogni richiesta all'API e ogni
    comando apre la sua connessione, quindi non vedrebbero le tabelle create dal test.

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
def test_aggiungi_un_prodotto(app: Application, client: TestClient) -> None:
    risposta = client.post("/prodotti", json={"nome": "Matita", "prezzo": 120})
    assert risposta.status_code == 201
    with app.scope():  # quello che l'API ha salvato, letto direttamente dal database
        assert app.resolve(Connection).table("prodotti").count() == 1
```

## I comandi

Un comando è una classe come le altre: si costruisce con le sue dipendenze e si chiama
`handle()`.

```python
import argparse


def test_aggiungi_prodotto(app: Application, capsys: pytest.CaptureFixture[str]) -> None:
    with app.scope():
        app.resolve(Migrator).migrate()
        comando = app.resolve(AggiungiProdottoCommand)
        codice = comando.handle(argparse.Namespace(nome="Matita", prezzo=120))
    assert codice == 0
    assert "Matita: 1.20 €" in capsys.readouterr().out
```

Per provare anche il parsing degli argomenti c'è `app.console.run(["catalogo:aggiungi",
"Matita", "--prezzo", "120"])`, che restituisce il codice di uscita. Apre **il suo** scope,
come `remige`, e vede il database del test perché è un file.

## Codice asincrono

Con [pytest-asyncio](https://pytest-asyncio.readthedocs.io/) i test `async def` usano
`scope_async()`:

```python
import pytest


@pytest.mark.asyncio
async def test_catalogo_async(app: Application) -> None:
    async with app.scope_async():
        prodotti = await app.resolve(CatalogoAsync).tutti()
    assert prodotti == []
```
