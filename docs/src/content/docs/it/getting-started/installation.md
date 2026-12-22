---
title: "Installazione"
---

## Requisiti

- **Python 3.12** o più recente (Remige è provato fino alla 3.15).
- Nient'altro: senza extra, Remige usa solo la libreria standard.

### Versioni di Python supportate

Remige segue il calendario di Python. Ogni ottobre esce una nuova versione di Python, che
riceve correzioni di sicurezza per cinque anni; poi arriva a *fine vita* e non ne riceve più.

- **Una nuova versione di Python** è supportata dal primo rilascio di Remige dopo la sua uscita.
- **Una versione a fine vita** viene tolta nel successivo rilascio minor di Remige (per
  esempio 0.4.0), mai in un rilascio patch (0.3.2): lo dice il [CHANGELOG](https://github.com/Alessio-Siciliano/remige/blob/main/CHANGELOG.md).

Non devi tenerne traccia tu: `pip` installa l'ultimo Remige che funziona con il tuo Python.
Le date di ogni versione sono nel
[calendario dei rilasci di Python](https://devguide.python.org/versions/); la 3.12, per
esempio, arriva a fine vita a ottobre 2028.

## Installare Remige

<div class="tabset">
<div class="tablist" role="tablist">
<button role="tab" id="tg1-t0" aria-selected="true" aria-controls="tg1-p0">pip</button>
<button role="tab" id="tg1-t1" aria-selected="false" aria-controls="tg1-p1" tabindex="-1">uv</button>
<button role="tab" id="tg1-t2" aria-selected="false" aria-controls="tg1-p2" tabindex="-1">Poetry</button>
</div>
<div role="tabpanel" id="tg1-p0" aria-labelledby="tg1-t0">


```bash
pip install remige
```

</div>
<div role="tabpanel" id="tg1-p1" aria-labelledby="tg1-t1" hidden>


```bash
uv add remige
```

</div>
<div role="tabpanel" id="tg1-p2" aria-labelledby="tg1-t2" hidden>


```bash
poetry add remige
```

</div>
</div>

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">Versioni beta</span>


Remige è in beta (`0.1.0bN`): l'API è quella pensata per la 1.0, ma un rilascio può ancora
cambiarla, e ogni cambiamento di questo tipo è nella sezione ⚠️ Breaking changes. Le novità di ogni versione sono nelle [Novità](../project/changelog.md); cosa
promette ogni versione, e come aggiornare, è in [Versioni e compatibilità](../project/compatibility.md).

</div>
</div>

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
Remige {{ remige_version }}
$ remige --help
usage: remige <command> [arguments] [options]
...
```

Se `remige` non è nel `PATH` (per esempio in un virtualenv non attivato), `python -m remige`
fa la stessa cosa.

## Cosa installa, e cosa no

| Pacchetto | Cosa aggiunge |
|---|---|
| `remige` | container, scope, provider, CLI, moduli inclusi (database SQLite, mail, storage, cache, log), middleware ASGI |
| `remige[postgres]` | `psycopg[binary,pool]`: PostgreSQL, sincrono e asincrono, con il pool |
| `remige[crypto]` | `cryptography`: la cifratura dei dati con [`Encrypter`](../modules/security.md#5-dati-cifrati-encrypter) |
| `remige[mail-templates]` | `jinja2`: template HTML per le email con [`MailTemplates`](../modules/mail.md#template) |
| `remige[zip-password]` | `pyzipper`: archivi zip con password (AES-256) con [`create_archive`](../modules/archives.md#zip-con-password) |

Remige non installa un framework web: il middleware ASGI funziona con quello che usi già
(FastAPI, Starlette, Litestar, ...). Vedi [Integrazione web](../modules/web.md).

## Creare un progetto: `remige new`

Con Remige installato, `remige new` crea un progetto nuovo e già pronto: le cartelle, le
impostazioni, le dipendenze e un primo test che passa.

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">Prima di `remige new`: il comando `remige` sul tuo computer</span>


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
installare niente e lanciarlo al volo: `uvx remige new shop`.

**Perché non basta `pip install remige`?** Sui sistemi Linux recenti (Ubuntu, Debian,
Fedora, ...) `pip install` fuori da un ambiente virtuale si ferma con l'errore
`externally-managed-environment`, per non toccare il Python del sistema. pipx e uv danno a
ogni strumento il suo ambiente isolato, e a te solo il comando.

Questa copia serve solo a creare i progetti. Dentro il progetto, `pip install -e ".[dev]"`
installa Remige di nuovo, nel suo ambiente virtuale: con l'ambiente attivo, `remige
migrate` e gli altri comandi usano quella copia, con la versione scritta in
`pyproject.toml`. Così ogni progetto ha la sua versione di Remige.

</div>
</div>

```text
$ remige new shop
Created the project in shop/: 13 files.

Next:
  cd shop
  python -m venv .venv
  source .venv/bin/activate        # on Windows: .venv\Scripts\activate
  pip install -e ".[dev]"
  pytest
```

Poi esegui i passi che stampa, uno alla volta: entri nella cartella, crei un ambiente virtuale
(`.venv`) e lo attivi, installi il progetto con gli strumenti di sviluppo e lanci i test. Se
`pytest` passa, è tutto a posto.

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Con uv</span>


Al posto di `venv` e `pip`: `uv sync --extra dev`, poi `uv run pytest` (e `uv run remige
...` per ogni comando).

</div>
</div>

Il progetto parte **leggero**: nessun modulo di Remige è attivo, nemmeno il database. In
`bootstrap/app.py` c'è la lista `ENABLED_PROVIDERS`, con il solo `AppProvider` (il tuo); ogni
modulo che ti serve (database, mail, cache, coda, scheduler...) si accende aggiungendo lì il suo
provider, come spiega la sua guida. Il primo che quasi tutti aggiungono è il database: lo fa il
passo 2 del [Primo progetto](first-project.md#2-attivare-il-database), o direttamente
`--sqlite` e `--postgres`. Tutti i moduli e come si attivano: [Attivare i moduli](../modules/index.md#attivare-i-moduli).

| Comando | Cosa crea |
|---|---|
| `remige new shop` | la cartella `shop/`, senza moduli attivi |
| `remige new .` | il progetto nella cartella in cui sei, se è vuota (una cartella con solo `.git` va bene) |
| `remige new projects/shop` | la cartella `shop/` dentro `projects/` |
| `remige new shop --sqlite` | in più il modulo database attivo (`DatabaseProvider` in `ENABLED_PROVIDERS`), con SQLite: `.env` punta a `database.sqlite3`, un file nella cartella del progetto (fuori da git), quindi non c'è un server da installare; un test che lancia le migrazioni, e `remige migrate` tra i passi stampati |
| `remige new shop --postgres` | in più il modulo database attivo (`DatabaseProvider` in `ENABLED_PROVIDERS`), `.env` già con PostgreSQL, la dipendenza `remige[postgres]` e un test che lancia le migrazioni; tra i passi stampati c'è anche `remige migrate` |
| `remige new shop --fastapi` | in più `main.py`, un'API web con FastAPI e `RemigeMiddleware`, e il suo test |

Le opzioni si combinano: `remige new shop --sqlite --fastapi`. `--sqlite` e `--postgres` si
escludono: il database è uno. Cambiarlo dopo chiede solo un altro `DATABASE_URL` in `.env` (e
`remige[postgres]` per PostgreSQL): le migrazioni sono le stesse.

### I file creati

```text
shop/
├── app/                     # il tuo codice: servizi, comandi, eventi, job
├── bootstrap/
│   └── app.py               # dove nasce l'applicazione, con ENABLED_PROVIDERS: remige la trova da solo
├── providers/
│   └── app_provider.py      # i tuoi servizi e comandi, con esempi
├── tests/
│   ├── conftest.py          # un'applicazione nuova per ogni test, con le impostazioni dei test
│   └── test_app.py          # un primo test, che passa
├── .env                     # le impostazioni di questa macchina, fuori da git, leggibili solo da te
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
$ remige new shop --fastapi
Created the project in shop/: 15 files.
...
  pytest
  uvicorn main:api --reload
```

`main.py` collega FastAPI a Remige con `RemigeMiddleware` (uno scope per ogni richiesta) e ha
un endpoint d'esempio: apri `http://127.0.0.1:8000/` e risponde
`{"app": "Shop", "status": "ok"}`. Cosa vogliono dire `main:api` e `--reload`, e come
aggiungere i tuoi servizi agli endpoint, è spiegato in
[Integrazione web](../modules/web.md#il-comando-uvicorn).

L'API la costruisce una funzione, `create_api(application)`, così i test possono costruirla con
la loro applicazione: `tests/test_web.py` chiama l'endpoint con la fixture `client`, come spiega
[Testare → Un'API web, con FastAPI](testing.md#unapi-web-con-fastapi).

I controlli di salute per Kubernetes e il monitoraggio (`/health/livez`, `/health/readyz`,
`/health/healthz`) **non** ci sono: sono facoltativi. Per aggiungerli bastano `HealthProvider` in
`ENABLED_PROVIDERS` e due righe in `main.py`: vedi
[Salute dell'applicazione](../modules/health.md#4-nella-tua-app-web-health_app).

### Le regole

- **Non sovrascrive mai niente.** Se la cartella esiste e contiene già qualcosa, si ferma e
  lo dice, senza toccare nulla:

    ```text
    $ remige new shop
    Error: The folder 'shop' is not empty (notes.txt): nothing was overwritten. Choose another name, or empty it.
    ```

- **Il nome** diventa il nome della cartella, il nome del pacchetto in `pyproject.toml` e
  `APP_NAME` (`my-shop` diventa `My shop`). Sono ammessi lettere, numeri, `-` e `_`, a
  partire da una lettera.
- **Funziona ovunque**, anche fuori da un progetto: è l'unico comando che non cerca
  `bootstrap/app.py`. Per averlo ovunque, installalo con pipx o uv (vedi il riquadro sopra).
- **Non tocca git.** Se vuoi, `git init` lo lanci tu: il `.gitignore` è già pronto.

## E adesso?

<div class="cards">
<article class="card">

<h3>[Il primo progetto](first-project.md)</h3>

Un'applicazione completa in un file, spiegata riga per riga; poi un progetto vero, con
`remige new`.

</article>
<article class="card">

<h3>[Configurazione](configuration.md)</h3>

Il file `.env` e tutte le impostazioni.

</article>
<article class="card">

<h3>[Struttura del progetto](structure.md)</h3>

Dove mettere servizi, provider, migrazioni e comandi.

</article>
</div>
