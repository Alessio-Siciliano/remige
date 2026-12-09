<p align="center">
  <img src="docs/immagini/logo.svg" alt="Remige" width="520">
</p>

<p align="center">
  <strong>Framework Python modulare e leggero, in stile Laravel.</strong><br>
  Iniezione delle dipendenze a decoratori, con scope isolati per contesto.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/python-3.12%2B-157f87" alt="Python 3.12+">
  <img src="https://img.shields.io/badge/license-MIT-2bb3a3" alt="MIT">
  <img src="https://img.shields.io/badge/stato-in%20sviluppo-e0a44a" alt="In sviluppo">
  <img src="https://img.shields.io/badge/dipendenze-0-1f2d3d" alt="Zero dipendenze">
  <img src="https://img.shields.io/badge/test-22%20passati-2bb3a3" alt="Test">
</p>

> **remige** (rè‑mi‑ge): le penne di volo di un uccello, quelle che danno la spinta
> all'ala. Il nome richiama leggerezza, precisione e la sensazione di uno sviluppo
> senza attriti — niente *boilerplate*, solo il volo.

---

## Indice

- [Cos'è](#cosè)
- [Perché Remige](#perché-remige)
- [Installazione](#installazione)
- [Quickstart](#quickstart)
- [Architettura](#architettura)
- [Gli scope (cicli di vita)](#gli-scope-cicli-di-vita)
- [Isolamento per contesto](#isolamento-per-contesto-il-cuore-di-remige)
- [Decoratori](#decoratori)
- [CLI a decoratori](#cli-a-decoratori)
- [Struttura di progetto consigliata](#struttura-di-progetto-consigliata)
- [Test](#test)
- [Roadmap](#roadmap)
- [Contribuire](#contribuire) · [Licenza](#licenza)

## Cos'è

Remige porta in Python la *developer experience* di framework come Laravel: dipendenze
dichiarate con un decoratore, logica trasversale (connessioni, transazioni) estratta dalla
logica di business, e un container di servizi componibile. Il tutto sfruttando ciò che Python
fa meglio — **decoratori** e **`contextvars`** — invece di un Singleton globale.

```python
from remige import Application, inject

app = Application()
app.register("saluto", lambda: "Ciao da Remige!", scope="app_singleton")

@inject("saluto")
def main(saluto=None):
    print(saluto)

app.run_in_context(main)   # -> Ciao da Remige!
```

## Perché Remige

- 🪶 **Leggero e senza dipendenze.** Solo libreria standard.
- 🎯 **DX dichiarativa.** `@inject("storage")` / `@with_db()` rendono esplicite le dipendenze
  senza appesantire la firma della funzione.
- 🧩 **Separation of concerns.** Apertura/chiusura connessioni, commit/rollback e simili vivono
  nei decoratori, non nella logica di business.
- 🔒 **Isolamento reale per richiesta.** Niente Singleton globale: lo stato `scoped` vive in un
  `contextvar`, quindi **asyncio e thread non si contaminano**.
- ⚡ **Async-first.** I decoratori riconoscono le `async def` e fanno `await` della funzione reale.
- 🧪 **Testabile.** `Application` è istanziabile: più app isolate nello stesso processo, nessuno
  stato globale da ripulire tra un test e l'altro.

## Installazione

> Non ancora pubblicato su PyPI (il nome `remige` è stato verificato libero). In locale:

```bash
git clone https://github.com/Alessio-Siciliano/remige.git
cd remige
pip install -e .
```

Requisito: **Python 3.12+** (sviluppato e testato fino a 3.15).

## Quickstart

```python
import sqlite3
from remige import Application, inject, with_db

app = Application()
app.register("db", lambda: sqlite3.connect(":memory:"), scope="scoped")
app.register("config", lambda: {"nome": "La mia app"}, scope="app_singleton")

@with_db()                      # inietta la connessione e gestisce la transazione
def crea_utente(nome, db=None):
    cur = db.cursor()
    cur.execute("CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT)")
    cur.execute("INSERT INTO users(name) VALUES (?)", (nome,))

@inject("config")
def banner(config=None):
    print(config["nome"])

app.run_in_context(banner)
app.run_in_context(crea_utente, "Alice")   # commit automatico a fine funzione
```

## Architettura

<p align="center">
  <img src="docs/immagini/architettura.svg" alt="Architettura di Remige" width="760">
</p>

- **`Application`** possiede il **`Container`** (factory + `app_singletons`) ed è istanziabile.
- Ogni esecuzione apre uno **`Scope`**, reso attivo nel **`contextvar`** del contesto corrente.
- I **decoratori** risolvono le dipendenze passando per `get_active_scope()`.

Dettagli in [`docs/concetti.md`](docs/concetti.md).

## Gli scope (cicli di vita)

| Scope | Durata dell'istanza | Caso d'uso |
|---|---|---|
| `transient` | nuova a ogni risoluzione | validator, DTO, helper *stateless* |
| `scoped` | unica per il contesto corrente (richiesta/task/comando) | connessioni DB, transazioni, *unit of work*, sessione utente |
| `app_singleton` | unica per l'istanza `Application` (**non** globale di processo) | client HTTP, logger, cache, config |

```python
app.register("dto",    Dto,                       scope="transient")
app.register("db",     lambda: connect(),         scope="scoped")
app.register("logger", lambda: Logger(),          scope="app_singleton")
```

## Isolamento per contesto (il cuore di Remige)

Un Singleton globale soffre di interdipendenza nei test e di *race condition* con async/thread.
Remige lo evita legando lo **scope** al contesto di esecuzione tramite `contextvars`: ogni task
asincrono e ogni thread riceve la **propria** copia, quindi due richieste concorrenti non
condividono mai le stesse istanze `scoped`.

<p align="center">
  <img src="docs/immagini/scope-lifecycle.svg" alt="Ciclo di vita dello scope" width="820">
</p>

Due richieste in parallelo, ognuna con la propria connessione:

```python
import asyncio
from remige import Application, get_active_scope, inject

app = Application()
app.register("db", Connessione, scope="scoped")

@inject("db")
async def gestisci(nome, db=None):
    await asyncio.sleep(0.05)                 # cede il controllo all'altra richiesta
    assert get_active_scope().resolve("db") is db   # stessa istanza nello stesso scope

async def main():
    await asyncio.gather(
        app.run_in_context_async(gestisci, "REQ-1"),
        app.run_in_context_async(gestisci, "REQ-2"),
    )

asyncio.run(main())   # REQ-1 e REQ-2 usano connessioni diverse e isolate
```

Questa garanzia è coperta da un test dedicato: [`tests/test_concorrenza.py`](tests/test_concorrenza.py).

## Decoratori

Entrambi riconoscono le funzioni `async` e avvolgono l'esecuzione reale. Vedi
[`docs/decoratori.md`](docs/decoratori.md).

**`@inject(service_name, kwarg_name=None)`** — inietta un servizio come argomento keyword
(non sovrascrive un valore passato a mano, comodo nei test):

```python
@inject("mailer")
def benvenuto(utente, mailer=None):
    mailer.send(utente.email, "Benvenuto!")
```

**`@with_db(db_key="db", kwarg_name="db")`** — inietta una connessione `scoped` e gestisce la
transazione: `commit()` al successo, `rollback()` + rilancio su eccezione.

```python
@with_db()
def trasferisci(da, a, importo, db=None):
    db.execute("UPDATE conti SET saldo = saldo - ? WHERE id = ?", (importo, da))
    db.execute("UPDATE conti SET saldo = saldo + ? WHERE id = ?", (importo, a))
    # commit automatico; se qualcosa esplode -> rollback automatico
```

## CLI a decoratori

I comandi girano dentro uno scope isolato, quindi al loro interno la DI funziona come in una
richiesta web. Vedi [`docs/cli.md`](docs/cli.md).

```python
@app.console.command("db:seed", help_text="Popola il database con i dati iniziali")
@with_db()
def seed(db=None):
    db.execute("INSERT INTO users(name) VALUES ('Admin')")

if __name__ == "__main__":
    raise SystemExit(app.console.run())
```

```text
$ python manage.py db:seed
$ python manage.py --help
Comandi disponibili:

  db:seed  Popola il database con i dati iniziali
```

## Struttura di progetto consigliata

Impostazione "Laravel-style" per le applicazioni che usano Remige:

```text
my_project/
├── app/
│   ├── commands/        # comandi CLI custom (@app.console.command)
│   ├── services/        # logica di business (@with_db, @inject)
│   └── models/          # modelli / DTO
├── config/              # file di configurazione
├── providers/           # registrazione di servizi e plugin nel Container
├── bootstrap/
│   └── app.py           # crea l'Application, registra i provider e la CLI
├── manage.py            # entry point della CLI
└── main.py              # entry point web / worker
```

Esempi eseguibili in [`examples/`](examples/).

## Test

Solo libreria standard, quindi girano senza installare nulla:

```bash
PYTHONPATH=src python -m unittest discover -t . -s tests -v
```

oppure con pytest:

```bash
pip install -e ".[dev]" && pytest
```

## Roadmap

- [ ] **Autowiring per tipo**: risolvere le dipendenze dalle annotazioni (`def h(db: Connection)`).
- [x] **Integrazione ASGI**: middleware che apre uno scope per ogni richiesta HTTP ([docs](docs/web.md)).
- [ ] **`argparse` per comando**: opzioni/flag tipizzati nella CLI.
- [ ] **Scope come Unit of Work**: commit/rollback sul confine del contesto, non per decoratore.

Dettagli nel [CHANGELOG](CHANGELOG.md).

## Contribuire

Le PR sono benvenute — vedi [CONTRIBUTING.md](CONTRIBUTING.md). Ogni modifica agli scope va
accompagnata da un test di concorrenza.

## Licenza

[MIT](LICENSE) © 2026 Alessio Siciliano
