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
scritta a mano: niente `.env`, niente file sul disco, niente email vere.

```python title="tests/conftest.py"
import pytest

from bootstrap.app import ENABLED_PROVIDERS
from remige import Application, Config


@pytest.fixture
def app() -> Application:
    config = Config(
        {
            "APP_ENV": "testing",
            "DATABASE_URL": "sqlite:///:memory:",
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
| Database | `sqlite:///:memory:` | le righe, con `fetch_all` |
| Eventi | `app.override(Events, FakeEvents())` | `assert_dispatched(...)` ([dettagli](../digging-deeper/events.md#10-nei-test-fakeevents)) |
| Code | `app.override(Queue, FakeQueue())` | `assert_pushed(...)` ([dettagli](../digging-deeper/queues.md#9-nei-test-fakequeue)) |
| Scheduler | `app.resolve(Schedule).due(datetime(...))` | quali attività partono a quell'ora ([dettagli](../digging-deeper/scheduling.md#10-nei-test)) |
| Salute | `app.resolve(Health).run()` | `report.ready`: l'app parte e i suoi servizi rispondono ([dettagli](../digging-deeper/health.md#9-nei-test)) |
| Sicurezza | `APP_KEY` qualsiasi e `HASH_SCRYPT_N=1024`; `Signer(..., clock=...)` | password veloci, link che scadono senza aspettare ([dettagli](../digging-deeper/security.md#8-nei-test)) |

## Il database nei test

Con `DATABASE_URL=sqlite:///:memory:` ogni connessione ha un database nuovo e vuoto: ogni
scope parte da zero. Dentro lo scope crea le tabelle con le migrazioni, poi prova il codice.

```python
from remige.modules.database import Connection, Migrator


def test_catalogo(app: Application) -> None:
    with app.scope():
        app.resolve(Migrator).migrate()          # le tabelle del progetto
        catalogo = app.resolve(Catalogo)
        catalogo.aggiungi("Matita", 120)
        assert catalogo.tutti() == [{"nome": "Matita", "prezzo": 120}]
```

Lo scope tiene aperta una sola connessione, quindi il database in memoria vive per tutto il
test. Per i dati di partenza usa un [seeder](../database/seeding.md#7-nei-test):

```python
from remige.modules.database import SeederRunner

with app.scope():
    app.resolve(Migrator).migrate()
    app.resolve(SeederRunner).seed("CatalogoSeeder")
```

!!! tip "PostgreSQL vero solo dove serve"

    Tieni i test di tutti i giorni su SQLite in memoria: sono veloci e non chiedono server. I
    test sull'SQL specifico di PostgreSQL mettili a parte (per esempio in `tests/integration`,
    con un marker di pytest) e lanciali con un database vero, in CI o quando servono.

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
come `remige`: usa un database su file (per esempio `sqlite:///{tmp_path}/test.db` con la
fixture `tmp_path`), perché uno in memoria sparirebbe con la connessione del test.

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
