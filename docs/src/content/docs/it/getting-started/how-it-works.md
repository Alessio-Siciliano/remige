---
title: "Come si usa Remige"
---

Nel [primo progetto](first-project.md) hai scritto un servizio, un comando e un provider, e hai
lanciato `remige catalog:add`. Questa pagina spiega l'idea che c'è dietro: chi avvia il tuo
codice, come, e quando ti serve un file tuo per avviarlo.

## L'idea: Remige esegue il tuo codice

Non sei tu ad avviare Remige: **è Remige ad avviare il tuo codice**. Tu scrivi i pezzi (servizi,
comandi, job, attività pianificate, endpoint web), e Remige esegue ognuno nel modo giusto:

1. carica l'applicazione da `bootstrap/app.py`: il `.env`, i moduli, il database;
2. apre uno **scope**, la "richiesta": la connessione al database e i servizi di quel lavoro
   ([Scope e isolamento](../architecture/scopes.md));
3. dà al lavoro un `trace_id`, così le sue righe di log si ritrovano insieme
   ([Log](../digging-deeper/logging.md#seguire-un-lavoro-trace_id-e-span_id));
4. esegue il tuo codice;
5. mostra un errore in una riga chiara, e lo scrive nel log;
6. alla fine chiude tutto: lo scope, poi i servizi dell'applicazione.

La logica sta sempre nei **servizi**, come `Catalog`. Comandi, endpoint e job sono solo le porte
che li chiamano.

## Cosa vuoi fare, dove lo scrivi, come parte

| Vuoi... | Scrivi... | Parte con... |
|---|---|---|
| un'azione da terminale (importare, elencare, sistemare) | un **comando** ([Comandi](../basics/console.md)) | `remige catalog:add Pencil --price 120` |
| rispondere a richieste web | un **endpoint**, con FastAPI e `RemigeMiddleware` ([Integrazione web](../basics/web.md)) | `uvicorn main:api` |
| fare dopo una cosa lenta (un'email, un report) | un **job** ([Code](../digging-deeper/queues.md#1-scrivere-un-job)) | `remige queue:work` |
| fare una cosa ogni ora, ogni lunedì | un'**attività pianificata** ([Pianificazione](../digging-deeper/scheduling.md#1-scrivere-le-attività)) | `remige schedule:work` |
| reagire a qualcosa che è successo ("ordine pagato") | un **evento** e i suoi listener ([Eventi](../digging-deeper/events.md#1-scrivere-un-evento)) | da solo, quando l'evento viene lanciato |

## Senza un `main.py`: solo `remige`

Un progetto creato con `remige new` non ha un `main.py`, e per la maggior parte delle
applicazioni non serve: il "main" è `remige` stesso.

```text
shop/
├── bootstrap/app.py           # l'applicazione: remige la trova da solo
├── app/                       # services.py, commands.py, i job...
├── providers/app_provider.py  # registra i tuoi comandi, eventi, attività pianificate
└── .env
```

Ogni `remige ...` fa la stessa cosa: cerca l'applicazione (in `bootstrap/app.py`, poi `app.py`,
poi `main.py`, in una variabile `app`; oppure dove dicono `--app` o `REMIGE_APP`), esegue il
comando dentro uno scope e alla fine chiude tutto
([Eseguirlo con `remige`](../basics/console.md#eseguirlo-con-remige)).

Quindi, senza file in più, puoi avere comandi, il worker della coda, lo scheduler, gli eventi, le
migrazioni e i seeder. Un'applicazione da terminale, un worker, un programma che fa lavori
pianificati: sono tutti solo `remige ...`.

## Un'API web: `main.py` e uvicorn

L'unica cosa che ha bisogno di un file suo è un'API web. Un server web come uvicorn avvia
un'**applicazione web** (un'applicazione ASGI, per esempio FastAPI), e l'`app` di
`bootstrap/app.py` non lo è: è l'applicazione Remige, il contenitore dei tuoi servizi.
`main.py` crea l'applicazione web e la collega a Remige. `remige new shop --fastapi` lo scrive per
te:

```python title="main.py"
"""The web entry point, with FastAPI: uvicorn main:api --reload"""

from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI

from bootstrap.app import app
from remige import Application, Config, resolve
from remige.asgi import RemigeMiddleware

# Il ponte tra FastAPI e Remige: "per questo parametro, chiedi Config al container".
# I servizi dell'applicazione si chiedono allo stesso modo.
Settings = Annotated[Config, Depends(lambda: resolve(Config))]

router = APIRouter()  # gli endpoint dell'API


@router.get("/")
def index(config: Settings) -> dict[str, str]:
    return {"app": config.get_str("APP_NAME", "Shop"), "status": "ok"}


def create_api(application: Application) -> FastAPI:
    """The API, with a Remige scope per request: the tests create it with their own application."""
    api = FastAPI(title="Shop")
    api.add_middleware(RemigeMiddleware, application=application)
    api.include_router(router)
    return api


api = create_api(app)
```

`uvicorn main:api` vuol dire "importa `main.py` e prendi la sua variabile `api`". Poi:

<!-- test: translated -->
```text
uvicorn main:api
 │
 ├─ all'avvio: importa main.py, una volta sola
 │     ├─ from bootstrap.app import app  → nasce l'applicazione Remige (.env, moduli)
 │     └─ api = create_api(app)          → l'applicazione web, con RemigeMiddleware
 │
 ├─ resta acceso, in ascolto su http://127.0.0.1:8000
 │
 ├─ per OGNI richiesta (es. GET /):
 │     RemigeMiddleware → apre uno scope e un trace_id
 │       └─ FastAPI     → chiama il tuo endpoint, che usa i tuoi servizi
 │     RemigeMiddleware → chiude lo scope (la connessione al database, ...)
 │
 └─ allo spegnimento (Ctrl+C, il container che si ferma):
       RemigeMiddleware → chiude i servizi dell'applicazione
```

`RemigeMiddleware` fa, per ogni richiesta, quello che Remige fa per un comando: lo scope, il
trace, la chiusura. Il tuo codice è solo l'endpoint. Di più in
[Cosa fa il middleware](../basics/web.md#cosa-fa-il-middleware).

## Chi lancia i comandi

**In sviluppo** li lanci tu, nel terminale: `remige migrate`, `remige catalog:add ...`,
`uvicorn main:api --reload`.

**In produzione** quasi mai una persona. I comandi sono di tre tipi:

| Tipo | Esempi | Chi lo lancia | Quando |
|---|---|---|---|
| sempre accesi | `uvicorn main:api`, `remige queue:work`, `remige schedule:work` | la piattaforma: Docker, Kubernetes, systemd. Li avvia e li riavvia se si fermano | sempre |
| del rilascio | `remige migrate --force` | la pipeline di deploy, o un Job di Kubernetes, prima che parta la versione nuova | a ogni rilascio |
| una tantum | `remige db:import`, `remige mail:test`, i tuoi comandi | una persona, sul server o nel container | quando serve |

Quello che va fatto a orari fissi ("ogni notte", "ogni lunedì") non lo lancia nessuno, e non
serve `cron`: lo scrivi come attività pianificata, e `remige schedule:work`, sempre acceso, la
esegue all'ora giusta.

Con Docker Compose, per esempio, la stessa immagine del tuo progetto parte tre volte, con tre
comandi:

```yaml title="docker-compose.yml (in breve)"
services:
  web:
    command: uvicorn main:api --host 0.0.0.0     # l'API: sempre accesa
  worker:
    command: remige queue:work                   # i job in coda: sempre acceso
  scheduler:
    command: remige schedule:work                # le attività pianificate: sempre acceso
```

`docker compose up` li accende tutti e tre, e da lì in poi nessuno lancia più niente a mano. Il
percorso completo, con Docker Compose e Kubernetes, è nell'ultimo capitolo del tutorial,
[In produzione](../tutorial/deploy.md#provarla-con-docker-compose), e in
[Deploy](deployment.md).

## Uno script a mano

Puoi anche avviare il tuo codice con `python`, da un file tuo. Ha senso per una prova veloce, o
per un programma che non entra in nessuna delle righe qui sopra. Però allora i sei passi
dell'[idea](#lidea-remige-esegue-il-tuo-codice) tocca a te farli:

```python title="script.py"
import sys

from remige import ConfigError


def main() -> int:
    try:
        from bootstrap.app import app  # l'applicazione: .env, moduli, database
    except ConfigError as error:  # un .env sbagliato: una riga chiara, come fa remige
        print(f"Error: {error}", file=sys.stderr)
        return 1

    from app.services import Catalog

    try:
        with app.scope():  # la "richiesta": apre la connessione al database
            catalog = app.resolve(Catalog)  # il container costruisce Catalog con la sua Connection
            for product in catalog.all():
                print(product["name"], product["price"])
    finally:
        app.shutdown()  # sempre: chiude il pool del database e i servizi
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

```text
$ python script.py
Eraser 80
Pencil 120
```

Lancialo dalla cartella del progetto: è lì che Python trova `app` e `bootstrap`, e che Remige
legge `.env`. A confronto con un comando:

| | un comando, `remige ...` | `python script.py` |
|---|---|---|
| scope, chiusura | Remige | `with app.scope()`, `app.shutdown()` |
| un errore nel `.env` | una riga, `Error: ...` | un traceback, se non intercetti `ConfigError` |
| `trace_id` nel log | sì | no: uno script non è un'unità di lavoro |
| argomenti e `--help` | `configure()` nel comando | da scrivere tu |

Quindi, quando il codice deve restare, scrivi un comando: è lo stesso codice, senza il contorno.
