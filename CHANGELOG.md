# Changelog

Tutte le modifiche rilevanti a questo progetto sono documentate qui.
Il formato segue [Keep a Changelog](https://keepachangelog.com/it/1.1.0/)
e il progetto adotta il [Semantic Versioning](https://semver.org/lang/it/).

## [Non rilasciato]

### Aggiunto
- `RemigeMiddleware` (`remige.http`): middleware ASGI che apre uno scope per ogni richiesta HTTP o
  connessione WebSocket e chiude gli `app_singleton` allo spegnimento del server (lifespan).
  Nessuna dipendenza esterna; documentato in `docs/web.md`, esempio in `examples/03_fastapi.py`.
- Supporto ai **driver asincroni**: `@with_db` su funzioni `async def` attende `commit`/`rollback`;
  `app.scope_async()` e il nuovo `app.shutdown_async()` attendono `aclose()`/`close()` asincroni.
- `AsyncResourceError`: sollevata quando una connessione async è usata da `@with_db` su una
  funzione sincrona, invece di perdere il commit in silenzio.
- Marcatore `py.typed` (PEP 561): i type checker ora usano le annotazioni di Remige.

### Modificato
- Pacchetto organizzato in sottopacchetti: `container/` (container, scope, contesto),
  `decorators/` e `http/`. Gli import pubblici (`from remige import ...`) non cambiano.
- Attivazione dello scope centralizzata in `activate_scope()` (`container/context.py`), usata sia da
  `Application.scope()` sia da `Application.scope_async()`.

### Corretto
- Con driver async `commit`, `rollback` e `close` venivano chiamati senza `await`: il commit non
  avveniva e le connessioni restavano aperte (solo un `RuntimeWarning: coroutine was never awaited`).
- La chiusura degli `app_singleton` ora registra gli errori nel logger `remige`, come quella delle
  risorse `scoped`, invece di ignorarli.
- Annotazioni dei context manager: `Generator`/`AsyncGenerator` al posto di `Iterator`
  (deprecato con `@contextmanager`); aggiunto il tipo di ritorno mancante a `scope_async()`.
- `ConsoleApp.command()` ora preserva la firma della funzione decorata (`TypeVar`), invece
  di restituire un `Callable` generico.
- Esempi in `examples/` tipizzati: passano `mypy --strict` e `pyright` in modalità strict.

### Da fare (roadmap)
- Autowiring per **tipo**: risoluzione delle dipendenze dalle annotazioni dei parametri.
- `argparse` per comando: opzioni e flag tipizzati nella CLI.
- Scope come *Unit of Work*: commit/rollback automatico sul confine del contesto.

## [0.1.0.dev1] - 2026-12-09

### Aggiunto
- `Application` istanziabile con `Container` dedicato (nessun Singleton globale).
- Tre cicli di vita: `transient`, `scoped`, `app_singleton`.
- Isolamento dello scope per contesto tramite `contextvars` (sicuro con asyncio e thread).
- Decoratori `@inject` e `@with_db`, entrambi *async-aware*.
- Creazione thread-safe degli `app_singleton`.
- Chiusura ordinata delle risorse `scoped` a fine contesto e degli `app_singleton` allo `shutdown`.
- CLI a decoratori (`app.console.command`), con esecuzione dei comandi dentro uno scope.
- Suite di test completa, incluso il test di isolamento tra contesti concorrenti.
