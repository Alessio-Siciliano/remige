# Changelog

Tutte le modifiche rilevanti a questo progetto sono documentate qui.
Il formato segue [Keep a Changelog](https://keepachangelog.com/it/1.1.0/)
e il progetto adotta il [Semantic Versioning](https://semver.org/lang/it/).

## [Non rilasciato]

### Aggiunto
- Marcatore `py.typed` (PEP 561): i type checker ora usano le annotazioni di Remige.

### Modificato
- Attivazione dello scope centralizzata in `activate_scope()` (`context.py`), usata sia da
  `Application.scope()` sia da `Application.scope_async()`.

### Corretto
- Annotazioni dei context manager: `Generator`/`AsyncGenerator` al posto di `Iterator`
  (deprecato con `@contextmanager`); aggiunto il tipo di ritorno mancante a `scope_async()`.
- `ConsoleApp.command()` ora preserva la firma della funzione decorata (`TypeVar`), invece
  di restituire un `Callable` generico.
- Esempi in `examples/` tipizzati: passano `mypy --strict` e `pyright` in modalità strict.

### Da fare (roadmap)
- Autowiring per **tipo**: risoluzione delle dipendenze dalle annotazioni dei parametri.
- Integrazione ASGI (middleware che apre uno scope per richiesta HTTP).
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
