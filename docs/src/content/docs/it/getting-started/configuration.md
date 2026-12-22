---
title: "Configurazione"
---

## Il file `.env`

Le impostazioni di un'applicazione Remige stanno nelle **variabili d'ambiente** e, per comodità,
in un file **`.env`** nella cartella da cui parte l'applicazione:

```ini title=".env"
APP_NAME="My shop"
APP_ENV=local
DATABASE_URL=sqlite:///database.sqlite3
MAIL_DRIVER=log
```

- Una riga per impostazione, `KEY=value`. Sono ammessi il prefisso `export`, i commenti con
  `#` (anche a fine riga, dopo uno spazio) e i valori tra virgolette singole o doppie.
- Le **variabili d'ambiente vere hanno la precedenza** sul file: in produzione si impostano nel
  server o nel container, e `.env` serve in sviluppo.
- Una riga scritta male ferma l'avvio: `.env, line 3: expected KEY=value, found '...'`.

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">`.env` resta fuori da git</span>


Contiene password e chiavi. Metti nel repository un `.env.example` con le chiavi e valori
finti, e aggiungi `.env` al `.gitignore`.

</div>
</div>

## Leggere le impostazioni

Ogni `Application` ha una `Config`, che si chiede nel costruttore come qualsiasi servizio. In
un progetto creato con `remige new`, aggiungi le tue impostazioni a `.env`:

```ini title=".env"
APP_NAME=Shop
TRIAL_DAYS=14
DEBUG=true
```

Poi leggile una volta sola nel costruttore della tua classe:

```python title="app/welcome.py"
from remige import Config


class Welcome:
    def __init__(self, config: Config) -> None:
        self.app_name = config.get_str("APP_NAME", "My app")
        self.trial_days = config.get_int("TRIAL_DAYS", 30)
        self.debug = config.get_bool("DEBUG", False)
```

```python title="script.py"
from app.welcome import Welcome
from bootstrap.app import app

welcome = app.resolve(Welcome)   # il container le passa la Config, letta da .env
print(welcome.app_name, welcome.trial_days, welcome.debug)
```

```text
$ python script.py
Shop 14 True
```

Un posto solo legge le impostazioni e le salva come attributi tipizzati (`welcome.app_name`,
`welcome.trial_days`, `welcome.debug`); il resto del codice usa quegli attributi, non `get_str`
su `welcome`. `Welcome` non va registrata: il container la costruisce da solo (vedi
[Container dei servizi](../under-the-hood/container.md)).

- Senza la riga `TRIAL_DAYS` in `.env`, `welcome.trial_days` prende il default `30`.
- Con un valore del tipo sbagliato, ad esempio `TRIAL_DAYS=abc`, `get_int` solleva un
  `ConfigError`:

```text
ConfigError: 'TRIAL_DAYS' must be an integer, not 'abc'.
```

| Metodo | Restituisce |
|---|---|
| `get(key, default=None)` | il testo, o `default` |
| `require(key)` | il testo; `ConfigError` se manca |
| `get_str(key, default)` | il testo |
| `get_int(key, default)` / `get_float(key, default)` | il numero; `ConfigError` se non è un numero |
| `get_bool(key, default)` | `True` per `1`, `true`, `yes`, `on` (maiuscole o minuscole); `False` per `0`, `false`, `no`, `off` o vuoto; altrimenti `ConfigError` |
| `get_path(key, default)` | un `Path` |
| `key in config` | se l'impostazione c'è |

Le tue impostazioni non vanno dichiarate da nessuna parte: aggiungile a `.env` e leggile.

## Una `Config` scritta a mano

`Application()` legge `.env` e l'ambiente da sola. Per passarle impostazioni precise (in un
test, in uno script) si scrive la `Config` a mano: allora `.env` non viene letto.

<!-- test: run and compare -->
```python title="script.py"
from remige import Application, Config


class Welcome:
    def __init__(self, config: Config) -> None:
        self.app_name = config.get_str("APP_NAME", "My app")
        self.trial_days = config.get_int("TRIAL_DAYS", 30)
        self.debug = config.get_bool("DEBUG", False)


config = Config({"APP_NAME": "Shop", "TRIAL_DAYS": "14", "DEBUG": "true"})
app = Application(config=config)

welcome = app.resolve(Welcome)
print(welcome.app_name, welcome.trial_days, welcome.debug)
```

```text
Shop 14 True
```

`Config.load(env_file=".env.test")` legge un altro file (o nessuno, con `env_file=None`), e poi
l'ambiente.

## Le impostazioni si controllano all'avvio

Ogni provider dei moduli attivi crea il suo servizio quando l'applicazione parte. Un
`DATABASE_URL` senza driver, `MAIL_HOST` mancante con `MAIL_DRIVER=smtp` o un `LOG_LEVEL`
sbagliato fermano `Application(...)` con un `ConfigError` chiaro, invece di far fallire la
prima richiesta di un utente:

```text
ConfigError: DATABASE_URL=postgresql://user@localhost/db needs the 'psycopg' package:
install it with `pip install "remige[postgres]"`.
```

Le connessioni al database invece si aprono solo quando servono.

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Controllare la configurazione prima del deploy</span>


Non serve un comando apposta: **ogni comando `remige` controlla il `.env` appena parte**,
prima di fare qualunque altra cosa. Nel deploy il primo passo, di solito `remige migrate`,
è già il controllo: con un'impostazione sbagliata si ferma con il messaggio e con il codice
di uscita `1`, e il deploy non va avanti.

```console
$ remige migrate
Error: 'MAIL_PORT' must be an integer, not '25x'.
$ echo $?
1
```

Questo controlla come sono scritte le impostazioni, non se i servizi rispondono. Per quello
c'è [`remige health`](../modules/health.md#3-il-comando-remige-health): si collega al
database e agli altri servizi e, con `HEALTH_MAIL=true`, anche al server di posta, con
utente e password. `remige health --ready` esce con `1` se un servizio critico non risponde.

Tre cose da sapere:

- **Un errore alla volta**: Remige si ferma al primo. Lo correggi e rilanci.
- **Si controllano i moduli attivi e i driver scelti**: `MAIL_PORT` conta solo con
  `MAIL_DRIVER=smtp`, `DB_POOL_MAX` solo con `DatabaseProvider`.
- **Un nome scritto male è un avviso, non un errore**: `LOG_LEVLE=INFO` viene ignorato (vale il
  default), e il log lo dice all'avvio:
  `WARNING remige: LOG_LEVLE is not a Remige setting: did you mean LOG_LEVEL?`. Solo i nomi con
  uno dei prefissi di Remige (`APP_`, `LOG_`, `MAIL_`, `DB_`, `DATABASE_`, `CACHE_`, `QUEUE_`,
  `STORAGE_`, `SCHEDULE_`, `HEALTH_`, `HASH_`) che somigliano a una sua impostazione: i tuoi
  (`APP_SUPPORT_EMAIL`) restano tranquilli. Un errore nel prefisso (`DATABSE_URL`) non si vede:
  se un'impostazione sembra non avere effetto, confronta il nome con
  [Tutte le impostazioni](#tutte-le-impostazioni).

</div>
</div>

## L'ambiente: `APP_ENV`

`APP_ENV` dice dove gira l'applicazione: `local` (il default), `testing`, `staging`,
`production`, o quello che usi tu. Remige guarda un solo valore: con **`APP_ENV=production`**
i comandi che modificano il database chiedono conferma (vedi
[Deploy](deployment.md#le-conferme-in-produzione)). Leggilo anche nel tuo codice:

```python
if config.get_str("APP_ENV", "local") == "production":
    ...
```

## Il fuso orario: la variabile `TZ`

`TZ` **non** è un'impostazione di Remige: è una **variabile standard di Linux, macOS e degli
altri sistemi Unix**, che dice in che fuso orario vive un processo. Ogni programma la legge da
solo: il sistema, Python (`datetime.now()`, `time.localtime()`), gli orari nei log, e quindi
anche lo [scheduler](../modules/scheduling.md), i cui orari sono quelli del server.

```bash
$ date
Fri Dec 11 17:30:00 UTC 2026
$ TZ=Europe/Rome date
Fri Dec 11 18:30:00 CET 2026
```

Senza `TZ`, un programma usa il fuso del sistema. Sul tuo computer di solito è il tuo; nei
**container** (Docker, Kubernetes, Cloud Run) è quasi sempre **UTC**, una o due ore indietro
rispetto all'Italia. Per cambiarlo, imposta `TZ` dove parte il processo:

<div class="tabset">
<div class="tablist" role="tablist">
<button role="tab" id="tg1-t0" aria-selected="true" aria-controls="tg1-p0">Dockerfile</button>
<button role="tab" id="tg1-t1" aria-selected="false" aria-controls="tg1-p1" tabindex="-1">Kubernetes</button>
<button role="tab" id="tg1-t2" aria-selected="false" aria-controls="tg1-p2" tabindex="-1">systemd</button>
<button role="tab" id="tg1-t3" aria-selected="false" aria-controls="tg1-p3" tabindex="-1">Terminale</button>
</div>
<div role="tabpanel" id="tg1-p0" aria-labelledby="tg1-t0">


```dockerfile
ENV TZ=Europe/Rome
```

</div>
<div role="tabpanel" id="tg1-p1" aria-labelledby="tg1-t1" hidden>


```yaml
env:
  - name: TZ
    value: Europe/Rome
```

</div>
<div role="tabpanel" id="tg1-p2" aria-labelledby="tg1-t2" hidden>


```ini
[Service]
Environment=TZ=Europe/Rome
```

</div>
<div role="tabpanel" id="tg1-p3" aria-labelledby="tg1-t3" hidden>


```bash
TZ=Europe/Rome remige schedule:work
```

</div>
</div>

- I nomi sono come `Europe/Rome`, `UTC`, `America/New_York`. Le immagini molto piccole possono
  non avere l'elenco dei fusi: `pip install tzdata` lo aggiunge per Python.
- `TZ` cambia l'ora di **tutto** il processo. Per cambiare solo gli orari dello scheduler c'è
  `SCHEDULE_TIMEZONE`, un'impostazione di Remige.
- Non cambia i dati già salvati: gli orari della coda sono secondi Unix, uguali in ogni fuso.
  Il database ha una sua impostazione del fuso (su PostgreSQL, `timezone`).
- Molti team tengono apposta i server in UTC e convertono solo quando mostrano gli orari alle
  persone: si evitano sorprese con l'ora legale. Vanno bene tutte e due le scelte, basta
  sapere quale hai fatto.

## Tutte le impostazioni

Ogni gruppo vale solo se il suo modulo è attivo, cioè se il suo provider è in
`ENABLED_PROVIDERS` ([Attivare i moduli](../modules/index.md#attivare-i-moduli)): per
esempio, senza `MailProvider` le impostazioni `MAIL_*` non vengono lette né controllate.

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
| `EXPORTS_PATH` | `exports` in `STORAGE_ROOT` | i file SQL scritti (`db:export`, `--output`) |
| `STUBS_PATH` | `stubs` | i tuoi modelli per i comandi `make:*` |

### Mail

| Impostazione | Default | Cosa fa |
|---|---|---|
| `MAIL_DRIVER` | `log` | `log` scrive le email nel log, `file` le salva in `.eml`, `smtp` le invia, `failover` prova più trasporti |
| `MAIL_FROM` | nessuno | il mittente predefinito, es. `Shop <noreply@shop.com>` |
| `MAIL_REPLY_TO` | nessuno | a chi vanno le risposte, se l'email non lo dice |
| `MAIL_TO_OVERRIDE` | nessuno | in staging: tutte le email vanno solo a questi indirizzi |
| `MAIL_QUEUE` | la coda predefinita | la coda delle email inviate con `queue()` |
| `MAIL_TEMPLATES` | `resources/mail` | la cartella dei template delle email di `MailTemplates` (`pip install "remige[mail-templates]"`) |
| `MAIL_HOST` | obbligatoria con `smtp` | il server SMTP |
| `MAIL_PORT` | `587` | la porta (`465` con `MAIL_SSL=true`) |
| `MAIL_USERNAME` / `MAIL_PASSWORD` | nessuno | le credenziali (senza, niente login) |
| `MAIL_STARTTLS` | `true` | cifra la connessione con STARTTLS |
| `MAIL_SSL` | `false` | connessione SSL diretta (di solito porta 465) |
| `MAIL_TIMEOUT` | `10` | i secondi di attesa del server SMTP |
| `MAIL_KEEPALIVE` | `0` | i secondi per cui riusare la connessione SMTP dopo un invio (es. `30` nel worker; vedi [Mail](../modules/mail.md#riusare-la-connessione-mail_keepalive)) |
| `MAIL_INSECURE_LOGIN` | `false` | permette il login senza cifratura (solo per server locali) |
| `MAIL_PATH` | `storage/mail` | la cartella dei file `.eml` con `MAIL_DRIVER=file` |
| `MAIL_FAILOVER` | obbligatoria con `failover` | i trasporti in ordine, es. `smtp,riserva,log` (vedi [Mail](../modules/mail.md#failover-un-server-di-riserva)) |

### Storage

| Impostazione | Default | Cosa fa |
|---|---|---|
| `STORAGE_ROOT` | `storage` | la cartella dei file dell'applicazione |

### Cache

| Impostazione | Default | Cosa fa |
|---|---|---|
| `CACHE_DRIVER` | `memory` | `memory` (nella memoria del processo) o `database` (in una tabella, condivisa da tutti i processi e i pod) |
| `CACHE_TTL` | nessuna scadenza | la durata predefinita, in secondi |
| `CACHE_TABLE` | `cache` | la tabella di `CACHE_DRIVER=database`; impostala prima di `remige cache:table` |

Valgono solo con `CacheProvider` tra i provider. Vedi
[Cache](../modules/cache.md#attivarla).

### Log

| Impostazione | Default | Cosa fa |
|---|---|---|
| `LOG_NAME` | `APP_NAME`, oppure `app` | il nome del logger |
| `LOG_LEVEL` | `DEBUG`; `INFO` con `APP_ENV=production` | il livello minimo: `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` |
| `LOG_CHANNELS` | `console`; `file` se c'è `LOG_FILE` | dove va il log: `console`, `file`, `daily`, `null`, ognuno con il suo livello se serve (`daily:WARNING`) |
| `LOG_FILE` | nessuno | il file dei canali `file` e `daily` |
| `LOG_RETENTION_DAYS` | `14` | quanti giorni di file tiene `daily`, oggi compreso |
| `LOG_FORMAT` | `text` | `text` (data, livello, nome, messaggio), `json` (per i programmi che raccolgono i log), oppure un formato di `logging` |

### Eventi

| Impostazione | Default | Cosa fa |
|---|---|---|
| `EVENTS_PATH` | `app/events` | la cartella di `make:event` |
| `LISTENERS_PATH` | `app/listeners` | la cartella di `make:listener` |

### Code

| Impostazione | Default | Cosa fa |
|---|---|---|
| `QUEUE_DRIVER` | `sync` | `sync` (il job parte subito) o `database` (una tabella e `remige queue:work`) |
| `QUEUE_NAME` | `default` | la coda dei job che non ne indicano una, e quella servita da `queue:work` |
| `QUEUE_TABLE` | `jobs` | la tabella dei job |
| `QUEUE_FAILED_TABLE` | `failed_jobs` | la tabella dei job falliti |
| `QUEUE_RETRY_AFTER` | `90` | i secondi dopo i quali un job preso da un worker che non l'ha finito torna disponibile |
| `JOBS_PATH` | `app/jobs` | la cartella di `make:job` |

Vedi [Code e job](../modules/queues.md).

### Scheduler

| Impostazione | Default | Cosa fa |
|---|---|---|
| `SCHEDULE_TIMEZONE` | quello del server | il fuso degli orari delle attività, es. `Europe/Rome` |
| `SCHEDULE_TABLE` | `scheduled_tasks` | la tabella delle attività: stato dell'ultimo giro e lucchetti di `without_overlapping` (vuole il database) |

Vedi [Attività pianificate](../modules/scheduling.md).

### Sicurezza

| Impostazione | Default | Cosa fa |
|---|---|---|
| `APP_KEY` | nessuno | la chiave per firmare e cifrare, almeno 32 caratteri, 10 diversi (`remige key:generate`); serve a `Signer`, `Encrypter` e alla coda e alla cache `database` |
| `APP_PREVIOUS_KEYS` | nessuna | le chiavi vecchie, separate da virgole: valide solo per rileggere |
| `HASH_SCRYPT_N` | `16384` | il costo di scrypt per le password (`1024` nei test) |

Vedi [Password, firme e cifratura](../modules/security.md).

### Salute

| Impostazione | Default | Cosa fa |
|---|---|---|
| `HEALTH_TIMEOUT` | `5` | secondi al massimo per un controllo di salute |
| `HEALTH_TOKEN` | nessuno | in produzione, chi lo manda (`Authorization: Bearer ...`) vede i dettagli di `/readyz` e `/healthz` |
| `HEALTH_QUEUE_MAX_WAIT` | `300` | secondi oltre i quali un job in attesa è in ritardo |
| `HEALTH_SCHEDULE_MAX_DELAY` | `180` | secondi di tolleranza per le attività dello scheduler |
| `HEALTH_MAIL` | `false` | `true` per controllare anche il server SMTP |

Vedi [Salute dell'applicazione](../modules/health.md).

### La CLI

| Variabile d'ambiente | Cosa fa |
|---|---|
| `REMIGE_APP` | dove `remige` trova l'applicazione, es. `my_project.app:app` (vedi [Comandi](../modules/console.md)) |

## Un `.env.example` completo

Questo è il `.env.example` che `remige new` scrive in ogni progetto: **tutte le impostazioni**,
raggruppate per modulo, con il loro default. Le righe che iniziano con `#` sono spente: copia nel
`.env` solo quelle che ti servono, senza il `#`.

<!-- .env.example -->
