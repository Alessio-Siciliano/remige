---
title: Importare gli iscritti
---

# Importare gli iscritti

**Alla fine di questo capitolo** `remige subscribers:import` porta dentro la lista di una
newsletter che esisteva già, da un file CSV, e dice quali righe non ha potuto importare.

## Perché un comando

La lista arriva una volta, come un file di qualche migliaio di righe esportato dal vecchio
servizio. Non è roba per l'API: nessuno la carica da un modulo, e una richiesta non dovrebbe
durare minuti. È un lavoro per una persona al terminale, o per uno script: un **comando**,
lanciato con `remige` come `migrate`, nello stesso progetto e con gli stessi servizi dell'API.

Il comando legge il file dallo **storage**, non con `open()`. Sul tuo computer lo storage è la
cartella `storage/` del progetto. In produzione l'applicazione gira in un container, dove sul
disco non c'è nessun file tuo: lì lo storage è una cartella su un volume
([il deploy](deploy.md)), e lo stesso comando legge il file che ci hai copiato.

## Accendere lo storage

Un modulo in più in `bootstrap/app.py`:

<!-- test: file bootstrap/app.py -->
```python title="bootstrap/app.py" hl_lines="13 29"
"""The application is created here: the remige command, the web server and the workers use this `app`."""

from providers.app_provider import AppProvider
from remige import (
    Application,
    CacheProvider,
    DatabaseProvider,
    EventsProvider,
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
    AppProvider,  # il tuo: i servizi e i comandi del progetto
]

app = Application(providers=ENABLED_PROVIDERS)
```

Nessuna impostazione nuova: per default lo storage è la cartella `storage/` (`STORAGE_ROOT`).
Il `.gitignore` di `remige new` la tiene già fuori da git: i file con i dati dell'applicazione
non vanno nel repository.

## Il file

Il vecchio servizio esporta una riga per iscritto, con i nomi delle colonne nella prima riga:

```text title="storage/imports/old-newsletter.csv"
email,name
ada@example.com,Ada
bob@example.com,Bob
not-an-email,Eve
```

## Una forma sola per ogni indirizzo

L'import deve salvare gli indirizzi come fa l'API, senza spazi e in minuscolo: altrimenti
`Ada@Example.com` dal file e `ada@example.com` dall'API sarebbero due iscritti. La regola esce
da `subscribe` e diventa una funzione, usata da tutti e due:

<!-- test: file app/services/subscriptions.py -->
```python title="app/services/subscriptions.py" hl_lines="15-17 28"
"""Subscribing to the newsletter."""

from datetime import UTC, datetime

from remige import transactional
from remige.modules.database import Connection, UniqueViolation

from .confirmations import Confirmations


class AlreadySubscribed(Exception):
    """The address is already on the list."""


def normalize(email: str) -> str:
    """One form for every address: without spaces around it, in lowercase."""
    return email.strip().lower()


class Subscriptions:
    def __init__(self, db: Connection, confirmations: Confirmations) -> None:
        self.db = db
        self.confirmations = confirmations

    @transactional(Connection)
    def subscribe(self, email: str, name: str | None = None) -> int:
        """Adds a subscriber, waiting for confirmation, and returns their id."""
        email = normalize(email)
        try:
            subscriber_id = int(
                self.db.table("subscribers").insert_get_id(
                    {"email": email, "name": name, "created_at": datetime.now(UTC)}
                )
            )
        except UniqueViolation as error:
            raise AlreadySubscribed(email) from error
        self.confirmations.send(subscriber_id, email)  # parte dopo il commit
        return subscriber_id
```

## Il servizio

Il lavoro sta in un servizio, come tutto il resto; il comando si limiterà a chiamarlo.

<!-- test: file app/services/subscriber_import.py -->
```python title="app/services/subscriber_import.py"
"""Subscribers from a CSV file: the list of a newsletter that already existed."""

import csv
import io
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
    def __init__(self, db: Connection, storage: Storage, count: SubscriberCount) -> None:
        self.db = db
        self.storage = storage
        self.count = count

    def run(self, path: str) -> ImportResult:
        """Imports the file at `path`, in the storage, and says how it went."""
        result = ImportResult()
        rows = csv.DictReader(io.StringIO(self.storage.path(path).read_text()))  # (1)!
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
            self.count.forget()  # (2)!
        return result

    @transactional(Connection)
    def save(self, subscribers: dict[str, str | None]) -> int:
        """Saves the addresses that aren't there yet, already confirmed; returns how many."""
        existing = set(self.db.table("subscribers").where_in("email", list(subscribers)).pluck("email"))
        now = datetime.now(UTC)
        new = [
            {"email": email, "name": name, "confirmed_at": now, "created_at": now}  # (3)!
            for email, name in subscribers.items()
            if email not in existing
        ]
        if new:
            self.db.table("subscribers").insert(new)
        return len(new)
```

1.  `path` dà il percorso del file dentro lo storage, e `read_text` lo legge come testo. Se il
    file non c'è, solleva `FileNotFoundError`: il comando lo trasforma in un messaggio. `csv.DictReader` dà ogni riga
    come un dizionario, con i nomi della prima riga come chiavi.
2.  Nuovi iscritti confermati cambiano il numero del capitolo 9: la cache lo dimentica. `save`
    è `@transactional`, quindi qui il commit è già avvenuto.
3.  Già confermati: hanno confermato sulla vecchia newsletter, quindi non ricevono l'email di
    conferma.

Le regole, in ordine:

- una riga senza un indirizzo valido non ferma l'import: viene segnalata, con il suo numero,
  così puoi correggere il file;
- un indirizzo presente due volte nel file si importa una volta;
- chi è già iscritto resta com'è, anche se aspetta ancora la conferma;
- i nuovi iscritti si salvano in una sola transazione: tutti, o nessuno se qualcosa va storto a
  metà.

## Il comando

Un comando è una classe con un `name`, un `help` e un metodo `handle`. Crea la cartella
`app/commands` e lì dentro il file:

<!-- test: file app/commands/import_subscribers.py -->
```python title="app/commands/import_subscribers.py"
"""remige subscribers:import FILE"""

import argparse

from app.services.subscriber_import import SubscriberImport
from remige import Command


class ImportSubscribersCommand(Command):
    name = "subscribers:import"
    help = "Imports confirmed subscribers from a CSV file in the storage"

    def __init__(self, importer: SubscriberImport) -> None:
        self.importer = importer

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("path", metavar="FILE", help="the CSV file, in the storage: imports/old.csv")

    def handle(self, args: argparse.Namespace) -> int:
        try:
            result = self.importer.run(args.path)
        except FileNotFoundError:
            print(f"Nothing imported: '{args.path}' isn't in the storage.")
            return 1  # (1)!
        except ValueError as error:
            print(f"Nothing imported: {error}.")
            return 1
        print(f"Imported: {result.imported}")
        print(f"Already subscribed: {result.already_subscribed}")
        for line, written in result.invalid:
            print(f"Line {line}, not an email: {written!r}")
        return 0
```

1.  Il codice di uscita: 0 quando è andata bene, altro quando no. Uno script, o un Job di
    Kubernetes, sa da qui che l'import è fallito.

- `configure` descrive gli argomenti, con l'`argparse` della libreria standard: qui uno, il
  percorso del file nello storage.
- Come un servizio, il comando chiede le sue dipendenze nel costruttore.
- `print` scrive nel terminale: un comando parla a chi l'ha lanciato.

## Registrarlo

I comandi del progetto si aggiungono nel `boot` del provider:

<!-- test: file providers/app_provider.py -->
```python title="providers/app_provider.py" hl_lines="3 29"
"""The application provider: the project's services and commands."""

from app.commands.import_subscribers import ImportSubscribersCommand
from app.events.subscription_confirmed import SubscriptionConfirmed
from app.listeners.forget_subscriber_count import ForgetSubscriberCount
from app.listeners.log_new_subscriber import LogNewSubscriber
from app.listeners.send_welcome_email import SendWelcomeEmail
from app.tasks.send_weekly_summary import SendWeeklySummary
from remige import ServiceProvider
from remige.modules.schedule import Schedule


class AppProvider(ServiceProvider):
    # cosa succede dopo un evento: l'evento, e i suoi listener in ordine
    listen = {
        SubscriptionConfirmed: [SendWelcomeEmail, LogNewSubscriber, ForgetSubscriberCount],
    }

    def register(self) -> None:
        """Registers the services in the container.

        Concrete classes don't need registering: Remige builds them on its own, with the
        dependencies of their constructor. Register interfaces and shared services here.
        """
        # self.app.singleton(Payments, CardPayments)

    def boot(self) -> None:
        """Called once every provider has registered its services."""
        self.app.console.add(ImportSubscribersCommand)  # remige subscribers:import FILE

    # Con i moduli eventi e scheduler attivi, qui vanno anche gli eventi (listen = {...}) e le
    # attività pianificate (def schedule(self, schedule): ...): lo spiegano le loro guide.

    def schedule(self, schedule: Schedule) -> None:
        """The tasks that start by themselves, at their time."""
        schedule.call(SendWeeklySummary).weekly_on("monday", "08:00").without_overlapping()
        schedule.command("cache:prune").hourly()  # cancella dalla tabella i valori scaduti
```

Il comando è nell'elenco, accanto a quelli dei moduli, in un gruppo con il nome del suo
prefisso:

```text
$ remige --help
...
 subscribers
  subscribers:import    Imports confirmed subscribers from a CSV file in the
                        storage
```

## Lanciarlo

```text
$ remige subscribers:import imports/old-newsletter.csv
Imported: 2
Already subscribed: 0
Line 4, not an email: 'not-an-email'
```

Lanciarlo di nuovo non fa danni: chi c'è già non si importa due volte.

```text
$ remige subscribers:import imports/old-newsletter.csv
Imported: 0
Already subscribed: 2
Line 4, not an email: 'not-an-email'
$ remige subscribers:import imports/missing.csv
Nothing imported: 'imports/missing.csv' isn't in the storage.
```

`remige subscribers:import --help` mostra l'argomento, con la sua descrizione.

## I test

<!-- test: file tests/test_import_subscribers.py -->
```python title="tests/test_import_subscribers.py"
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
```

1.  `tests/conftest.py` imposta `STORAGE_ROOT` su una cartella temporanea vuota: il file esiste
    solo per questo test. Il servizio lo legge attraverso `Storage`, come in produzione.
2.  `app.console.run` esegue il comando come fa `remige`, e restituisce il suo codice di uscita.
    `capsys` di pytest raccoglie quello che ha stampato.

```bash
pytest
```

## Cosa hai

| File | Cosa fa |
|---|---|
| `app/services/subscriber_import.py` | legge il CSV dallo storage e salva i nuovi iscritti |
| `app/commands/import_subscribers.py` | `remige subscribers:import FILE` |
| `app/services/subscriptions.py` | `normalize`, la stessa forma per l'API e per l'import |
| `providers/app_provider.py` | registra il comando |
| `bootstrap/app.py` | lo storage |

Ora ci sono tutti e quattro i tipi di processo della newsletter: l'API, il worker, lo scheduler e
i comandi. Tutto sui comandi è in [CLI a classi](../basics/console.md), e sui file in
[Storage](../digging-deeper/storage.md).

Prossimo passo: [log e controlli di salute](health.md), per sapere come sta l'applicazione
quando gira su un server.
