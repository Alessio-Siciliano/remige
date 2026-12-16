# Installazione

## Requisiti

- **Python 3.12** o più recente (Remige è provato fino alla 3.15).
- Nient'altro: senza extra, Remige usa solo la libreria standard.

## Installare Remige

=== "pip"

    ```bash
    pip install remige
    ```

=== "uv"

    ```bash
    uv add remige
    ```

=== "Poetry"

    ```bash
    poetry add remige
    ```

!!! note "Versioni alfa"

    Remige è in versione alfa (`0.1.0aN`): l'API può ancora cambiare tra una versione e
    l'altra. Le novità di ogni versione sono nelle [Novità](../prologue/changelog.md).

### Con PostgreSQL

SQLite è incluso in Python. Per PostgreSQL serve il driver psycopg 3, che si installa con
l'extra `postgres` (comprende anche il pool di connessioni):

```bash
pip install "remige[postgres]"
```

Per altri database (MySQL, SQL Server, ...) si registra il driver del database: vedi
[Connessioni e query](../database/getting-started.md#altri-database).

### Dai sorgenti

Per provare l'ultima versione, o per contribuire:

```bash
git clone https://github.com/Alessio-Siciliano/remige.git
cd remige
uv sync                     # Remige e gli strumenti di sviluppo: pytest, ruff, mypy
```

## Verificare l'installazione

L'installazione aggiunge il comando `remige`:

```text
$ remige --version
Remige 0.1.0a6
$ remige --help
usage: remige <command> [arguments] [options]
...
```

Se `remige` non è nel `PATH` (per esempio in un virtualenv non attivato), `python -m remige`
fa la stessa cosa.

## Cosa installa, e cosa no

| Pacchetto | Cosa aggiunge |
|---|---|
| `remige` | container, scope, provider, CLI, moduli inclusi (database SQLite, mail, storage, zip, cache, log), middleware ASGI |
| `remige[postgres]` | `psycopg[binary,pool]`: PostgreSQL, sincrono e asincrono, con il pool |
| `remige[crypto]` | `cryptography`: la cifratura dei dati con [`Encrypter`](../digging-deeper/security.md#5-dati-cifrati-encrypter) |

Remige non installa un framework web: il middleware ASGI funziona con quello che usi già
(FastAPI, Starlette, Litestar, ...). Vedi [Integrazione web](../basics/web.md).

## Creare un progetto: `remige new`

Con Remige installato, `remige new` crea un progetto nuovo e già pronto: le cartelle, le
impostazioni, le dipendenze e un primo test che passa.

!!! info "Prima di `remige new`: il comando `remige` sul tuo computer"

    Il comando `remige` nasce quando installi Remige. Ma `remige new` serve proprio a creare il
    progetto, quindi la prima volta Remige va installato **fuori** da qualsiasi progetto, come
    strumento da terminale. Basta farlo una volta sola, con pipx o con uv:

    ```bash
    # con pipx (su Debian/Ubuntu: sudo apt install pipx; su Fedora: sudo dnf install pipx)
    pipx ensurepath              # una volta sola, poi chiudi e riapri il terminale
    pipx install remige

    # oppure con uv
    uv tool install remige
    ```

    Da quel momento `remige new` funziona in qualsiasi cartella. Con uv puoi anche non
    installare niente e lanciarlo al volo: `uvx remige new negozio`.

    **Perché non basta `pip install remige`?** Sui sistemi Linux recenti (Ubuntu, Debian,
    Fedora, ...) `pip install` fuori da un ambiente virtuale si ferma con l'errore
    `externally-managed-environment`, per non toccare il Python del sistema. pipx e uv danno a
    ogni strumento il suo ambiente isolato, e a te solo il comando.

    Questa copia serve solo a creare i progetti. Dentro il progetto, `pip install -e ".[dev]"`
    installa Remige di nuovo, nel suo ambiente virtuale: con l'ambiente attivo, `remige
    migrate` e gli altri comandi usano quella copia, con la versione scritta in
    `pyproject.toml`. Così ogni progetto ha la sua versione di Remige.
```text
$ remige new negozio
Creato il progetto in negozio/: 13 file.

Ora:
  cd negozio
  python -m venv .venv
  source .venv/bin/activate        # su Windows: .venv\Scripts\activate
  pip install -e ".[dev]"
  pytest
```

Poi esegui i passi che stampa, uno alla volta: entri nella cartella, crei un ambiente virtuale
(`.venv`) e lo attivi, installi il progetto con gli strumenti di sviluppo e lanci i test. Se
`pytest` passa, è tutto a posto.

!!! tip "Con uv"

    Al posto di `venv` e `pip`: `uv sync --extra dev`, poi `uv run pytest` (e `uv run remige
    ...` per ogni comando).

Il progetto parte **leggero**: nessun modulo di Remige è attivo, nemmeno il database. In
`bootstrap/app.py` c'è la lista `ENABLED_PROVIDERS`, con il solo `AppProvider` (il tuo); ogni
modulo che ti serve (database, mail, cache, coda, scheduler...) si accende aggiungendo lì il suo
provider, come spiega la sua guida. Il primo che quasi tutti aggiungono è il database: lo fa il
passo 2 del [Primo progetto](first-project.md#2-attivare-il-database), o direttamente
`--sqlite` e `--postgres`. Tutti i moduli e come si attivano: [Attivare i moduli](../digging-deeper/modules.md#attivare-i-moduli).

| Comando | Cosa crea |
|---|---|
| `remige new negozio` | la cartella `negozio/`, senza moduli attivi |
| `remige new .` | il progetto nella cartella in cui sei, se è vuota (una cartella con solo `.git` va bene) |
| `remige new progetti/negozio` | la cartella `negozio/` dentro `progetti/` |
| `remige new negozio --sqlite` | in più il modulo database attivo (`DatabaseProvider` in `ENABLED_PROVIDERS`), con SQLite: `.env` punta a `database.sqlite3`, un file nella cartella del progetto (fuori da git), quindi non c'è un server da installare; un test che lancia le migrazioni, e `remige migrate` tra i passi stampati |
| `remige new negozio --postgres` | in più il modulo database attivo (`DatabaseProvider` in `ENABLED_PROVIDERS`), `.env` già con PostgreSQL, la dipendenza `remige[postgres]` e un test che lancia le migrazioni; tra i passi stampati c'è anche `remige migrate` |
| `remige new negozio --fastapi` | in più `main.py`, un'API web con FastAPI e `RemigeMiddleware`, e il suo test |

Le opzioni si combinano: `remige new negozio --sqlite --fastapi`. `--sqlite` e `--postgres` si
escludono: il database è uno. Cambiarlo dopo chiede solo un altro `DATABASE_URL` in `.env` (e
`remige[postgres]` per PostgreSQL): le migrazioni sono le stesse.

### I file creati

```text
negozio/
├── app/                     # il tuo codice: servizi, comandi, eventi, job
├── bootstrap/
│   └── app.py               # dove nasce l'applicazione, con ENABLED_PROVIDERS: remige la trova da solo
├── providers/
│   └── app_provider.py      # i tuoi servizi e comandi, con esempi
├── tests/
│   ├── conftest.py          # un'applicazione nuova per ogni test, con le impostazioni dei test
│   └── test_app.py          # un primo test, che passa
├── .env                     # le impostazioni di questa macchina, fuori da git
├── .env.example             # le stesse chiavi con valori finti, da mettere in git
├── .gitignore               # tiene fuori da git .env, .venv, il database SQLite, storage/
├── pyproject.toml           # il nome, Python 3.12+, la dipendenza remige e pytest per lo sviluppo
└── README.md                # come avviarlo e i comandi di tutti i giorni
```

Ogni cartella Python ha anche il suo `__init__.py`. Le altre cartelle (`database/migrations/`,
`app/events/`, `storage/`, ...) nascono da sole quando servono: la
[Struttura del progetto](structure.md) le spiega una per una.

### Con FastAPI

Remige non è legato a un framework web, quindi l'API si aggiunge solo se la chiedi:

```text
$ remige new negozio --fastapi
Creato il progetto in negozio/: 15 file.
...
  pytest
  uvicorn main:api --reload
```

`main.py` collega FastAPI a Remige con `RemigeMiddleware` (uno scope per ogni richiesta) e ha
un endpoint d'esempio: apri `http://127.0.0.1:8000/` e risponde
`{"app": "Negozio", "stato": "ok"}`. Come aggiungere i tuoi servizi agli endpoint è spiegato in
[Integrazione web](../basics/web.md).

L'API la costruisce una funzione, `create_api(application)`, così i test possono costruirla con
la loro applicazione: `tests/test_web.py` chiama l'endpoint con la fixture `client`, come spiega
[Testare → Un'API web, con FastAPI](../testing/index.md#unapi-web-con-fastapi).

I controlli di salute per Kubernetes e il monitoraggio (`/health/livez`, `/health/readyz`,
`/health/healthz`) **non** ci sono: sono facoltativi. Per aggiungerli bastano `HealthProvider` in
`ENABLED_PROVIDERS` e due righe in `main.py`: vedi
[Salute dell'applicazione](../digging-deeper/health.md#4-nella-tua-app-web-health_app).

### Le regole

- **Non sovrascrive mai niente.** Se la cartella esiste e contiene già qualcosa, si ferma e
  lo dice, senza toccare nulla:

    ```text
    $ remige new negozio
    Errore: La cartella 'negozio' non è vuota (appunti.txt): non sovrascrivo niente. Scegli un altro nome, o svuotala.
    ```

- **Il nome** diventa il nome della cartella, il nome del pacchetto in `pyproject.toml` e
  `APP_NAME` (`mio-negozio` diventa `Mio negozio`). Sono ammessi lettere, numeri, `-` e `_`, a
  partire da una lettera.
- **Funziona ovunque**, anche fuori da un progetto: è l'unico comando che non cerca
  `bootstrap/app.py`. Per averlo ovunque, installalo con pipx o uv (vedi il riquadro sopra).
- **Non tocca git.** Se vuoi, `git init` lo lanci tu: il `.gitignore` è già pronto.

## E adesso?

<div class="grid cards" markdown>

-   :material-rocket-launch-outline: **[Il primo progetto](first-project.md)**

    Un'applicazione completa in un file, spiegata riga per riga; poi un progetto vero, con
    `remige new`.

-   :material-cog-outline: **[Configurazione](configuration.md)**

    Il file `.env` e tutte le impostazioni.

-   :material-folder-outline: **[Struttura del progetto](structure.md)**

    Dove mettere servizi, provider, migrazioni e comandi.

</div>
