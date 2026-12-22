---
title: "Log"
---

Il log è **sempre acceso**: Remige configura il `logging` della libreria standard di Python dalle
impostazioni, e puoi chiederlo nel costruttore come qualsiasi servizio, senza attivare niente.

```python title="app/services/orders.py"
import logging


class Orders:
    def __init__(self, log: logging.Logger) -> None:
        self.log = log

    def confirm(self, order_id: int) -> None:
        self.log.info("Order %d confirmed", order_id)
```

| Chiedi | Scope | Provider |
|---|---|---|
| `logging.Logger` | `app_singleton` | nessuno: sempre acceso |

È un `logging.Logger` vero: `debug`, `info`, `warning`, `error`, `exception`, con i
segnaposto `%s` e `%d` (meglio delle f-string: il testo si compone solo se la riga viene
scritta).

```text
2026-12-11 09:15:02,114 INFO     shop: Order 42 confirmed
```

Oltre al logger, Remige ti dà una funzione, in `remige`:

| Funzione | Async | Cosa fa |
|---|---|---|
| `current_trace_id()` | — | il `trace_id` della richiesta, del job, del task o del comando in corso, lo stesso delle righe del log; `None` fuori da un'unità di lavoro ([dettagli](#il-trace-id-nel-tuo-codice-current_trace_id)) |

## Sempre acceso

Quando nasce, l'`Application` collega al terminale (lo standard output) due logger:

- **il logger dell'applicazione**, quello che ricevi con `logging.Logger`, che si chiama come
  `APP_NAME`;
- **il logger di Remige**, `remige`, con i suoi figli: `remige.mail`, `remige.queue`,
  `remige.schedule`.

Così si vedono anche le righe di Remige, con data, livello e nome, anche in un progetto appena
creato con `remige new` o avviato con `uvicorn main:api`. Le email di `MAIL_DRIVER=log`, per
esempio, si scrivono nel terminale:

```text
2026-12-15 10:00:00,001 INFO     shop: Email (not sent, MAIL_DRIVER=log)
  From:       noreply@shop.com
  To:         ada@example.com
  Subject:    Welcome!
```

Il terminale è solo il punto di partenza: con `LOG_CHANNELS` il log può andare anche, o
invece, in un file, uno al giorno (vedi [Dove va il log](#dove-va-il-log-i-canali)).

Non c'è un `LogProvider`: il log non ha bisogno di un provider. (I progetti creati prima della
0.1.0b1 potrebbero ancora elencarlo: toglilo, non esiste più.)

## Un esempio completo

Un servizio chiede il logger nel costruttore e l'applicazione lo usa: niente da configurare, e
le righe escono nel terminale.

<!-- test: run -->
```python title="example.py"
import logging

from remige import Application, Config


class Orders:
    def __init__(self, log: logging.Logger) -> None:
        self.log = log

    def confirm(self, order_id: int) -> None:
        self.log.debug("Checking the stock of order %d", order_id)
        self.log.info("Order %d confirmed", order_id)


app = Application(config=Config({"APP_NAME": "shop", "LOG_LEVEL": "INFO"}))
app.resolve(Orders).confirm(42)
```

```text
2026-12-11 09:15:02,114 INFO     shop: Order 42 confirmed
```

La riga ha la data, il livello e il nome del logger, che è `APP_NAME`. La riga `debug` non c'è:
`LOG_LEVEL=INFO` mostra solo `INFO` e i livelli sopra. Senza `LOG_LEVEL`, in sviluppo la vedi
anche lei:

```text
2026-12-11 09:15:02,113 DEBUG    shop: Checking the stock of order 42
2026-12-11 09:15:02,114 INFO     shop: Order 42 confirmed
```

In un progetto `APP_NAME` e `LOG_LEVEL` vanno nel `.env` (vedi [Impostazioni](#impostazioni)).

## Usare il tuo logging

Se il `logging` di Python lo configuri già tu, Remige si fa da parte: le righe, le sue e quelle
dell'applicazione, vanno alla tua configurazione, **una volta sola**. Non importa se lo configuri
prima o dopo aver creato l'`Application`:

```python
import logging

logging.basicConfig(level=logging.INFO, format="%(levelname)s [%(name)s] %(message)s")
```

```text
INFO [shop] Order 42 confirmed
```

Succede lo stesso con un `dictConfig` sul logger radice, con una libreria che lo configura per
te, e con pytest (vedi [Nei test](#nei-test)).

Per dare invece ai servizi un logger tuo, registralo come qualsiasi servizio:

```python
app.instance(logging.Logger, logging.getLogger("shop.orders"))
```

## Impostazioni

| Impostazione | Default | Cosa fa |
|---|---|---|
| `LOG_NAME` | `APP_NAME`, oppure `app` | il nome del logger dell'applicazione |
| `LOG_LEVEL` | `DEBUG`; `INFO` con `APP_ENV=production` | il livello minimo: `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` |
| `LOG_CHANNELS` | `console`; `file` se c'è `LOG_FILE` | dove va il log: `console`, `file`, `daily`, `null` ([i canali](#dove-va-il-log-i-canali)) |
| `LOG_FILE` | nessuno | il file dei canali `file` e `daily` |
| `LOG_RETENTION_DAYS` | `14` | quanti giorni di file tiene `daily`, oggi compreso |
| `LOG_FORMAT` | `text` | `text`, `json`, oppure un formato tuo ([il formato](#il-formato-testo-o-json)) |

Valgono per il logger dell'applicazione e per quello di Remige. Un `LOG_LEVEL` sbagliato ferma
l'avvio: `Invalid LOG_LEVEL 'VERBOSE'. Allowed: DEBUG, INFO, WARNING, ERROR, CRITICAL.`

Senza `LOG_LEVEL` il livello segue `APP_ENV`; se imposti `LOG_LEVEL`, vince sempre lui:

| Nel `.env` | Livello | Cosa vedi |
|---|---|---|
| niente `LOG_LEVEL`, `APP_ENV=local`, `APP_ENV=testing` o niente `APP_ENV` | `DEBUG` | tutto, anche i dettagli |
| niente `LOG_LEVEL`, `APP_ENV=production` | `INFO` | gli eventi e i problemi, senza i dettagli |
| `LOG_LEVEL=WARNING` (qualunque `APP_ENV`) | `WARNING` | quello che dice `LOG_LEVEL` |

Ogni `APP_ENV` diverso da `production` conta come sviluppo.

<div class="tabset">
<div class="tablist" role="tablist">
<button role="tab" id="tg1-t0" aria-selected="true" aria-controls="tg1-p0">Sviluppo, meno righe</button>
<button role="tab" id="tg1-t1" aria-selected="false" aria-controls="tg1-p1" tabindex="-1">Produzione, solo i problemi</button>
<button role="tab" id="tg1-t2" aria-selected="false" aria-controls="tg1-p2" tabindex="-1">Produzione, letto da un programma</button>
</div>
<div role="tabpanel" id="tg1-p0" aria-labelledby="tg1-t0">


```ini title=".env"
LOG_LEVEL=INFO
```

</div>
<div role="tabpanel" id="tg1-p1" aria-labelledby="tg1-t1" hidden>


```ini
LOG_LEVEL=WARNING
```

</div>
<div role="tabpanel" id="tg1-p2" aria-labelledby="tg1-t2" hidden>


```ini
LOG_FORMAT=json
```

</div>
</div>

## Dove va il log: i canali

Un **canale** è un posto in cui il log scrive. Li scegli con `LOG_CHANNELS`, separati da
virgola:

| Canale | Dove scrive | Quando serve |
|---|---|---|
| `console` | il terminale (lo standard output) | sempre in sviluppo; in Docker, Kubernetes e systemd, che raccolgono il terminale |
| `file` | sempre lo stesso file, `LOG_FILE` | quando un altro programma (es. `logrotate`) gestisce già i file |
| `daily` | un file al giorno, con la data nel nome, e cancella i vecchi | su un server senza container, per avere i log su disco senza che crescano per sempre |
| `null` | da nessuna parte | uno strumento da riga di comando che deve restare in silenzio |

Senza `LOG_CHANNELS` il log va sul terminale, oppure in `LOG_FILE` se l'hai impostato: un
`.env` di prima continua a funzionare così com'è.

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Nessun file di log</span>


È il default: senza `LOG_CHANNELS` e senza `LOG_FILE` il log va solo sul terminale, e
Remige non crea nessun file. Se vuoi scriverlo, `LOG_CHANNELS=console`. Attento a una
`LOG_FILE` rimasta nel `.env`: da sola accende il canale `file`. Se preferisci tenere la
riga, lasciala vuota: `LOG_FILE=` vale come non scritta.

</div>
</div>

### Più canali insieme

```ini title=".env"
LOG_CHANNELS=console,daily
LOG_FILE=storage/logs/app.log
```

Ogni riga va sia sul terminale sia nel file di oggi, `storage/logs/app-2026-12-15.log`.

### Il livello di un canale

Dopo il nome del canale, con i due punti, puoi scrivere il suo **livello minimo**: il canale
scrive le righe da quel livello in su. Un canale senza livello usa `LOG_LEVEL`.

```ini title=".env"
LOG_LEVEL=INFO
LOG_CHANNELS=console,daily:WARNING
LOG_FILE=storage/logs/app.log
```

| Riga | Terminale (`INFO`, da `LOG_LEVEL`) | File di oggi (`WARNING`) |
|---|---|---|
| `DEBUG` | no | no |
| `INFO` | sì | no |
| `WARNING` | sì | sì |
| `ERROR` | sì | sì |
| `CRITICAL` | sì | sì |

Il terminale mostra tutto il racconto, il file tiene solo quello che va guardato, e resta
piccolo. Un errore più grave del livello minimo entra sempre: non c'è modo di perdere un
`CRITICAL` dimenticandolo.

Il livello di un canale può anche essere **più basso** di `LOG_LEVEL`: con
`LOG_LEVEL=WARNING` e `LOG_CHANNELS=console,daily:DEBUG` il terminale mostra solo i problemi e
il file tiene ogni dettaglio, per quando serve indagare.

### Il terminale: `console`

```ini title=".env"
LOG_CHANNELS=console
```

Ogni riga va sullo standard output, il terminale di chi ha avviato il processo. È il default,
quindi lo scrivi solo per renderlo esplicito, oppure insieme ad altri canali
(`LOG_CHANNELS=console,daily`). Docker, Kubernetes e systemd raccolgono il terminale di ogni
processo: lì è l'unico canale che serve ([quale scegliere](#quale-scegliere)).

### Sempre lo stesso file: `file`

```ini title=".env"
LOG_CHANNELS=file
LOG_FILE=/var/log/shop/app.log
```

Ogni riga si aggiunge in fondo a `/var/log/shop/app.log`, e Remige non lo rinomina né lo cancella
mai: il file cresce finché qualcun altro non se ne occupa. È il lavoro di `logrotate`. Remige
tiene il file aperto, quindi di' a `logrotate` di svuotarlo con `copytruncate` invece di
spostarlo: dopo uno spostamento, Remige continuerebbe a scrivere nel file spostato.

```text title="/etc/logrotate.d/shop"
/var/log/shop/app.log {
    daily
    rotate 14
    compress
    missingok
    copytruncate
}
```

Se `logrotate` non ti serve, usa `daily`: fa lo stesso da solo.

### Un file al giorno: `daily`

```ini title=".env"
LOG_CHANNELS=daily
LOG_FILE=storage/logs/app.log
LOG_RETENTION_DAYS=30
```

`LOG_FILE` dà il nome, `daily` ci aggiunge la data:

<!-- test: translated -->
```text
storage/logs/
├── app-2026-11-16.log
├── app-2026-11-17.log
├── ...
└── app-2026-12-15.log    ← oggi
```

- **Un file per giorno**, con le righe di quel giorno: dopo 20 giorni hai 20 file. A
  mezzanotte le righe nuove vanno nel file del giorno dopo.
- **`LOG_RETENTION_DAYS` giorni, oggi compreso** (default `14`): i file più vecchi si
  cancellano da soli, all'avvio e a ogni cambio di giorno. Con `14`, se oggi è il
  15 dicembre, il più vecchio che resta è quello del 2 dicembre.
- **Un giorno senza righe non crea il file.**
- **Si cancellano solo i file di `daily`**, quelli con il nome `app-AAAA-MM-GG.log`: gli altri
  file della cartella restano dove sono.
- **Più processi possono scrivere insieme**: il server web con più worker, `queue:work`,
  `schedule:work`. Nessun file viene rinominato: a mezzanotte ognuno apre il file del giorno
  dopo, senza pestare i piedi agli altri.
- **La cartella di `LOG_FILE` si crea da sola** se manca, anche con `file`.

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Leggere i file di log</span>


Nei container il log non va in un file: lo leggi con `docker compose logs -f web` e
`kubectl logs -f deployment/web`, e con systemd con `journalctl -u shop -f`. I file dei
canali `file` e `daily` invece si leggono con gli strumenti di sempre, senza niente di
Remige. Negli esempi `$(date +%F)` è la data di oggi, quella nel nome del file di `daily`.

=== "Linux e macOS"

    ```console
    $ tail -n 50 storage/logs/app-$(date +%F).log         # le ultime 50 righe di oggi
    $ tail -f storage/logs/app-$(date +%F).log            # in ascolto delle nuove (Ctrl+C per uscire)
    $ cat storage/logs/app-*.log | tail -n 50             # le ultime 50, anche dai giorni prima
    $ grep -A 20 ERROR storage/logs/app-2026-12-15.log    # gli errori, con le 20 righe dopo
    ```

=== "Con `LOG_FORMAT=json`"

    ```console
    $ tail -n 50 storage/logs/app-$(date +%F).log | jq -r '"\(.timestamp) \(.severity_text) \(.body)"'
    $ tail -f storage/logs/app-$(date +%F).log | jq -r --unbuffered '"\(.timestamp) \(.severity_text) \(.body)"'
    $ jq -c 'select(.severity_number >= 13)' storage/logs/app-*.log      # da WARNING in su
    $ jq -r 'select(.severity_text == "ERROR") | .body, (.attributes["exception.stacktrace"] // empty)' storage/logs/app-$(date +%F).log
    $ jq -c 'select(.trace_id == "4bf92f3577b34da6a3ce929d0e0e4736")' storage/logs/app-*.log
    ```

    Le prime due danno righe leggibili, la terza solo i problemi, la quarta gli errori con il
    loro traceback, l'ultima tutte le righe di [un lavoro](#seguire-un-lavoro-trace_id-e-span_id).

=== "Windows (PowerShell)"

    ```powershell
    PS> Get-Content "storage\logs\app-$(Get-Date -Format yyyy-MM-dd).log" -Tail 50
    PS> Get-Content "storage\logs\app-$(Get-Date -Format yyyy-MM-dd).log" -Tail 20 -Wait
    PS> Select-String -Path storage\logs\app-2026-12-15.log -Pattern ERROR -CaseSensitive -Context 0,20
    PS> Get-Content storage\logs\app-2026-12-15.log | ConvertFrom-Json | Where-Object severity_number -ge 13
    ```

    `-Wait` resta in ascolto come `tail -f`; l'ultima riga è per `LOG_FORMAT=json`.

Tre cose da sapere:

- **`tail` conta le righe del file**, e un errore con il traceback ne occupa più d'una. Per
  vederlo intero, `grep -A` con un numero abbastanza grande, oppure `LOG_FORMAT=json`, dove
  ogni riga del log è una riga del file.
- **`tail -f` segue il file che ha aperto.** Dopo mezzanotte `daily` scrive nel file del
  giorno dopo: rilancia il comando, e `$(date +%F)` prende la data nuova.
- **`app-*.log` è già in ordine di tempo**, perché la data nel nome è anno-mese-giorno.

</div>
</div>

### Nessun log: `null`

```ini title=".env"
LOG_CHANNELS=null
```

Nessuna riga viene scritta: per uno strumento da riga di comando che deve restare in silenzio, o
per uno script il cui output lo legge un altro programma. `null` non può stare con altri canali.
Se un comando `remige` fallisce, l'errore arriva comunque sullo standard error
([un comando che fallisce](#un-comando-remige-che-fallisce)).

### Quale scegliere

<div class="tabset">
<div class="tablist" role="tablist">
<button role="tab" id="tg2-t0" aria-selected="true" aria-controls="tg2-p0">Sviluppo</button>
<button role="tab" id="tg2-t1" aria-selected="false" aria-controls="tg2-p1" tabindex="-1">Docker o Kubernetes</button>
<button role="tab" id="tg2-t2" aria-selected="false" aria-controls="tg2-p2" tabindex="-1">Server con systemd</button>
<button role="tab" id="tg2-t3" aria-selected="false" aria-controls="tg2-p3" tabindex="-1">Server senza container</button>
</div>
<div role="tabpanel" id="tg2-p0" aria-labelledby="tg2-t0">


Niente: il log va sul terminale, con ogni dettaglio.

</div>
<div role="tabpanel" id="tg2-p1" aria-labelledby="tg2-t1" hidden>


```ini
APP_ENV=production
```

Il log resta sul terminale: `docker compose logs` e `kubectl logs` lo leggono da lì, e la
piattaforma lo conserva e lo ruota per te. Un file dentro il container sparirebbe con il
container. Se un raccoglitore legge i log del cluster (Loki, Datadog, il log del tuo
cloud), aggiungi `LOG_FORMAT=json`.

</div>
<div role="tabpanel" id="tg2-p2" aria-labelledby="tg2-t2" hidden>


```ini
APP_ENV=production
```

Anche qui il terminale: systemd lo raccoglie nel journal, e lo leggi con
`journalctl -u shop`.

</div>
<div role="tabpanel" id="tg2-p3" aria-labelledby="tg2-t3" hidden>


```ini
APP_ENV=production
LOG_CHANNELS=console,daily:WARNING
LOG_FILE=/var/log/shop/app.log
LOG_RETENTION_DAYS=30
```

Il terminale per chi guarda il processo, un file al giorno con i problemi dell'ultimo mese.

</div>
</div>

### Errori di configurazione

Un canale sbagliato ferma l'avvio, prima di aprire qualunque file, come un `LOG_LEVEL`
sbagliato:

| Nel `.env` | Errore |
|---|---|
| `LOG_CHANNELS=cosole` | `LOG_CHANNELS: invalid channel 'cosole'. Allowed: console, file, daily, null.` |
| `LOG_CHANNELS=console,daily:NOTICE` | `LOG_CHANNELS: invalid level 'NOTICE' for daily. Allowed: DEBUG, INFO, WARNING, ERROR, CRITICAL.` |
| `LOG_CHANNELS=daily`, senza `LOG_FILE` | `LOG_CHANNELS contains daily: set LOG_FILE, the file to write to (e.g. LOG_FILE=storage/logs/app.log).` |
| `LOG_CHANNELS=console,console:ERROR` | `LOG_CHANNELS: the channel console appears twice.` |
| `LOG_CHANNELS=null,console` | `LOG_CHANNELS: null turns the log off, it can't go with other channels.` |
| `LOG_RETENTION_DAYS=0` | `LOG_RETENTION_DAYS must be at least 1 (today's file).` |

Maiuscole e spazi non contano: `Console, daily:warning` va bene. Un'impostazione `LOG_` vuota
(`LOG_LEVEL=`, `LOG_FILE=`) vale come non scritta: usa il suo default. Anche i nomi brevi di Python
`WARN` e `FATAL` vanno bene, e valgono `WARNING` e `CRITICAL`.

Se usi [il tuo logging](#usare-il-tuo-logging), i canali tacciono come il terminale: le righe
vanno alla tua configurazione.

## Il formato: testo o JSON

`LOG_FORMAT` decide come è scritta ogni riga, in tutti i canali:

| `LOG_FORMAT` | Per chi | Una riga |
|---|---|---|
| `text` (il default) | per te, che leggi | `2026-12-15 08:00:03,412 ERROR    remige: Command newsletter:send failed: timeout` |
| `json` | per un programma che raccoglie i log | `{"timestamp": "2026-12-15T08:00:03.412+01:00", "severity_text": "ERROR", ...}` |
| un formato tuo | per te, a modo tuo | quello che scrivi, es. `%(levelname)s [%(name)s] %(message)s` |

**Scegli `json` quando un programma legge i tuoi log**: Grafana Loki, Datadog, Elastic, il log
del tuo cloud, un agente come Vector o Fluent Bit. Se li leggi tu (il terminale,
`journalctl`, il file del giorno), resta su `text`.

### Una riga in JSON

Una riga di log è una riga JSON. Qui è "aperta" per leggerla meglio:

```json
{
  "timestamp": "2026-12-15T08:00:03.412+01:00",
  "severity_text": "ERROR",
  "severity_number": 17,
  "body": "Command newsletter:send failed: smtp (smtp.example.com:587): timeout",
  "attributes": {
    "logger": "remige",
    "code.function.name": "_failed",
    "code.file.path": "/app/.venv/lib/python3.12/site-packages/remige/console.py",
    "code.line.number": 348,
    "thread.name": "MainThread",
    "exception.type": "remige.modules.mail.errors.MailError",
    "exception.message": "smtp (smtp.example.com:587): timeout",
    "exception.stacktrace": "Traceback (most recent call last):\n  ..."
  },
  "resource": {
    "service.name": "shop",
    "deployment.environment.name": "production",
    "process.pid": 4211
  },
  "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
  "span_id": "00f067aa0ba902b7"
}
```

I nomi sono quelli di [OpenTelemetry](https://opentelemetry.io/docs/specs/otel/logs/data-model/),
lo standard aperto per i log che quegli strumenti conoscono già:

| Campo | Cosa contiene |
|---|---|
| `timestamp` | data e ora, con il fuso orario |
| `severity_text` | il livello: `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` |
| `severity_number` | il livello in numero, per filtrare "da qui in su": `DEBUG` 5, `INFO` 9, `WARNING` 13, `ERROR` 17, `CRITICAL` 21 |
| `body` | il messaggio |
| `attributes` | i dettagli: chi ha scritto la riga (logger, funzione, file, riga, thread), i [campi di Remige](#i-campi-di-remige), i [tuoi campi](#i-tuoi-campi-extra) e, se c'è, l'errore con il traceback |
| `resource` | chi è il programma: `service.name` (`LOG_NAME`, oppure `APP_NAME`), `deployment.environment.name` (`APP_ENV`) e il numero del processo |
| `trace_id`, `span_id` | la storia e il pezzo di lavoro a cui appartiene la riga ([sotto](#seguire-un-lavoro-trace_id-e-span_id)); fuori da un'unità di lavoro non ci sono |

Il traceback sta **dentro la riga**, nel campo `exception.stacktrace`: un errore è una riga
sola, non dieci. `resource` distingue i progetti e gli ambienti quando i log di tutti finiscono
nello stesso posto.

### I campi di Remige

Ogni riga che Remige scrive porta, oltre al testo, i suoi **campi**: il job, l'attività,
l'email, quanto è durata. In `text` non si vedono; in `json` finiscono in `attributes`, e con
quelli filtri e fai grafici senza leggere il testo:

```json
{"severity_text": "INFO", "body": "Job SendMail: done in 120 ms",
 "attributes": {"logger": "remige.queue", ...,
   "event.name": "remige.job.done",
   "remige.job.name": "SendMail", "remige.job.id": 1234, "remige.job.queue": "default",
   "remige.job.attempt": 1, "remige.job.duration_ms": 120}}
```

- **`event.name` dice cosa è successo**, con un nome che non cambia: `remige.job.done`,
  `remige.mail.sent`. Il testo della riga può cambiare (una parola corretta, un giorno
  un'altra lingua); `event.name` no. Un allarme o un grafico va costruito su `event.name`, non
  sul testo.
- **I campi di Remige iniziano con `remige.`**, così non si scontrano con i
  [tuoi](#i-tuoi-campi-extra): un tuo `extra={"job": ...}` resta tuo.
- **Le durate sono numeri in millisecondi** (`duration_ms`): si sommano, si fanno medie e
  percentili.
- **Mai indirizzi email**: dei destinatari c'è il numero, non chi sono.

**Il worker** (`remige.queue`, [Code](queues.md)):

| `event.name` | Quando | Campi |
|---|---|---|
| `remige.worker.started` | il worker parte | `remige.worker.queues`: le code, es. `["mail", "default"]` |
| `remige.job.started` | un job parte (`DEBUG`) | `remige.job.name`, `remige.job.id`, `remige.job.queue`, `remige.job.attempt` |
| `remige.job.done` | un job è fatto | gli stessi, e `remige.job.duration_ms` |
| `remige.job.retry` | un job è fallito e si riprova | gli stessi, e `remige.job.duration_ms`, `remige.job.max_tries`, `remige.job.retry_in_s` |
| `remige.job.failed` | un job è fallito all'ultimo tentativo | gli stessi, e `remige.job.duration_ms`, `remige.job.max_tries` |
| `remige.job.unreadable` | un job in coda non si legge | `remige.job.id`, `remige.job.queue` |
| `remige.job.failed_hook_error` | `failed()` del job solleva un'eccezione | `remige.job.name` |
| `remige.worker.stopping` | arriva Ctrl+C o `SIGTERM` | nessuno |
| `remige.worker.stopped` | il worker esce | `remige.worker.processed`: quanti job ha eseguito |

**Lo scheduler** (`remige.schedule`, [Pianificazione](scheduling.md#9-log-ed-errori)):

| `event.name` | Quando | Campi |
|---|---|---|
| `remige.scheduler.started`, `remige.scheduler.stopping`, `remige.scheduler.stopped` | `schedule:work` parte, riceve Ctrl+C o `SIGTERM`, esce | nessuno |
| `remige.scheduler.idle` | `schedule:run` non ha niente da fare in questo minuto (`DEBUG`) | nessuno |
| `remige.task.started` | un'attività parte (`DEBUG`) | `remige.task.name`, `remige.task.schedule`: quando parte, es. `0 8 * * 1` |
| `remige.task.done`, `remige.task.failed` | un'attività è fatta, o fallita | gli stessi, e `remige.task.duration_ms` |
| `remige.task.skipped` | un'attività è saltata (`DEBUG`) | gli stessi, e `remige.task.skip_reason` |
| `remige.task.lock_not_renewed`, `remige.task.lock_lost` | il lucchetto di un'attività in corso non è stato rinnovato, o è stato perso (`WARNING`) | `remige.task.name`, `remige.task.schedule` |

**Le email** (`remige.mail`, [Email](mail.md#nel-log)):

| `event.name` | Quando | Campi |
|---|---|---|
| `remige.mail.sent` | inviata con SMTP | `remige.mail.subject`, `remige.mail.transport`, `remige.mail.duration_ms`, `remige.mail.recipients`: quanti destinatari |
| `remige.mail.saved` | salvata in un file (`MAIL_DRIVER=file`) | `remige.mail.subject`, `remige.mail.file` |
| `remige.mail.logged` | scritta nel log (`MAIL_DRIVER=log`) | `remige.mail.subject` |
| `remige.mail.cancelled` | fermata da un listener di `MailSending` | `remige.mail.subject` |
| `remige.mail.failover` | un server del failover non risponde | `remige.mail.subject`, `remige.mail.transport` |
| `remige.mail.refused` | il server rifiuta alcuni destinatari | `remige.mail.subject`, `remige.mail.refused`: quanti |

L'oggetto dell'email è nel testo della riga e nei campi: **non metterci dati personali**
("Ciao Mario, il tuo ordine…"), perché finirebbero nel log.

**Il resto**:

| `event.name` | Quando | Campi |
|---|---|---|
| `remige.command.failed` | un comando `remige` fallisce | `remige.command.name`, es. `newsletter:send` |
| `remige.error.unhandled` | un errore che nessuno gestisce ferma il programma o un thread | `thread.name` (c'è sempre) |
| `remige.service.close_failed` | un servizio solleva un'eccezione mentre si chiude | `remige.service.name` |
| `remige.service.not_closed` | un servizio con chiusura asincrona non si può chiudere qui | `remige.service.name` |
| `remige.health.listening` | i controlli di salute di `--health-port` sono accesi | `remige.health.port` |
| `remige.config.unknown_setting` | il nome di un'impostazione somiglia a uno di Remige, scritto male (`WARNING`, [dettagli](../getting-started/configuration.md#le-impostazioni-si-controllano-allavvio)) | `remige.config.setting`: il nome, mai il valore |

### Seguire un lavoro: `trace_id` e `span_id`

Un utente si iscrive: la richiesta web scrive le sue righe, mette in coda l'email, e il worker,
in un altro processo, scrive le sue. Con 50 iscrizioni al minuto quelle righe si mescolano con
le altre. Per tenerle insieme, ogni riga in JSON ha due campi in più:

```json
{"body": "New user subscribed", "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736", "span_id": "00f067aa0ba902b7", ...}
{"body": "Job SendMail: running", "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736", "span_id": "b7ad6b7169203331", ...}
{"body": "Job SendMail: failed (attempt 1 of 3, 5012 ms), retrying in 60 s: timeout", "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736", "span_id": "b7ad6b7169203331", ...}
{"body": "Job SendMail: running", "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736", "span_id": "e1c2d3f405a6b7c8", ...}
{"body": "Job SendMail: done in 120 ms", "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736", "span_id": "e1c2d3f405a6b7c8", ...}
```

- **`trace_id` è tutta la storia**: uguale dalla richiesta all'ultima riga del job, anche se il
  job gira in un altro processo e un minuto dopo. L'iscrizione successiva ha un altro
  `trace_id`.
- **`span_id` è il pezzo della storia**: la richiesta ha il suo, ogni tentativo del job il suo.
  Così sai se una riga l'ha scritta la richiesta, il primo tentativo o il secondo.

Nello strumento filtri per `trace_id` e vedi solo quella storia, dall'inizio alla fine. Gli
strumenti di tracce (Grafana Tempo, Jaeger, Datadog APM) usano anche `span_id`, per mostrare ogni
riga sotto il suo pezzo.

**Non devi fare niente**: Remige crea i codici da solo per ogni **unità di lavoro**.

| Unità di lavoro | `trace_id` | `span_id` |
|---|---|---|
| una richiesta web ([`RemigeMiddleware`](web.md#cosa-fa-il-middleware)) | nuovo; se arriva l'intestazione `traceparent`, continua quella storia | nuovo |
| un job in coda ([Code](queues.md)) | quello di chi l'ha messo in coda (una richiesta, un'attività, un comando) | nuovo a ogni tentativo |
| un'attività pianificata ([Pianificazione](scheduling.md)) | nuovo a ogni esecuzione | nuovo |
| un comando `remige` | nuovo a ogni comando | nuovo |
| uno script, l'avvio dell'applicazione | nessuno: la riga non ha questi campi | nessuno |

Un job eredita la storia di chi lo mette in coda: un'attività che mette in coda 100 email lega
a sé tutte le 100. Con `QUEUE_DRIVER=sync` il job gira subito, ma ha comunque il suo pezzo.

**Dove vive.** Durante il lavoro il trace sta in memoria, in una variabile di contesto di Python
(come lo scope di Remige): ogni richiesta ha la sua, e finito il lavoro sparisce. Quando il lavoro
mette in coda un job, il `trace_id` viene salvato dentro il job, nella tabella della coda: il
worker lo rilegge da lì, anche ore dopo, in un altro processo, a ogni tentativo. Non serve una
migrazione; un job messo in coda prima di questa versione inizia una storia nuova.

**Una storia è un lavoro, non un utente.** Se Ada si iscrive e cinque minuti dopo cambia la
password, sono due richieste, quindi due `trace_id`. Per vedere tutto quello che ha fatto Ada,
aggiungi tu il suo identificativo con [`extra`](#i-tuoi-campi-extra) e filtra per quello:

```python
self.log.info("Password changed", extra={"user_id": user.id})
```

**`traceparent`.** È l'intestazione HTTP dello standard
[W3C Trace Context](https://www.w3.org/TR/trace-context/), che usano OpenTelemetry, Datadog, i
load balancer e i servizi cloud:

```text
traceparent: 00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01
```

Se un altro servizio, o il tuo load balancer, la manda con la richiesta, la richiesta continua la
sua storia: i log dei due servizi hanno lo stesso `trace_id`. Un'intestazione sbagliata non è un
errore: la richiesta inizia una storia nuova, come chiede lo standard.

**Nel formato testo** i due campi non si vedono. In un [formato tuo](#un-formato-tuo) li aggiungi
con `%(trace_id)s` e `%(span_id)s`; fuori da un'unità di lavoro sono vuoti:

```ini title=".env"
LOG_FORMAT=%(asctime)s [%(trace_id)s] %(levelname)s %(name)s: %(message)s
```

```text
2026-12-15 10:00:03,412 [4bf92f3577b34da6a3ce929d0e0e4736] INFO remige.queue: Job SendMail: done in 120 ms
```

### Il trace id nel tuo codice: `current_trace_id()`

`current_trace_id()` restituisce il `trace_id` del lavoro in corso, lo stesso delle righe del
log. Mostrato all'utente, ti porta dritto alle righe di quella storia: l'utente ti manda il
codice, tu lo cerchi nel log.

```python
from fastapi import Request
from fastapi.responses import JSONResponse

from remige import current_trace_id


@api.exception_handler(PaymentRefused)
async def payment_refused(request: Request, exc: PaymentRefused) -> JSONResponse:
    return JSONResponse(
        {"error": "The payment didn't go through.", "code": current_trace_id()},
        status_code=402,
    )
```

```json
{"error": "The payment didn't go through.", "code": "4bf92f3577b34da6a3ce929d0e0e4736"}
```

- Funziona negli endpoint, nei servizi che chiamano, nei job, nelle attività e nei comandi.
- Fuori da un'unità di lavoro (uno script, l'avvio) restituisce `None`.
- Funziona nei gestori delle **tue** eccezioni (`@api.exception_handler(PaymentRefused)`),
  ma **non** in quello generico degli errori 500 (`@api.exception_handler(Exception)`): FastAPI e
  Starlette lo eseguono fuori da tutti i middleware, quando la richiesta di Remige è già finita, e
  lì `current_trace_id()` è `None`.

### Il trace e i thread

Il trace segue il lavoro da solo dentro `async def`, nei task di `asyncio`, negli endpoint `def`
di FastAPI e Starlette (che girano in un thread) e con `asyncio.to_thread`. **Un thread avviato
da te** (`threading.Thread`, `ThreadPoolExecutor`) invece parte senza: le sue righe non hanno
`trace_id`. Se ti serve, fallo partire con una copia del contesto:

```python
import contextvars
import threading

context = contextvars.copy_context()
threading.Thread(target=context.run, args=(import_file, path)).start()
```

Due richieste che girano insieme non si mescolano mai: ognuna ha il suo trace, anche nello
stesso processo.

### I tuoi campi: `extra`

Con `extra`, il parametro di `logging`, aggiungi alla riga i dati che servono a ritrovarla:

```python title="app/services/orders.py"
class Orders:
    def __init__(self, log: logging.Logger) -> None:
        self.log = log

    def confirm(self, order_id: int, total: float) -> None:
        self.log.info("Order confirmed", extra={"order_id": order_id, "total": total})
```

```json
{"timestamp": "...", "severity_text": "INFO", "body": "Order confirmed", "attributes": {"logger": "shop", ..., "order_id": 42, "total": 99.9}, "resource": {...}}
```

Nello strumento cerchi `order_id = 42` e trovi tutte le righe di quell'ordine, senza cercare nel
testo.

- In `text` i campi di `extra` non si vedono: puoi passarli sempre, anche se oggi il log è
  testo.
- Un valore che JSON non conosce (una data, un `Decimal`) diventa testo: `"2026-12-15"`.
- Alcuni nomi li usa già `logging` e non si possono passare: `message`, `msg`, `args`, `name`,
  `levelname` e gli altri [campi di `LogRecord`](https://docs.python.org/3/library/logging.html#logrecord-attributes).
  Python solleva un `KeyError` (`Attempt to overwrite 'name' in LogRecord`) quando la riga
  viene scritta: scegli un nome tuo (`order_id`, non `name`).
- **Niente dati personali** (email, nomi, indirizzi): un log è letto da molti e tenuto a lungo.
  Un identificativo (`customer_id`) basta a ritrovare il resto.

### Leggere il JSON con gli strumenti

Remige scrive righe JSON sul terminale o in un file; a portarle allo strumento ci pensa il suo
raccoglitore (l'agente di Datadog, Promtail o Grafana Alloy per Loki, l'OpenTelemetry
Collector), che legge il terminale dei container o i file. Ogni strumento va configurato una
volta sola:

<div class="tabset">
<div class="tablist" role="tablist">
<button role="tab" id="tg3-t0" aria-selected="true" aria-controls="tg3-p0">Grafana Loki</button>
<button role="tab" id="tg3-t1" aria-selected="false" aria-controls="tg3-p1" tabindex="-1">Datadog</button>
<button role="tab" id="tg3-t2" aria-selected="false" aria-controls="tg3-p2" tabindex="-1">OpenTelemetry Collector</button>
</div>
<div role="tabpanel" id="tg3-p0" aria-labelledby="tg3-t0">


Il filtro `json` di LogQL trasforma ogni campo in un'etichetta: i livelli annidati si
uniscono con `_`, e i punti diventano `_` (`attributes` → `remige.job.name` diventa
`attributes_remige_job_name`).

```text
{app="shop"} | json | attributes_event_name="remige.job.done" and attributes_remige_job_duration_ms > 2000
```

I job finiti in più di 2 secondi. Con `| line_format "{{.body}}"` vedi solo il messaggio.
Tutta la storia di un'iscrizione: `{app="shop"} | json | trace_id="4bf92f3577b34da6a3ce929d0e0e4736"`.

</div>
<div role="tabpanel" id="tg3-p1" aria-labelledby="tg3-t1" hidden>


L'agente legge le righe JSON da solo, e ogni campo si cerca subito:
`@attributes.event.name:remige.job.failed`. Per far riconoscere a Datadog messaggio, livello,
data e servizio, aggiungi alla pipeline dei log, una volta, questi "remapper":

| Remapper | Campo |
|---|---|
| Message remapper | `body` |
| Status remapper | `severity_text` |
| Date remapper | `timestamp` |
| Service remapper | `resource.service.name` |

</div>
<div role="tabpanel" id="tg3-p2" aria-labelledby="tg3-t2" hidden>


Il ricevitore `filelog` legge i file (o il terminale dei container) con un `json_parser`.
I nomi dei campi sono già quelli di OpenTelemetry: va solo detto quale campo è cosa.

| Nella riga di Remige | Nel record di OpenTelemetry |
|---|---|
| `timestamp` | il timestamp (formato ISO 8601, con il fuso) |
| `severity_number`, `severity_text` | la gravità (i numeri sono già quelli dello standard) |
| `body` | il body |
| `attributes` | gli attributi |
| `resource` | la resource |
| `trace_id`, `span_id` | il trace id e lo span id |

I dettagli sono nella documentazione del
[ricevitore filelog](https://github.com/open-telemetry/opentelemetry-collector-contrib/tree/main/receiver/filelogreceiver).

</div>
</div>

Remige non manda i log direttamente agli strumenti (il protocollo OTLP): li scrive, e il
raccoglitore li porta. È lo schema consigliato: se lo strumento non risponde, il raccoglitore
riprova, e l'applicazione non rallenta.

### Un formato tuo

Se `text` non ti va, scrivi il tuo con i [campi di `logging`](https://docs.python.org/3/library/logging.html#logrecord-attributes):

```ini title=".env"
LOG_FORMAT=%(levelname)s [%(name)s] %(message)s
```

```text
ERROR [remige] Command newsletter:send failed: timeout
```

Un formato che non è `text`, `json` o un formato di `logging` con almeno un campo `%(...)s`
ferma l'avvio. Così un errore di battitura non riempie il log di righe tutte uguali:

```text
Invalid LOG_FORMAT 'jsn'. Allowed: text, json, or a logging format (e.g. %(levelname)s %(message)s).
```

`text` e `json` si possono scrivere anche in maiuscolo.

## Chi altro scrive nel log

- `LogTransport` (con `MAIL_DRIVER=log`) scrive le email nel log dell'applicazione;
  `remige.mail` riceve le email inviate, salvate da `MAIL_DRIVER=file` o fermate da un
  listener, i server del failover che non rispondono e i destinatari rifiutati
  ([Email](mail.md#nel-log)).
- `remige.queue` riceve il racconto del worker: avvio, ogni job, arresto
  ([Code](queues.md)); `remige.schedule` quello dello scheduler: avvio, ogni attività, arresto
  ([Pianificazione](scheduling.md#9-log-ed-errori)). In corso a `DEBUG`, fatti a `INFO`, problemi a `WARNING` o
  `ERROR`.
- `remige.health` riceve la porta dei controlli di salute di `--health-port`.
- Gli errori di chiusura delle risorse a fine scope vanno nel logger `remige`.

## Errori con il traceback

Dentro un `except`, `log.exception(...)` aggiunge il traceback:

```python
try:
    self.payments.charge(customer, amount)
except PaymentDeclined:
    self.log.exception("Payment declined for %s", customer)
    return False
```

Scrivi l'errore dove lo **gestisci**. Se invece lo rilanci con `raise`, non scriverlo: lo
scrive chi lo riceve (il worker, il server web, `remige`), e lo vedresti due volte.

## Errori che nessuno gestisce

Un'eccezione risale da una funzione a chi l'ha chiamata, finché qualcuno non la ferma con un
`except`. Se arriva in cima senza che nessuno l'abbia fermata, Remige la scrive nel log, nel
logger `remige`, con il traceback. Così nessun errore resta fuori dal log, e nessuno ci finisce
due volte:

| Dove | Chi scrive l'errore |
|---|---|
| un job in coda | il worker: `Job X: failed ...` ([Code](queues.md)) |
| un'attività pianificata | lo scheduler: `Task X: failed ...` ([Pianificazione](scheduling.md#9-log-ed-errori)) |
| una richiesta web | il server web (uvicorn), con la risposta 500 |
| il tuo `except` | tu, se ti serve, con `log.exception(...)` |
| un comando `remige` | `remige`: `ERROR` |
| un tuo script, un tuo programma | Remige: `CRITICAL`, il programma si ferma |
| un thread | Remige: `ERROR`, il resto del programma continua |

### Un comando `remige` che fallisce

```text
$ remige newsletter:send
2026-12-15 08:00:03,412 ERROR    remige: Command newsletter:send failed: smtp (smtp.example.com:587): timeout
```

Un errore di Remige (`MailError`, `ConfigError`, ...) ha un messaggio che dice già cosa fare: una
riga sola. Ogni altro errore (un bug, il database) ha anche il traceback, per trovare il punto.
`remige` esce con codice `1` e chiude i servizi, come sempre.

Se il terminale non è tra i [canali](#dove-va-il-log-i-canali), la riga va nel file, e chi ha
lanciato il comando vede sul terminale dove guardare. Con `daily`, il file di oggi:

```text
$ remige newsletter:send
Command failed: the details are in the log (storage/logs/app-2026-12-15.log).
```

Con il tuo `logging` la riga va lì, e il terminale dice solo `Command failed: the details are
in the log.`: Remige non sa dove scrivi.

Se nessun canale scrive la riga (`LOG_CHANNELS=null`, o un canale da `CRITICAL`), il messaggio
va sullo standard error, perché un comando fallito non resti mai senza spiegazione:

```text
$ remige newsletter:send
Command failed: smtp (smtp.example.com:587): timeout
```

Gli errori che arrivano **prima** che l'applicazione esista restano un messaggio sullo standard
error, `Error: ...`: `remige` lanciato fuori da un progetto, o un `.env` che non va (es.
`LOG_LEVEL` sbagliato). Lì il log non è ancora acceso.

### Uno script, un thread

In un tuo programma (`python send.py`), un errore che nessuno gestisce ferma il programma.
Python stamperebbe il traceback nudo sullo standard error; con un'`Application` creata, finisce
nel log:

```text
$ python send.py
2026-12-15 12:40:02,118 CRITICAL remige: Unhandled error, the program stops: smtp (smtp.example.com:587): timeout
Traceback (most recent call last):
  File "send.py", line 12, in <module>
    mailer.send(email)
  ...
remige.modules.mail.errors.MailError: smtp (smtp.example.com:587): timeout
```

`CRITICAL` perché il programma si ferma. Un thread che muore per un errore è `ERROR`
(`Unhandled error in thread "name": ...`): il resto del programma continua.

Funziona con i ganci di Python per gli errori non gestiti, `sys.excepthook` e
`threading.excepthook`, che Remige imposta quando nasce l'`Application`:

- li imposta solo se sono ancora quelli di Python: un gancio tuo, o di uno strumento come
  Sentry, resta com'è;
- Ctrl+C (`KeyboardInterrupt`) non è un errore: resta come prima;
- il traceback compare una volta sola, nel log.

## Nei test

pytest configura il `logging` per catturare le righe, quindi Remige si fa da parte e `caplog` le
vede tutte, quelle dell'applicazione e quelle di Remige:

```python
import pytest


def test_confirm_writes_to_the_log(app: Application, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("INFO"), app.scope():
        app.resolve(Orders).confirm(42)
    assert "Order 42 confirmed" in caplog.text
```
