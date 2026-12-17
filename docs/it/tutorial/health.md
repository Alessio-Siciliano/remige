---
title: Log e controlli di salute
---

# Log e controlli di salute

**Alla fine di questo capitolo** la newsletter dice come sta. L'import lascia una traccia nel
**log**; `remige health` controlla in un colpo database, storage, cache, coda e scheduler; e
l'API risponde alle domande che Kubernetes fa per sapere se mandarle traffico.

## Il log

Il log è sempre acceso, senza un modulo: ci finiscono le email di `MAIL_DRIVER=log` del
capitolo 5, e il listener del capitolo 7 scrive una riga per ogni nuovo iscritto. Sul tuo
computer le righe compaiono nel terminale; su un server le raccoglie la piattaforma
(Kubernetes, Cloud Run e Docker leggono quello che il processo scrive), e le leggi lì, anche
giorni dopo.

L'import del capitolo 10 dice il risultato solo a chi l'ha lanciato, nel terminale. Una riga nel
log lascia una traccia per chi viene dopo:

<!-- test: file app/services/subscriber_import.py -->
```python title="app/services/subscriber_import.py" hl_lines="5 25 29 48-52"
"""Subscribers from a CSV file: the list of a newsletter that already existed."""

import csv
import io
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime

from remige import transactional
from remige.modules.database import Connection
from remige.modules.storage import Storage

from .subscriber_count import SubscriberCount
from .subscriptions import normalize


@dataclass
class ImportResult:
    imported: int = 0
    already_subscribed: int = 0
    invalid: list[tuple[int, str]] = field(default_factory=list)  # (riga, cosa c'era scritto)


class SubscriberImport:
    def __init__(self, db: Connection, storage: Storage, count: SubscriberCount, log: logging.Logger) -> None:
        self.db = db
        self.storage = storage
        self.count = count
        self.log = log

    def run(self, path: str) -> ImportResult:
        """Imports the file at `path`, in the storage, and says how it went."""
        result = ImportResult()
        rows = csv.DictReader(io.StringIO(self.storage.path(path).read_text()))
        if "email" not in (rows.fieldnames or []):
            raise ValueError("the file needs an 'email' column")
        subscribers: dict[str, str | None] = {}  # email → nome, una volta per indirizzo
        for line, row in enumerate(rows, start=2):  # la riga 1 è l'intestazione
            email = normalize(row["email"] or "")
            if email.count("@") != 1 or "." not in email.split("@")[1]:
                result.invalid.append((line, row["email"] or ""))
            else:
                subscribers.setdefault(email, (row.get("name") or "").strip() or None)
        result.imported = self.save(subscribers)
        result.already_subscribed = len(subscribers) - result.imported
        if result.imported:
            self.count.forget()
        self.log.info(  # (1)!
            "Import of %s: %d new, %d already subscribed", path, result.imported, result.already_subscribed
        )
        if result.invalid:
            self.log.warning("Import of %s: lines without a valid address: %d", path, len(result.invalid))
        return result

    @transactional(Connection)
    def save(self, subscribers: dict[str, str | None]) -> int:
        """Saves the addresses that aren't there yet, already confirmed; returns how many."""
        existing = set(self.db.table("subscribers").where_in("email", list(subscribers)).pluck("email"))
        now = datetime.now(UTC)
        new = [
            {"email": email, "name": name, "confirmed_at": now, "created_at": now}
            for email, name in subscribers.items()
            if email not in existing
        ]
        if new:
            self.db.table("subscribers").insert(new)
        return len(new)
```

1.  `%s` e `%d` invece di una f-string: il testo si costruisce solo se la riga viene scritta
    davvero. `info` è per quello che è successo, `warning` per quello che qualcuno dovrebbe
    guardare.

```text
$ remige subscribers:import imports/old-newsletter.csv
2026-12-14 14:47:57,938 INFO     Newsletter: Import of imports/old-newsletter.csv: 2 new, 0 already subscribed
2026-12-14 14:47:57,938 WARNING  Newsletter: Import of imports/old-newsletter.csv: lines without a valid address: 1
Imported: 2
Already subscribed: 0
Line 4, not an email: 'not-an-email'
```

Quanto finisce nel log lo decide `LOG_LEVEL`, in `.env`. Senza, il livello segue `APP_ENV`:
`DEBUG` sul tuo computer, così vedi tutto, e `INFO` con `APP_ENV=production`. Tutti e due
scrivono quello che c'è sopra; `WARNING` scrive solo i problemi, una scelta comune in
produzione, dove le righe sono tante e qualcuno le deve leggere. Dove va il log (il
terminale, un file al giorno) lo vedi nel capitolo del deploy; tutte le impostazioni sono in
[Log](../digging-deeper/logging.md).

## Accendere i controlli di salute

Un modulo in più in `bootstrap/app.py`:

<!-- test: file bootstrap/app.py -->
```python title="bootstrap/app.py" hl_lines="9 31"
"""The application is created here: the remige command, the web server and the workers use this `app`."""

from providers.app_provider import AppProvider
from remige import (
    Application,
    CacheProvider,
    DatabaseProvider,
    EventsProvider,
    HealthProvider,
    MailProvider,
    QueueProvider,
    ScheduleProvider,
    SecurityProvider,
    StorageProvider,
)

# I moduli attivi. Nessun modulo di Remige è acceso da solo: per usarne uno (database, mail,
# cache, coda, scheduler...) aggiungi qui il suo provider, come spiega la guida del modulo:
# https://alessio-siciliano.github.io/remige/it/digging-deeper/modules/
# I provider dei moduli vanno prima di AppProvider: se due registrano lo stesso servizio vince
# l'ultimo, così AppProvider può sostituirne uno con il tuo.
ENABLED_PROVIDERS = [
    DatabaseProvider,  # il database di DATABASE_URL (SQLite)
    CacheProvider,  # la cache: CACHE_DRIVER=database, condivisa da tutti i processi
    SecurityProvider,  # i link firmati
    EventsProvider,  # gli eventi, e chi ci reagisce
    MailProvider,  # le email
    QueueProvider,  # la coda da cui partono le email
    ScheduleProvider,  # le attività che partono all'ora giusta
    StorageProvider,  # i file: il CSV da importare, in storage/
    HealthProvider,  # i controlli di salute: remige health, /health/livez e /health/readyz
    AppProvider,  # il tuo: i servizi e i comandi del progetto
]

app = Application(providers=ENABLED_PROVIDERS)
```

Nient'altro da scrivere: Remige controlla da solo i moduli accesi.

## `remige health`

```text
$ remige health
database   ok            16 ms  answers (sqlite)
storage    ok            16 ms  writes and deletes
cache      ok            34 ms  stores and reads back
queue      ok            33 ms  0 waiting, none failed
scheduler  ok            32 ms  2 tasks on time

Status: all ok
```

Le due attività dello scheduler sono il riepilogo e `cache:prune`.

| Controllo | Cosa guarda |
|---|---|
| `database` | risponde, e non ci sono migrazioni da eseguire |
| `storage` | scrive e cancella un file di prova |
| `cache` | salva, rilegge e cancella una chiave, nella tabella `cache` |
| `queue` | email in attesa da troppo, bloccate a metà, o fallite |
| `scheduler` | ogni attività è partita quando doveva, e l'ultima volta è andata bene |

Un controllo può dire `ok`, `warning` (funziona, ma guardaci) o `FAILED` (fallito). Se dopo
un aggiornamento dimentichi `remige migrate`, `database` avvisa: "answers, but 1 migration to
run: remige migrate". Se il worker è fermo, `queue` avvisa delle email in attesa.

`remige health` esce con codice 1 solo quando l'applicazione **non può lavorare**: il database o
lo storage sono falliti. Così uno script di deploy può usarlo come un sì o un no.

## Tre domande

Kubernetes, il load balancer e il monitoraggio non usano un terminale: chiedono via HTTP, e
chiedono tre cose diverse.

| Percorso | La domanda | Cosa guarda | Se la risposta è no |
|---|---|---|---|
| `/livez` | il processo è vivo? | niente: se risponde, è vivo | il container viene riavviato |
| `/readyz` | può ricevere richieste? | solo i controlli critici: `database` e `storage` | non riceve traffico, finché non è di nuovo pronto |
| `/healthz` | come va tutto? | tutti i controlli | qualcuno viene avvisato |

`/livez` non controlla niente apposta. Se controllasse il database, due minuti di aggiornamento
del database farebbero riavviare a Kubernetes ogni copia dell'API: riavviare non aggiusta il
database. Perché la coda e lo scheduler non tolgono mai l'API dal traffico è spiegato in
[Tre domande diverse](../digging-deeper/health.md#1-tre-domande-diverse).

## Le sonde nell'API

`health_app` è una piccola app con i tre percorsi: si monta dentro l'API.

<!-- test: file main.py -->
```python title="main.py" hl_lines="13 64"
"""The web entry point, with FastAPI: uvicorn main:api --reload"""

from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException
from pydantic import BaseModel

from app.services.confirmations import Confirmations, InvalidLink
from app.services.subscriber_count import SubscriberCount
from app.services.subscriptions import AlreadySubscribed, Subscriptions
from bootstrap.app import app
from remige import Application, Config, resolve
from remige.asgi import RemigeMiddleware, health_app

# Il ponte tra FastAPI e Remige: "per questo parametro, chiedi Config al container".
# Allo stesso modo si chiedono i servizi dell'applicazione.
Settings = Annotated[Config, Depends(lambda: resolve(Config))]
SubscriptionsService = Annotated[Subscriptions, Depends(lambda: resolve(Subscriptions))]
ConfirmationsService = Annotated[Confirmations, Depends(lambda: resolve(Confirmations))]
SubscriberCountService = Annotated[SubscriberCount, Depends(lambda: resolve(SubscriberCount))]

router = APIRouter()  # gli endpoint dell'API


class SubscribeRequest(BaseModel):
    """What the API receives to subscribe."""

    email: str
    name: str | None = None


@router.get("/")
def index(config: Settings) -> dict[str, str]:
    return {"app": config.get_str("APP_NAME", "Newsletter"), "status": "ok"}


@router.post("/subscribers", status_code=202)
def subscribe(request: SubscribeRequest, subscriptions: SubscriptionsService) -> dict[str, str]:
    try:
        subscriptions.subscribe(request.email, request.name)
    except AlreadySubscribed:
        pass  # la stessa risposta: chi è nella lista resta privato
    return {"message": "Check your inbox to confirm the subscription."}


@router.get("/subscribers/confirm")
def confirm(token: str, confirmations: ConfirmationsService) -> dict[str, str]:
    try:
        confirmations.confirm(token)
    except InvalidLink:
        raise HTTPException(400, "The link isn't valid, or it has expired.") from None
    return {"message": "Subscription confirmed: welcome!"}


@router.get("/subscribers/count")
def count(subscriber_count: SubscriberCountService) -> dict[str, int]:
    return {"subscribers": subscriber_count.get()}


def create_api(application: Application) -> FastAPI:
    """The API, with a Remige scope per request: the tests create it with their own application."""
    api = FastAPI(title="Newsletter")
    api.add_middleware(RemigeMiddleware, application=application)
    api.mount("/health", health_app(application))  # (1)!
    api.include_router(router)
    return api


api = create_api(app)
```

1.  I tre percorsi sono `/health/livez`, `/health/readyz` e `/health/healthz`. Non passano
    dagli endpoint di FastAPI: rispondono anche se uno di loro ha un problema.

Con l'API accesa:

```text
$ curl http://127.0.0.1:8000/health/livez
{"status": "ok"}
$ curl http://127.0.0.1:8000/health/readyz
{"status": "ok", "checks": {"database": {"status": "ok", "detail": "answers (sqlite)", "duration_ms": 6, "critical": true}, "storage": {"status": "ok", "detail": "writes and deletes", "duration_ms": 5, "critical": true}}}
```

In produzione (`APP_ENV=production`) le risposte mostrano solo `{"status": "ok"}` o `fail`: il
dettaglio nomina i tuoi servizi e i loro errori, ed è per chi ha `HEALTH_TOKEN`. Vedi
[Cosa si vede in produzione](../digging-deeper/health.md#cosa-si-vede-in-produzione).

## Il worker e lo scheduler

Il worker e lo scheduler non hanno un'API su cui montare i percorsi. Li ottengono con
un'opzione:

```bash
remige queue:work --health-port 8081
remige schedule:work --health-port 8082
```

Lì `/livez` vuol dire più di "il processo risponde": il ciclo del worker gira ancora. Un worker
bloccato su una chiamata che non torna mai viene riavviato. Il capitolo sul deploy usa queste
porte.

## I test

<!-- test: file tests/test_health.py -->
```python title="tests/test_health.py"
from fastapi.testclient import TestClient

from remige import Application
from remige.modules.health import Health


def test_the_application_is_ready(app: Application, client: TestClient) -> None:
    report = app.resolve(Health).run()  # (1)!

    assert report.status == "ok", report.to_dict()


def test_the_probes_answer(client: TestClient) -> None:
    assert client.get("/health/livez").status_code == 200

    ready = client.get("/health/readyz")
    assert ready.status_code == 200
    assert set(ready.json()["checks"]) == {"database", "storage"}  # (2)!
```

1.  Tutti i controlli, come li esegue `remige health`. È un buon test di fumo: l'applicazione
    parte, i suoi moduli sono configurati, i suoi servizi rispondono.
2.  `/readyz` guarda solo i controlli critici. La coda nei test non c'è comunque:
    `QUEUE_DRIVER=sync` non ha una tabella da controllare.

E un test in più per il log dell'import, in fondo al file del capitolo 10:

<!-- test: file tests/test_import_subscribers.py -->
```python title="tests/test_import_subscribers.py" hl_lines="1 50-61"
import logging

import pytest
from fastapi.testclient import TestClient

from remige import Application
from remige.modules.storage import Storage


def subscribers(client: TestClient) -> object:
    return client.get("/subscribers/count").json()["subscribers"]


def test_the_valid_addresses_are_imported(
    app: Application, client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    app.resolve(Storage).put(  # (1)!
        "imports/old.csv",
        "email,name\nada@example.com,Ada\n Bob@Example.com ,\nnot-an-email,Eve\nada@example.com,Ada\n",
    )

    assert app.console.run(["subscribers:import", "imports/old.csv"]) == 0  # (2)!

    assert capsys.readouterr().out.splitlines() == [
        "Imported: 2",
        "Already subscribed: 0",
        "Line 4, not an email: 'not-an-email'",
    ]
    assert subscribers(client) == 2  # già confermati


def test_whoever_is_already_there_stays_as_they_are(
    app: Application, client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    client.post("/subscribers", json={"email": "ada@example.com"})  # in attesa di conferma
    assert subscribers(client) == 0  # e ora il numero è nella cache
    app.resolve(Storage).put("imports/old.csv", "email\nada@example.com\nbob@example.com\n")

    app.console.run(["subscribers:import", "imports/old.csv"])

    assert capsys.readouterr().out.splitlines() == ["Imported: 1", "Already subscribed: 1"]
    assert subscribers(client) == 1  # Bob; Ada deve ancora confermare


def test_a_missing_file_imports_nothing(app: Application, capsys: pytest.CaptureFixture[str]) -> None:
    assert app.console.run(["subscribers:import", "imports/old.csv"]) == 1
    assert capsys.readouterr().out == "Nothing imported: 'imports/old.csv' isn't in the storage.\n"


def test_the_import_leaves_a_line_in_the_log(
    app: Application, client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    app.resolve(Storage).put("imports/old.csv", "email\nada@example.com\nnot-an-email\n")

    with app.override(logging.Logger, logging.getLogger("test")), caplog.at_level("INFO", logger="test"):
        app.console.run(["subscribers:import", "imports/old.csv"])

    assert caplog.messages == [
        "Import of imports/old.csv: 1 new, 0 already subscribed",
        "Import of imports/old.csv: lines without a valid address: 1",
    ]
```

Il logger di Remige non passa le sue righe a pytest. Nel test viene sostituito, per la durata
del `with`, da un logger normale, le cui righe le raccoglie `caplog`.

```bash
pytest
```

## Cosa hai

| File | Cosa fa |
|---|---|
| `bootstrap/app.py` | i controlli di salute |
| `main.py` | `/health/livez`, `/health/readyz`, `/health/healthz` |
| `app/services/subscriber_import.py` | una riga nel log per ogni import |
| `tests/test_health.py` | ogni controllo `ok`, e le sonde |

Tutto sui controlli di salute è in [Salute dell'applicazione](../digging-deeper/health.md),
compresi i controlli tuoi e le sonde di Kubernetes passo per passo.

Prossimo passo: [in produzione](deploy.md).
