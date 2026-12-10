# Changelog

Tutte le modifiche rilevanti a questo progetto sono documentate qui.
Il formato segue [Keep a Changelog](https://keepachangelog.com/it/1.1.0/)
e il progetto adotta il [Semantic Versioning](https://semver.org/lang/it/).

## [Unreleased]

### Da fare (roadmap)
- **Schema builder** per le migrazioni (prossima versione): tabelle, colonne, indici e chiavi
  esterne scritti in Python, con l'SQL generato per SQLite e PostgreSQL.
- Altri driver opzionali come extra: Redis per la cache, MySQL, ...
- Scope come *Unit of Work*: commit/rollback automatico sul confine del contesto.

## [0.1.0a2] - 2026-12-10

### ⚠️ Cambiamenti incompatibili
Remige passa dall'iniezione a decoratori alla **dependency injection a classi**.

- I servizi si registrano **per classe** invece che per nome: `app.register(Connessione, ...)` al
  posto di `app.register("db", ...)`, e `app.resolve(UserService)` restituisce un `UserService`.
- Rimossi `@inject` e `@with_db`: le dipendenze si dichiarano nel **costruttore** e le transazioni
  si gestiscono con `@transactional(Connessione)`.
- CLI: rimosso il decoratore `@app.console.command(...)`; i comandi sono sottoclassi di `Command`
  registrate con `app.console.add(...)`. Un comando inesistente ora restituisce exit code `2`
  (convenzione di `argparse`) invece di `1`.

### Aggiunto
- **Moduli inclusi**, solo con la libreria standard, ognuno con interfaccia, implementazioni
  scelte dalle impostazioni e provider; attivabili tutti con `DEFAULT_PROVIDERS`
  (documentati in `docs/moduli.md`, esempio in `examples/04_moduli_inclusi.py`):
  - `remige.modules.database`: database SQL; `Connection` per richiesta (righe come dizionari,
    pronta per `@transactional`) e `Database`; driver SQLite e PostgreSQL (extra
    `pip install "remige[postgres]"`, con psycopg 3), altri con `Database.register_driver()`;
  - `remige.modules.mail`: `Mailer` con `SmtpMailer`, `LogMailer` e `FakeMailer`; `Message` con HTML,
    cc/bcc e allegati;
  - `remige.modules.storage`: `Storage` con `LocalStorage` e `MemoryStorage`, protetto dai percorsi che
    escono dalla cartella;
  - `remige.modules.archive`: `ZipArchiver`, protetto da *zip slip* e *zip bomb*;
  - `remige.modules.cache`: `Cache` con `MemoryCache` (scadenza, `remember()`);
  - `remige.modules.log`: `logging.Logger` configurato dalle impostazioni.
- **Migrazioni del database**: file versionati in `database/migrations/`
  con una sottoclasse di `Migration` (`up()`/`down()`), eseguiti a *batch* e ognuno in una
  transazione. Comandi `make:migration`, `migrate`, `migrate:status`, `migrate:rollback`,
  `migrate:reset`, `migrate:refresh`, `migrate:fresh` con le opzioni `--step`,
  `--path`, `--force` e conferma con `APP_ENV=production`), aggiunti da `DatabaseProvider`;
  `make:migration` precompila il file dal nome (`create_users_table`, `add_x_to_users_table`).
  `Migrator` per usarle dal codice; `MigrationError`. Guida in `docs/migrazioni.md`, esempio in
  `examples/database/migrations/`.
- **Comando `remige`** (anche `python -m remige`): trova l'applicazione con
  `--app modulo:variabile`, `REMIGE_APP`, `bootstrap/app.py`/`app.py`/`main.py`, o usa i moduli
  inclusi; `remige migrate` funziona in un progetto con solo `.env` e `database/migrations/`.
- **`AsyncConnection`** per gli endpoint `async def`: stessi metodi di `Connection` con `await`,
  connessione aperta al primo uso e chiusa a fine scope; psycopg async per PostgreSQL, SQLite in un
  thread. `Database.register_driver(..., async_driver=...)`.
- **Seeder**: classi in `database/seeders/` con le dipendenze nel costruttore, eseguite in
  un'unica transazione; `Seeder.call()` per chiamarne altri. Comandi `remige db:seed [--class]`,
  `remige make:seeder` e opzione `--seed` di `migrate`, `migrate:fresh`, `migrate:refresh`.
  `SeederRunner` per usarli dal codice; `SeederError`. Guida in `docs/seeder.md`, esempio in
  `examples/database/seeders/`.
- **`migrate --pretend`** e **`migrate:rollback --pretend`**: mostrano l'SQL senza eseguirlo.
- **`remige schema:dump [--prune]`**: salva lo schema in `database/schema/<database>-schema.sql`
  (`SCHEMA_PATH`); su un database vuoto `migrate` lo carica prima delle migrazioni successive.
  PostgreSQL usa `pg_dump`/`psql`, con la password in `PGPASSWORD`.
- **`app.override(Tipo, oggetto)`**: sostituisce un servizio dentro un `with`, per i test.
- **Pool di connessioni** per PostgreSQL (`DB_POOL=true`, `DB_POOL_MIN`, `DB_POOL_MAX`,
  `DB_POOL_TIMEOUT`), con `psycopg_pool` (ora nell'extra `postgres`), sincrono e asincrono:
  le richieste prendono in prestito una connessione aperta e la restituiscono, dopo un rollback
  delle modifiche non confermate. `Database.register_driver(..., pool=..., async_pool=...)`
  per altri database.
- **`Config`**: impostazioni lette da `.env` e variabili d'ambiente, con letture tipizzate;
  ogni `Application` ne ha una, iniettabile ovunque. `ConfigError` e `UnsafePathError`.
- **Autowiring per tipo**: il `Container` costruisce i servizi leggendo le annotazioni del
  costruttore (o della factory), ricorsivamente. Le classi concrete non registrate si costruiscono
  da sole; classi astratte e `Protocol` si collegano a un'implementazione
  (`app.singleton(Mailer, SmtpMailer)`).
- Scorciatoie di registrazione `app.transient()`, `app.scoped()`, `app.singleton()` e
  `app.instance()` (oggetto già pronto, non chiuso da Remige allo `shutdown`).
- **`ServiceProvider`** con le fasi `register()` e `boot()`:
  `Application(providers=[...])` e `app.register_provider(...)`.
- **`Command`**: comandi CLI a classi con argomenti e opzioni `argparse`, dipendenze nel
  costruttore e `handle()` anche `async def`.
- **`@transactional(Connessione)`**: commit/rollback attorno ai metodi dei servizi, anche con
  driver async; le transazioni annidate si uniscono a quella esterna (un solo commit).
- `resolve(Tipo)`: prende un servizio dallo scope attivo dove non c'è un costruttore (endpoint a
  funzione, script).
- Controlli sul grafo delle dipendenze: `CircularDependencyError`, `ScopeMismatchError` (un
  `app_singleton` che dipende da un servizio `scoped`, anche indirettamente) e
  `UnresolvableDependencyError`.
- `RemigeMiddleware` (`remige.asgi`): middleware ASGI che apre uno scope per ogni richiesta HTTP o
  connessione WebSocket e chiude gli `app_singleton` allo spegnimento del server (lifespan).
  Nessuna dipendenza esterna; documentato in `docs/web.md`, esempio in `examples/03_fastapi.py`.
- Supporto ai **driver asincroni**: `app.scope_async()` e il nuovo `app.shutdown_async()`
  attendono `aclose()`/`close()` asincroni.
- `AsyncResourceError`: sollevata quando una connessione async è usata da `@transactional` su un
  metodo sincrono, invece di perdere il commit in silenzio.
- Marcatore `py.typed` (PEP 561): i type checker ora usano le annotazioni di Remige.
- Pubblicazione automatica su PyPI e release su GitHub quando si crea un tag `v*`
  (`.github/workflows/release.yml`, con Trusted Publishing: nessun token salvato).
- `.env.example` con tutte le impostazioni dei moduli inclusi.
- `SECURITY.md` per segnalare vulnerabilità in privato; template per bug e proposte.
- Copertura dei test misurata in CI (soglia minima 95%, oggi al 100%) e pubblicata su Codecov
  (token nel secret `CODECOV_TOKEN`);
  controllo dei tipi con mypy e della formattazione in CI; Dependabot aggiorna le GitHub Actions
  ogni settimana.
- CI: un job di integrazione prova il modulo database su un PostgreSQL vero (container di
  servizio, `pytest -m integration tests/integration`).

### Modificato
- `migrate:status` e le altre letture non creano più la tabella `migrations`: la crea il primo
  `migrate`.
- **Test riscritti con pytest**, in una cartella `tests/` che ricalca i pacchetti
  (`tests/container`, `tests/modules/database/migrations`, ...): `pytest tests/container` prova
  solo il container. I test unitari non usano servizi veri (PostgreSQL è simulato) e coprono il
  100%; quelli su un PostgreSQL vero sono in `tests/integration`, con `pytest -m integration`.
- Le migrazioni sono il sottopacchetto `remige.modules.database.migrations` (`migration`,
  `migrator`, `stubs`, `commands`); gli import da `remige.modules.database` non cambiano.
- README in inglese (anche la descrizione su PyPI); le guide in `docs/` restano in italiano.
- **Le impostazioni si controllano all'avvio**: ogni provider dei moduli inclusi crea il suo
  servizio in `boot()`, quindi un `DATABASE_URL` senza driver (o senza psycopg), `MAIL_HOST`
  mancante o un `LOG_LEVEL` sbagliato fermano `Application(...)` invece della prima richiesta.
  `Database.register_driver()` accetta `requires=(pacchetto, comando)` per questo controllo.
- **Login SMTP in chiaro rifiutato**: con un utente, `SmtpMailer` richiede STARTTLS o SSL;
  `MAIL_INSECURE_LOGIN=true` per i server locali che non li supportano.
- `remige.modules.database` è ora un pacchetto (`connection`, `drivers`, `pool`, `migrations/`,
  `provider`); gli import da `remige.modules.database` non cambiano.
- SQLite apre le connessioni con `autocommit=False`: anche `CREATE`/`ALTER TABLE` stanno in una
  transazione e il rollback le annulla.
- **Avvio più veloce**: i moduli inclusi si caricano al primo uso, `asyncio` solo per i comandi
  async e `smtplib`/`ssl` solo all'invio di un'email. `import remige` passa da ~105 a ~48 ms,
  di cui ~43 sono la libreria standard di base (`typing`, `inspect`, `pathlib`, `logging`).
- La versione si scrive solo in `__version__` (`src/remige/__init__.py`); `pyproject.toml` la legge
  da lì. I link del README sono assoluti, così funzionano anche sulla pagina PyPI.
- Pacchetto riorganizzato: il sottopacchetto `container/` raccoglie container, scope e contesto;
  il sottopacchetto `modules/` raccoglie i moduli inclusi; nella radice stanno i moduli singoli
  `application`, `config`, `console`, `provider`, `transactional` e `asgi`.
- `run_in_context()` e `run_in_context_async()` sono tipizzati: restituiscono il tipo della
  funzione eseguita.
- Attivazione dello scope centralizzata in `activate_scope()` (`container/context.py`), usata sia da
  `Application.scope()` sia da `Application.scope_async()`.
- Documentazione: `docs/decoratori.md` sostituito da `docs/transazioni.md`; `docs/concetti.md` e
  `docs/cli.md` riscritti per l'API a classi.

### Corretto
- Con driver async `commit`, `rollback` e `close` venivano chiamati senza `await`: il commit non
  avveniva e le connessioni restavano aperte (solo un `RuntimeWarning: coroutine was never awaited`).
- La chiusura degli `app_singleton` ora registra gli errori nel logger `remige`, come quella delle
  risorse `scoped`, invece di ignorarli.
- Annotazioni dei context manager: `Generator`/`AsyncGenerator` al posto di `Iterator`
  (deprecato con `@contextmanager`); aggiunto il tipo di ritorno mancante a `scope_async()`.
- Esempi in `examples/` tipizzati: passano `mypy --strict` e `pyright` in modalità strict.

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
