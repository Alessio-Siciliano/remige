# Configurazione

## Il file `.env`

Le impostazioni di un'applicazione Remige stanno nelle **variabili d'ambiente** e, per comodità,
in un file **`.env`** nella cartella da cui parte l'applicazione:

```ini title=".env"
APP_NAME="Il mio negozio"
APP_ENV=local
DATABASE_URL=sqlite:///database.sqlite3
MAIL_DRIVER=log
```

- Una riga per impostazione, `CHIAVE=valore`. Sono ammessi il prefisso `export`, i commenti con
  `#` (anche a fine riga, dopo uno spazio) e i valori tra virgolette singole o doppie.
- Le **variabili d'ambiente vere hanno la precedenza** sul file: in produzione si impostano nel
  server o nel container, e `.env` serve in sviluppo.
- Una riga scritta male ferma l'avvio: `.env, riga 3: atteso CHIAVE=valore, trovato '...'`.

!!! warning "`.env` resta fuori da git"

    Contiene password e chiavi. Metti nel repository un `.env.example` con le chiavi e valori
    finti, e aggiungi `.env` al `.gitignore`.

## Leggere le impostazioni

Ogni `Application` ha una `Config`, che si chiede nel costruttore come qualsiasi servizio:

```python
from remige import Config


class Benvenuto:
    def __init__(self, config: Config) -> None:
        self.nome_app = config.get_str("APP_NAME", "La mia app")
        self.giorni_prova = config.get_int("GIORNI_PROVA", 30)
        self.debug = config.get_bool("DEBUG", False)
```

| Metodo | Restituisce |
|---|---|
| `get(chiave, default=None)` | il testo, o `default` |
| `require(chiave)` | il testo; `ConfigError` se manca |
| `get_str(chiave, default)` | il testo |
| `get_int(chiave, default)` / `get_float(chiave, default)` | il numero; `ConfigError` se non è un numero |
| `get_bool(chiave, default)` | `True` per `1`, `true`, `yes`, `on`, `si`, `sì`; `False` per `0`, `false`, `no`, `off` o vuoto; altrimenti `ConfigError` |
| `get_path(chiave, default)` | un `Path` |
| `chiave in config` | se l'impostazione c'è |

Le tue impostazioni non vanno dichiarate da nessuna parte: aggiungile a `.env` e leggile.

## Una `Config` scritta a mano

`Application()` legge `.env` e l'ambiente da sola. Per passarle impostazioni precise (in un
test, in uno script) si scrive la `Config` a mano: allora `.env` non viene letto.

```python
from remige import DEFAULT_PROVIDERS, Application, Config

config = Config({"DATABASE_URL": "sqlite:///:memory:", "MAIL_DRIVER": "log"})
app = Application(providers=DEFAULT_PROVIDERS, config=config)
```

`Config.load(env_file=".env.test")` legge un altro file (o nessuno, con `env_file=None`), e poi
l'ambiente.

## Le impostazioni si controllano all'avvio

Ogni provider dei moduli inclusi crea il suo servizio quando l'applicazione parte. Un
`DATABASE_URL` senza driver, `MAIL_HOST` mancante con `MAIL_DRIVER=smtp` o un `LOG_LEVEL`
sbagliato fermano `Application(...)` con un `ConfigError` chiaro, invece di far fallire la
prima richiesta di un utente:

```text
ConfigError: DATABASE_URL=postgresql://utente@localhost/db richiede il pacchetto 'psycopg':
installalo con `pip install "remige[postgres]"`.
```

Le connessioni al database invece si aprono solo quando servono.

## L'ambiente: `APP_ENV`

`APP_ENV` dice dove gira l'applicazione: `local` (il default), `testing`, `staging`,
`production`, o quello che usi tu. Remige guarda un solo valore: con **`APP_ENV=production`**
i comandi che modificano il database chiedono conferma (vedi
[Deploy](deployment.md#le-conferme-in-produzione)). Leggilo anche nel tuo codice:

```python
if config.get_str("APP_ENV", "local") == "production":
    ...
```

## Tutte le impostazioni

### Applicazione

| Impostazione | Default | Cosa fa |
|---|---|---|
| `APP_NAME` | nessuno | il nome dell'applicazione (anche il nome del logger, se manca `LOG_NAME`) |
| `APP_ENV` | `local` | l'ambiente; `production` attiva le conferme dei comandi |

### Database

| Impostazione | Default | Cosa fa |
|---|---|---|
| `DATABASE_URL` | `sqlite:///database.sqlite3` | il database: `sqlite:///file.db`, `sqlite:///:memory:`, `sqlite:////percorso/assoluto.db`, `postgresql://utente:password@host:5432/nome` |
| `DB_POOL` | `false` | pool di connessioni (PostgreSQL) |
| `DB_POOL_MIN` | `1` | connessioni sempre aperte |
| `DB_POOL_MAX` | `10` | connessioni al massimo, per processo |
| `DB_POOL_TIMEOUT` | quello del pool (30 s) | secondi di attesa di una connessione libera |
| `MIGRATIONS_PATH` | `database/migrations` | la cartella delle migrazioni |
| `MIGRATIONS_TABLE` | `migrations` | la tabella che ricorda le migrazioni eseguite |
| `SEEDERS_PATH` | `database/seeders` | la cartella dei seeder |
| `SCHEMA_PATH` | `database/schema` | dove `schema:dump` salva lo schema |
| `IMPORTS_PATH` | `database/imports` | i file SQL da caricare (`db:import`, `schema:import --file`, `run_sql_file`) |
| `EXPORTS_PATH` | `database/exports` | i file SQL scritti (`db:export`, `--output`) |
| `STUBS_PATH` | `stubs` | i tuoi modelli per `make:migration` e `make:seeder` |

### Mail

| Impostazione | Default | Cosa fa |
|---|---|---|
| `MAIL_DRIVER` | `log` | `log` scrive le email nel log, `smtp` le invia |
| `MAIL_HOST` | obbligatoria con `smtp` | il server SMTP |
| `MAIL_PORT` | `587` | la porta |
| `MAIL_USERNAME` / `MAIL_PASSWORD` | nessuno | le credenziali (senza, niente login) |
| `MAIL_STARTTLS` | `true` | cifra la connessione con STARTTLS |
| `MAIL_SSL` | `false` | connessione SSL diretta (di solito porta 465) |
| `MAIL_FROM` | nessuno | il mittente predefinito |
| `MAIL_INSECURE_LOGIN` | `false` | permette il login senza cifratura (solo per server locali) |

### Storage

| Impostazione | Default | Cosa fa |
|---|---|---|
| `STORAGE_DRIVER` | `local` | `local` (cartella su disco) o `memory` |
| `STORAGE_ROOT` | `storage` | la cartella di `local` |

### Cache

| Impostazione | Default | Cosa fa |
|---|---|---|
| `CACHE_DRIVER` | `memory` | la cache in memoria del processo |
| `CACHE_TTL` | nessuna scadenza | la durata predefinita, in secondi |

### Log

| Impostazione | Default | Cosa fa |
|---|---|---|
| `LOG_NAME` | `APP_NAME`, oppure `app` | il nome del logger |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` |
| `LOG_FILE` | nessuno | il file; senza, scrive sullo standard error |
| `LOG_FORMAT` | `%(asctime)s %(levelname)-8s %(name)s: %(message)s` | il formato di `logging` |

### La CLI

| Variabile d'ambiente | Cosa fa |
|---|---|
| `REMIGE_APP` | dove `remige` trova l'applicazione, es. `mio_progetto.app:app` (vedi [Console](../basics/console.md)) |

## Un `.env.example` completo

```ini title=".env.example"
APP_NAME="La mia app"
APP_ENV=local

# Database (PostgreSQL: pip install "remige[postgres]")
DATABASE_URL=sqlite:///database.sqlite3
# DATABASE_URL=postgresql://utente:password@localhost:5432/nome
# DB_POOL=true
# DB_POOL_MAX=10

# Mail: "log" in sviluppo, "smtp" in produzione
MAIL_DRIVER=log
# MAIL_HOST=smtp.example.com
# MAIL_USERNAME=
# MAIL_PASSWORD=
# MAIL_FROM=noreply@example.com

STORAGE_DRIVER=local
STORAGE_ROOT=storage

CACHE_DRIVER=memory
# CACHE_TTL=300

LOG_LEVEL=INFO
# LOG_FILE=storage/logs/app.log
```
