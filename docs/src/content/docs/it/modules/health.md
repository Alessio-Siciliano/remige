---
title: "Salute dell'applicazione"
---

Un'applicazione in produzione non la guardi tu: la guarda **Kubernetes**, il bilanciatore di
carico, il sistema di monitoraggio. Ognuno ogni tanto chiede "stai bene?", e decide cosa fare
dalla risposta: riavviare il container, smettere di mandargli richieste, svegliare qualcuno.

Remige risponde a quella domanda per te. Controlla da solo i suoi moduli (database, storage,
cache, coda, scheduler, mail), ti lascia aggiungere i tuoi controlli, e dà la risposta in tre
forme:

- un comando, `remige health`, per te e per gli script;
- tre indirizzi HTTP, `/livez`, `/readyz` e `/healthz`, per Kubernetes e il monitoraggio;
- un piccolo server sugli stessi indirizzi per i processi che non hanno un'app web: il worker
  della coda e lo scheduler.

```text
$ remige health
database   ok             3 ms  answers (postgresql)
storage    ok             1 ms  writes and deletes
cache      ok             0 ms  stores and reads back
queue      warning        4 ms  2 jobs failed: remige queue:failed
scheduler  ok             2 ms  4 tasks on time

Status: ready, with warnings: queue
```

## Attivarlo

Il modulo è **spento** finché non aggiungi `HealthProvider` ai provider dell'applicazione. In un
progetto creato con `remige new` la lista è `ENABLED_PROVIDERS`, in `bootstrap/app.py`:

```python title="bootstrap/app.py"
from providers.app_provider import AppProvider
from remige import Application, HealthProvider

ENABLED_PROVIDERS = [
    HealthProvider,
    AppProvider,
]

app = Application(providers=ENABLED_PROVIDERS)
```

Con `HealthProvider` puoi chiedere `Health`, i provider possono avere il metodo `health()`,
`remige` ha il comando `health`, e funzionano `health_app()` (gli indirizzi HTTP) e
`--health-port` dei worker. I controlli di Remige riguardano solo i moduli attivi: senza
`DatabaseProvider` non c'è il controllo `database`, e così via.

Senza `HealthProvider`, un provider con il metodo `health()` ferma `Application(...)` all'avvio,
e `health_app()` e `--health-port` si fermano con un messaggio che dice di aggiungerlo. I
controlli di salute sono facoltativi: `remige new --fastapi` non li attiva, e non monta
`/health` (come farlo è nella [sezione 4](#4-nella-tua-app-web-health_app)).

## Le parole, spiegate semplici

| Parola | Cos'è |
|---|---|
| **controllo** (*check*) | una prova veloce su una parte dell'app: "il database risponde?", "lo scheduler è passato alle 8?" |
| **esito** | com'è andato un controllo: `ok`, `warn` (funziona, ma guardaci) o `fail` (non funziona) |
| **critico** | un controllo senza cui l'app **non può servire richieste**: se fallisce, l'app non è pronta |
| **sonda** (*probe*) | la domanda che Kubernetes fa da solo, ogni pochi secondi, a un indirizzo HTTP del container |
| **liveness** ("sei vivo?") | il processo risponde, o è bloccato? Se no, Kubernetes **riavvia** il container |
| **readiness** ("sei pronto?") | può ricevere richieste adesso? Se no, Kubernetes **non gli manda traffico**, ma non lo riavvia |
| **report** | l'elenco di tutti i controlli con il loro esito: per te e per il monitoraggio |

## 1. Tre domande diverse

La parte più importante di questa pagina è capire perché le domande sono **tre** e non una.

| | `/livez` | `/readyz` | `/healthz` |
|---|---|---|---|
| **La domanda** | il processo è vivo? | posso mandarti richieste? | come sta tutto? |
| **Chi la fa** | Kubernetes (`livenessProbe`) | Kubernetes (`readinessProbe`), il bilanciatore | tu, il monitoraggio |
| **Cosa guarda** | **niente**: se risponde, è vivo | solo i controlli **critici** | tutti i controlli |
| **Se va male** | il container viene riavviato | il container esce dal traffico, finché non torna pronto | qualcuno viene avvisato |
| **Risposta** | 200 o 503 | 200 o 503 | 200, o 503 se un controllo è fallito; con il report in JSON |

Perché non controllare tutto ovunque? Perché ogni domanda ha una conseguenza diversa, e
sbagliare domanda fa danni veri.

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">Mai il database in `/livez`</span>


Immagina che `/livez` controlli il database. Il database si ferma per due minuti per un
aggiornamento: **tutti** i container rispondono "non sono vivo", e Kubernetes li riavvia
**tutti**. Riavviarli non aggiusta il database; in compenso, quando il database torna,
trova tutti i container che ripartono insieme e si collegano tutti nello stesso istante.
Un problema di due minuti diventa un disservizio più lungo.

Per questo `/livez` di Remige **non controlla niente**: se il processo risponde, è vivo.
Il riavvio serve solo per un processo davvero bloccato, e il riavvio è l'unica cura.

</div>
</div>

Con lo stesso database fermo, ecco cosa rispondono le tre domande:

| Cosa succede | `/livez` | `/readyz` | `/healthz` |
|---|---|---|---|
| tutto bene | 200 | 200 | 200, tutto `ok` |
| il database è fermo | 200: il processo sta bene | **503**: senza database non serve richieste | 503, `database` in `fail` |
| 500 job in coda da mezz'ora | 200 | 200: l'API funziona lo stesso | 200, `queue` in `warn` |
| lo scheduler non è passato alle 8 | 200 | 200 | 200, `scheduler` in `warn` |
| la cache non risponde | 200 | 200: la cache non è critica | 503, `cache` in `fail` |
| il processo è bloccato | non risponde → riavvio | non risponde | non risponde |

Due cose da notare:

- **la coda e lo scheduler non tolgono mai l'app dal traffico.** Se i worker sono indietro, le
  richieste all'API funzionano comunque: toglierle dal traffico renderebbe un ritardo un
  disservizio. Per questo coda e scheduler danno solo **avvisi** (`warn`), mai `fail`;
- **`/healthz` può rispondere 503 mentre `/readyz` risponde 200.** Non è una contraddizione:
  "qualcosa non va" (cache ferma) è diverso da "non posso lavorare" (database fermo).

## 2. I controlli di Remige

Remige registra da solo i controlli dei moduli che usi. Non devi scrivere niente: se c'è
`DatabaseProvider`, c'è il controllo del database, e così via.

| Controllo | C'è se... | Critico | Cosa guarda |
|---|---|---|---|
| `database` | c'è `DatabaseProvider` | sì | `SELECT 1`; avvisa se ci sono migrazioni da eseguire |
| `storage` | c'è `StorageProvider` | sì | scrive e cancella un file di prova |
| `cache` | c'è `CacheProvider` | no | salva, rilegge e cancella una chiave |
| `queue` | `QUEUE_DRIVER=database` | no, solo avvisi | job in ritardo, job bloccati a metà, job falliti |
| `scheduler` | ci sono il database e delle attività | no, solo avvisi | ogni attività è partita quando doveva, e l'ultima volta è andata bene |
| `mail` | `MAIL_DRIVER=smtp` o `failover`, e `HEALTH_MAIL=true` | no | il server SMTP risponde |

I controlli girano **tutti insieme**, ognuno nel suo thread: il totale dura quanto il più
lento, non la somma. Ognuno ha un tempo massimo (`HEALTH_TIMEOUT`, 5 secondi): uno che non
risponde in tempo conta come fallito, così un database bloccato non blocca anche la risposta.

### database

Si collega e manda `SELECT 1`, la query più semplice possibile: se torna una risposta, il
database c'è e accetta connessioni.

Poi guarda le [migrazioni](../database/migrations.md): se ce n'è qualcuna nella cartella non
ancora eseguita, l'esito è `warn`:

```text
database   warning        5 ms  answers, but 1 migration to run: remige migrate
```

È un avviso e non un fallimento: l'app forse funziona lo stesso, ma è il segno classico di un
deploy in cui `remige migrate` non è partito.

### storage

Scrive un file di prova (`.remige-health/...`), lo rilegge e lo cancella. È critico perché
di solito lo storage è un disco di questo pod (o montato su questo pod): se non si scrive, è un
problema suo, e un altro pod può lavorare al suo posto. È il caso tipico di un disco pieno.

### cache

Salva una chiave, la rilegge e la cancella. Non è critico: senza cache l'app è più lenta, non
ferma. C'è solo se hai attivato anche la cache con `CacheProvider`
([Cache](cache.md#attivarla)).

### queue

Solo con la [coda nel database](queues.md) (`QUEUE_DRIVER=database`). Guarda tre cose, e per
ognuna dà un avviso:

| Cosa | Quando avvisa | Cosa vuol dire, di solito |
|---|---|---|
| il job più vecchio **in attesa** | aspetta da più di `HEALTH_QUEUE_MAX_WAIT` secondi (300) | nessun worker è acceso, o sono troppo pochi |
| job **presi e mai finiti** | un worker l'ha preso più di `QUEUE_RETRY_AFTER` secondi fa (90) | un worker si è fermato a metà (riavviato, senza memoria, ...) |
| job **falliti** | ce n'è almeno uno in `failed_jobs` | qualcosa da guardare con `remige queue:failed` |

```text
queue      warning        4 ms  the oldest job has been waiting for 14 min (limit 5 min): are the workers running?
```

Un job "in attesa" è uno disponibile adesso e non preso da nessuno: quelli messi in coda con
un ritardo (`delay=3600`) non contano finché non arriva la loro ora.

### scheduler

Solo con il database e almeno un'[attività pianificata](scheduling.md). Lo scheduler, a ogni
giro, scrive nella sua [tabella](scheduling.md#8-cosa-ricorda-la-tabella-delle-attività) "sono
passato di qui alle 08:00". Il controllo fa il conto al contrario, attività per attività:

1. **quando doveva partire l'ultima volta?** Per un'attività delle `08:00`, alle 10:30 la
   risposta è "oggi alle 08:00";
2. **lo scheduler è passato?** Se nella tabella l'ultimo passaggio è di ieri, no: avviso;
3. **l'ultima volta è andata bene?** Se è `failed` (fallita), avviso con il messaggio dell'errore.

```text
scheduler  warning        3 ms  'nightly backup' was due at 2026-12-15 02:00 and the scheduler didn't come by: is schedule:run or schedule:work running?
```

Qualche dettaglio che evita falsi allarmi:

- c'è una tolleranza, `HEALTH_SCHEDULE_MAX_DELAY` (180 secondi): alle 08:01 non si pretende
  ancora che l'attività delle 08:00 sia registrata;
- un'attività **appena aggiunta** non avvisa: se è comparsa dopo l'ultima volta che toccava a
  lei, non poteva ancora partire;
- un'attività con `environments("production")` si controlla solo in produzione;
- un'attività che non scatta mai (`31 febbraio`) non si controlla.

**Senza database non c'è questo controllo.** Senza un posto comune dove lo scheduler scriva
"sono passato", non c'è niente di affidabile da guardare: un file sul disco di un container
non lo vede un altro container. In quel caso `remige health` semplicemente non mostra la riga
`scheduler`.

### mail

Solo se lo chiedi, con `HEALTH_MAIL=true`, e con `MAIL_DRIVER=smtp`. Si collega al server SMTP
e manda `NOOP` (il "ci sei?" del protocollo), senza inviare niente e senza fare login.

Con `MAIL_DRIVER=failover` controlla tutti i server SMTP di `MAIL_FAILOVER`: se rispondono tutti
è `ok`, se ne risponde almeno uno è `warn` (le email partono, ma dalla riserva), se non risponde
nessuno è `fail`. Il messaggio dice quale non risponde:
`backup.example.com:587 doesn't answer (...); smtp.example.com:587 answers`. Per provare un invio vero, con login, c'è
[`remige mail:test`](mail.md#controllare-linvio-remige-mailtest).

È spento di default perché molti server SMTP esterni limitano le connessioni: una sonda ogni
10 secondi da ogni pod può bastare a farti bloccare.

### Gli eventi: perché non c'è un controllo

Non c'è un controllo `events`, ed è voluto. Gli [eventi](events.md) non sono un servizio a
parte che può fermarsi:

- un listener **normale** gira nello stesso processo, durante `dispatch()`: se l'app risponde,
  gli eventi funzionano;
- un listener **in coda** (`ShouldQueue`) diventa un job: lo controlla già `queue`.

## 3. Il comando `remige health`

```text
$ remige health
database   ok             3 ms  answers (postgresql)
storage    ok             1 ms  writes and deletes
cache      ok             0 ms  stores and reads back
queue      warning        4 ms  2 jobs failed: remige queue:failed
scheduler  ok             2 ms  4 tasks on time

Status: ready, with warnings: queue
```

Ogni riga: il nome, l'esito (`ok`, `warning` per un avviso, `FAILED` per un fallimento),
quanto ci ha messo, e una frase che spiega. L'ultima riga riassume:

| Ultima riga | Vuol dire | Codice di uscita |
|---|---|---|
| `Status: all ok` | ogni controllo è `ok` | 0 |
| `Status: ready, with warnings: queue` | qualcosa da guardare, ma l'app lavora | 0 |
| `Status: ready, but not working: cache` | un controllo **non critico** è fallito | 0 |
| `Status: NOT READY, not working: database` | un controllo **critico** è fallito | 1 |

Il codice di uscita segue la stessa regola di `/readyz`: 1 solo se l'app non può lavorare.
Così `remige health` si può usare dove serve un sì o un no (uno script di deploy,
l'`HEALTHCHECK` di Docker).

| Opzione | Cosa fa |
|---|---|
| `--ready` | solo i controlli critici, come `/readyz` |
| `--only database,queue` | solo questi controlli (un nome sbagliato: elenca quelli che ci sono, ed esce con 2) |
| `--json` | il report in JSON, come `/healthz` |

```text
$ remige health --only queue --json
{
  "status": "warn",
  "checks": {
    "queue": {
      "status": "warn",
      "detail": "2 jobs failed: remige queue:failed",
      "duration_ms": 4,
      "critical": false
    }
  }
}
```

## 4. Nella tua app web: `health_app`

`health_app(app)` è una piccola app ASGI con i tre indirizzi. Si **monta** dentro la tua app
web, sotto il prefisso che preferisci. `remige new --fastapi` non lo fa per te, perché i controlli
di salute sono facoltativi: servono `HealthProvider` in `ENABLED_PROVIDERS` (vedi
[Attivarlo](#attivarlo)) e queste due righe nel `main.py`:

```python title="main.py" hl_lines="1 7"
from remige.asgi import RemigeMiddleware, health_app


def create_api(application: Application) -> FastAPI:
    api = FastAPI(title="Shop")
    api.add_middleware(RemigeMiddleware, application=application)
    api.mount("/health", health_app(application))  # (1)
    api.include_router(router)
    return api
```

1.  Da qui: `/health/livez`, `/health/readyz` e `/health/healthz`. Con Starlette è uguale:
    `Mount("/health", app=health_app(app))` nelle `routes`.

Con `DatabaseProvider`, `StorageProvider` e `HealthProvider` attivi:

```text
$ curl -i localhost:8000/health/readyz
HTTP/1.1 200 OK
content-type: application/json
cache-control: no-store

{"status": "ok", "checks": {"database": {"status": "ok", "detail": "answers (postgresql)", "duration_ms": 3, "critical": true}, "storage": {"status": "ok", "detail": "writes and deletes", "duration_ms": 1, "critical": true}}}
```

Come si comporta:

- conta solo l'**ultimo pezzo** del percorso: `/health/livez`, `/api/v1/livez` e `/livez`
  sono la stessa cosa. Puoi montarla dove vuoi;
- risponde a `GET` e `HEAD`; agli altri metodi 405;
- i controlli girano in un thread, quindi non fermano le altre richieste mentre aspettano il
  database. `/livez` risponde subito, senza thread e senza controllare niente;
- le risposte hanno `cache-control: no-store`: nessun proxy deve ricordarsi una risposta
  vecchia;
- se manca `HealthProvider`, `health_app()` si ferma subito e dice di aggiungerlo, e in quale
  file.

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Fuori dall'autenticazione</span>


Kubernetes non manda token né cookie: se la tua app chiede il login su tutti i percorsi,
lascia fuori `/health`. Montata con `api.mount(...)`, `health_app` non passa dalle
dipendenze di FastAPI dei tuoi endpoint, ma passa dai middleware che aggiungi ad `api`.

</div>
</div>

### Cosa si vede in produzione

Il report di `/healthz` dice molto: i nomi dei servizi, gli errori, a volte un indirizzo. È
utile a te, ed è utile anche a chi cerca un punto debole. Per questo:

| Dove | Cosa mostrano `/readyz` e `/healthz` |
|---|---|
| fuori dalla produzione (`APP_ENV` non è `production`) | tutto il report |
| in produzione, senza token | solo `{"status": "ok"}` (o `fail`), con lo stesso codice HTTP |
| in produzione, con `Authorization: Bearer <HEALTH_TOKEN>` | tutto il report |

Il codice HTTP (200 o 503) è sempre quello giusto: a Kubernetes basta quello. Il dettaglio
serve a te e al monitoraggio, che possono mandare il token:

```text
$ curl -H "Authorization: Bearer $HEALTH_TOKEN" https://shop.example.com/health/healthz
```

Un token si genera con `python -c "import secrets; print(secrets.token_urlsafe(32))"` e va
messo tra i segreti, come le password. Senza `HEALTH_TOKEN`, in produzione il dettaglio non si
vede mai via HTTP: resta `remige health`, dal terminale del container.

## 5. I tuoi controlli

Quello che Remige non conosce, lo controlli tu: un servizio esterno, un certificato che scade,
lo spazio su disco. Si aggiungono nel metodo `health()` di un provider, come le attività nel
metodo `schedule()`:

<!-- test: run and compare -->
```python title="example.py"
from datetime import date

from remige import Application, HealthProvider, ServiceProvider
from remige.modules.health import Health, Result


class Gateway:
    """The payment service client (fake here: it always answers)."""

    def ping(self) -> bool:
        return True


class Payments:
    """A class with check(): dependencies come in the constructor."""

    def __init__(self, gateway: Gateway) -> None:
        self.gateway = gateway

    def check(self) -> Result:
        if not self.gateway.ping():
            return Result.fail("the gateway doesn't answer")
        return Result.ok("the gateway answers")


def certificate() -> Result:
    """A function: warns when the certificate is about to expire."""
    days = (date(2027, 1, 10) - date(2026, 12, 29)).days
    if days < 30:
        return Result.warn(f"the certificate expires in {days} days")
    return Result.ok(f"expires in {days} days")


def warehouse() -> Result:
    """An exception counts as failed."""
    raise ConnectionError("connection refused")


class AppProvider(ServiceProvider):
    def register(self) -> None:
        self.app.singleton(Gateway)

    def health(self, health: Health) -> None:
        health.check("payments", Payments, critical=True, timeout=3)
        health.check("certificate", certificate)
        health.check("warehouse", warehouse)


app = Application(providers=[HealthProvider, AppProvider])
report = app.resolve(Health).run()
for check in report.checks:
    print(f"{check.name:<12} {check.status:<5} {check.detail}")
print("status:", report.status, "| ready:", report.ready)
```

```text
payments     ok    the gateway answers
certificate  warn  the certificate expires in 12 days
warehouse    fail  ConnectionError: connection refused
status: fail | ready: True
```

`warehouse` è fallito, ma l'app è pronta: `warehouse` non è critico. `/healthz` risponderebbe
503, `/readyz` 200.

### `health.check()`, parametro per parametro

```text
health.check(name, target, *, critical=False, timeout=None)
```

| Parametro | Cos'è |
|---|---|
| `name` | il nome nel report e in `remige health --only`. Due controlli con lo stesso nome: errore |
| `target` | **una classe con un metodo `check()`** (creata dal container: le dipendenze nel costruttore) **o una funzione** (le dipendenze come parametri, con il loro tipo, come nei [job](queues.md)). Può essere `async` |
| `critical` | `True` se, quando fallisce, l'app **non deve ricevere richieste**. Default `False` |
| `timeout` | secondi al massimo per questo controllo. Default: `HEALTH_TIMEOUT` (5) |

Ogni controllo gira nel suo [scope](../under-the-hood/scopes.md): un servizio `scoped` (una
connessione, per esempio) è suo e viene chiuso alla fine.

### Cosa restituire

| Il controllo... | Esito |
|---|---|
| restituisce `Result.ok("frase")` | `ok` |
| restituisce `Result.warn("frase")` | `warn`: funziona, ma qualcuno deve guardarci |
| restituisce `Result.fail("frase")` | `fail` |
| restituisce `None` (nessun `return`) | `ok` |
| solleva un'eccezione | `fail`, con il tipo e la prima riga del messaggio |
| non risponde entro `timeout` | `fail`: `no answer in 3 s` (nessuna risposta in 3 secondi) |
| restituisce altro (`True`, una stringa...) | `fail`: deve restituire un `Result` |

La frase (`detail`) la legge una persona, magari alle 3 di notte: scrivi cosa non va e, se
puoi, cosa fare. "2 jobs failed: remige queue:failed" è meglio di "failed_count=2".

### Critico o no?

È la scelta che conta di più, e la regola è stretta: **critico solo se, senza quella cosa,
questo pod non può servire nessuna richiesta, e un altro pod potrebbe**.

| Il controllo | Critico? | Perché |
|---|---|---|
| il database principale | sì | senza, quasi nessuna richiesta funziona |
| un'API esterna (pagamenti, mappe) | **no** | è la stessa per tutti i pod: se cade, cadono tutti insieme, e il bilanciatore resta senza pod pronti. Meglio un'API che risponde "pagamenti non disponibili" di una che non risponde affatto |
| un certificato che scade tra 10 giorni | no | oggi funziona: è un avviso |
| un file di configurazione locale che manca | sì | è un problema di questo pod: gli altri possono lavorare |

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">Il controllo critico che spegne tutto</span>


Se un controllo critico guarda qualcosa **condiviso da tutti i pod** e quel qualcosa si
ferma, tutti i pod diventano "non pronti" nello stesso momento. Kubernetes li toglie tutti
dal traffico e gli utenti vedono un errore del bilanciatore, invece della tua pagina
"servizio temporaneamente non disponibile". Il database è l'eccezione accettata, perché
senza database l'app non può fare quasi niente comunque.

</div>
</div>

### Tienili veloci

Kubernetes chiede `/readyz` ogni 10 secondi, da ogni pod. Un controllo deve essere una
domanda, non un lavoro: `SELECT 1`, non `SELECT count(*) FROM ordini`. Se un controllo è
costoso per natura, non renderlo critico: lo chiederà solo `/healthz`, molto più di rado.

## 6. Il worker e lo scheduler: `--health-port`

`remige queue:work` e `remige schedule:work` non hanno un'app web, quindi non hanno indirizzi
da chiedere. Con `--health-port` accendono un piccolo server HTTP, accanto al loro lavoro,
con gli stessi tre indirizzi:

```text
$ remige queue:work --health-port 8081
2026-12-14 10:00:00,101 INFO     remige.health: Health checks on :8081 (/livez, /readyz, /healthz).
2026-12-14 10:00:00,102 INFO     remige.queue: Worker started on the queues: default. Ctrl+C to stop it.
```

Per un worker, però, "essere vivo" vuol dire una cosa precisa: **il suo ciclo gira ancora**.
Un worker può avere il processo acceso ma essere bloccato, per esempio su una chiamata di rete
che non torna mai. Per accorgersene, il ciclo segna un **battito** (*heartbeat*) ogni volta
che passa, e `/livez` guarda quanto è vecchio:

| Processo | Il battito... | `/livez` risponde 503 se... |
|---|---|---|
| `queue:work` | a ogni giro: prima di prendere un job, o dopo aver aspettato a coda vuota | l'ultimo battito è più vecchio di `QUEUE_RETRY_AFTER` + 60 secondi (150) |
| `schedule:work` | ogni secondo | l'ultimo battito è più vecchio di 90 secondi |

Perché proprio `QUEUE_RETRY_AFTER` + 60? Mentre esegue un job il worker non batte: un job
lungo è normale. Ma dopo `QUEUE_RETRY_AFTER` secondi la coda considera il job abbandonato e lo
ridà a un altro worker: da lì, questo worker sta lavorando su qualcosa che non è più suo. Il
minuto in più è il margine. Se hai job che durano 10 minuti, alza `QUEUE_RETRY_AFTER` (serve
comunque, per la coda) e il limite di `/livez` segue da solo.

Gli altri due indirizzi:

- `/readyz` risponde 503 se il ciclo è fermo **o** se il processo si sta fermando (è arrivato
  `SIGTERM`). Un worker non riceve traffico, quindi per Kubernetes conta poco; è utile per
  vedere da fuori che si sta spegnendo;
- `/healthz` è il report completo, come nell'app web: database, coda, scheduler, e i tuoi.

Il server ascolta su tutte le interfacce (`0.0.0.0`), perché Kubernetes chiede dall'esterno
del container. Le regole sui dettagli in produzione (`HEALTH_TOKEN`) sono le stesse dell'app
web.

## 7. In Kubernetes (GKE), passo passo

### L'app web

```yaml title="web.yaml"
apiVersion: apps/v1
kind: Deployment
metadata:
  name: shop-web
spec:
  replicas: 3
  selector:
    matchLabels: {app: shop-web}
  template:
    metadata:
      labels: {app: shop-web}
    spec:
      terminationGracePeriodSeconds: 40
      containers:
        - name: web
          image: europe-docker.pkg.dev/my-project/app/shop:1.4.0
          command: ["uvicorn", "main:api", "--host", "0.0.0.0", "--port", "8000"]
          ports:
            - containerPort: 8000
          envFrom:
            - secretRef: {name: shop-env}
          startupProbe:                  # (1)
            httpGet: {path: /health/livez, port: 8000}
            periodSeconds: 2
            failureThreshold: 30
          livenessProbe:                 # (2)
            httpGet: {path: /health/livez, port: 8000}
            periodSeconds: 10
            timeoutSeconds: 2
            failureThreshold: 3
          readinessProbe:                # (3)
            httpGet: {path: /health/readyz, port: 8000}
            periodSeconds: 10
            timeoutSeconds: 6
            failureThreshold: 2
          lifecycle:
            preStop:                     # (4)
              exec:
                command: ["sleep", "10"]
```

1.  **startupProbe**: all'avvio, finché non risponde, Kubernetes non fa partire le altre due.
    Qui: fino a 30 tentativi ogni 2 secondi, cioè un minuto per partire. Senza, una
    `livenessProbe` impaziente potrebbe riavviare un'app solo perché è lenta ad avviarsi.
2.  **livenessProbe** su `/livez`: tre risposte mancate di fila (30 secondi) e il container
    viene riavviato. Non guarda il database, quindi un database fermo non causa riavvii.
3.  **readinessProbe** su `/readyz`: due risposte 503 di fila e il pod esce dal traffico,
    finché non torna 200. `timeoutSeconds` (6) deve essere **più lungo** di `HEALTH_TIMEOUT`
    (5), altrimenti Kubernetes smette di aspettare prima che Remige abbia finito i controlli.
4.  **preStop**: vedi sotto, "Lo spegnimento".

| Campo | Cosa vuol dire | Il valore qui |
|---|---|---|
| `periodSeconds` | ogni quanto chiede | 10 secondi |
| `timeoutSeconds` | quanto aspetta la risposta | 2 per `/livez` (non fa niente), 6 per `/readyz` |
| `failureThreshold` | quanti errori di fila prima di agire | 3 per riavviare, 2 per togliere dal traffico |

Con un **Ingress** di GKE, anche il bilanciatore di carico di Google controlla i pod per conto
suo: se il pod ha una `readinessProbe` HTTP, GKE ne ricava il percorso del suo controllo
(qui `/health/readyz`). Se il tuo Ingress usa una `BackendConfig` con un `healthCheck`, metti
lì lo stesso percorso.

### Lo spegnimento: perché serve `preStop`

Quando Kubernetes ferma un pod (un deploy, un ridimensionamento), fa **due cose insieme**:
manda `SIGTERM` al container e lo toglie dall'elenco dei pod a cui mandare traffico. "Insieme"
vuol dire che nessuna aspetta l'altra: per qualche secondo il bilanciatore e gli altri nodi
non hanno ancora saputo niente e **continuano a mandare richieste** a un pod che, ricevuto
`SIGTERM`, ha già smesso di accettarle. Quelle richieste falliscono.

<!-- test: translated -->
```text
senza preStop:
0 s    SIGTERM: uvicorn smette di accettare richieste
0-5 s  il bilanciatore non lo sa ancora e manda richieste → errori  ✗

con preStop sleep 10:
0 s    preStop: il pod dorme, e intanto continua a servire normalmente
0-5 s  il bilanciatore e i nodi tolgono il pod dall'elenco
10 s   SIGTERM: uvicorn finisce le richieste in corso ed esce; non ne arrivano più  ✓
```

La soluzione che si usa davvero su GKE è quella dello YAML: un `preStop` che **aspetta**
qualche secondo prima del `SIGTERM`. `terminationGracePeriodSeconds` (40) deve coprire
l'attesa (10) più il tempo per finire le richieste in corso. Da Kubernetes 1.30 si può
scrivere anche `preStop: {sleep: {seconds: 10}}`, senza bisogno del comando `sleep`
nell'immagine.

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">Perché `/readyz` non basta, da solo</span>


Viene spontaneo pensare: al `SIGTERM`, `/readyz` risponde 503 e Kubernetes smette di
mandare traffico. Non funziona, per due motivi: Kubernetes toglie già il pod dal traffico
al momento dello stop, senza aspettare la sonda (il problema è solo che ci mette qualche
secondo a dirlo a tutti); e uvicorn, al `SIGTERM`, smette subito di accettare richieste,
quindi non risponderebbe neanche alla sonda. Per questo Remige non prova trucchi sul
`SIGTERM` del server web: la cosa giusta sta nello YAML.

</div>
</div>

### Il worker della coda

```yaml title="worker.yaml"
apiVersion: apps/v1
kind: Deployment
metadata:
  name: shop-worker
spec:
  replicas: 2
  selector:
    matchLabels: {app: shop-worker}
  template:
    metadata:
      labels: {app: shop-worker}
    spec:
      terminationGracePeriodSeconds: 120   # più del job più lungo: finisce quello in corso
      containers:
        - name: worker
          image: europe-docker.pkg.dev/my-project/app/shop:1.4.0
          command: ["remige", "queue:work", "--health-port", "8081"]
          envFrom:
            - secretRef: {name: shop-env}
          livenessProbe:
            httpGet: {path: /livez, port: 8081}
            periodSeconds: 30
            failureThreshold: 3
```

Per un worker basta la `livenessProbe`: non riceve traffico, quindi la `readinessProbe` non
serve. La porta 8081 non va esposta in un `Service`: la chiede solo il kubelet, dentro il nodo.

### Lo scheduler

| Come lo fai girare | Sonde |
|---|---|
| un **CronJob** con `schedule:run` ogni minuto | nessuna: ogni container vive pochi secondi. Se un giro fallisce, Kubernetes lo segna nel Job; se lo scheduler smette di girare, se ne accorge il controllo `scheduler` di `/healthz` |
| un **Deployment** con `schedule:work` | una `livenessProbe`, come il worker: `["remige", "schedule:work", "--health-port", "8081"]` e `httpGet: {path: /livez, port: 8081}` |

In tutti e due i casi il controllo `scheduler` (nell'app web e in `remige health`) ti dice se
le attività sono davvero partite: è l'unico modo per accorgersi di un CronJob sospeso per
sbaglio, o di uno scheduler che non è mai stato acceso.

## 8. Con Docker e Docker Compose

Docker ha il suo controllo, `HEALTHCHECK`: un comando lanciato dentro il container a
intervalli. `remige health --ready` è fatto apposta: esce con 1 solo se l'app non è pronta.

```dockerfile title="Dockerfile"
HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
  CMD ["remige", "health", "--ready"]
```

Ogni volta `remige health` carica l'applicazione da capo: costa qualche centinaio di
millisecondi, che ogni 30 secondi va bene. Per controllare più spesso, chiedi l'indirizzo
HTTP con un programma che c'è nell'immagine (le immagini `python:*-slim` non hanno `curl`):

```yaml title="compose.yaml"
services:
  web:
    build: .
    command: uvicorn main:api --host 0.0.0.0 --port 8000
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/health/readyz', timeout=5)"]
      interval: 10s
  worker:
    build: .
    command: remige queue:work --health-port 8081
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8081/livez', timeout=5)"]
      interval: 30s
```

`urlopen` solleva un'eccezione per una risposta 503, quindi il comando esce con un errore e
Docker segna il container come `unhealthy`.

## 9. Nei test

Lo `Health` si chiede come ogni servizio. Un test che passa da tutti i controlli è un buon
test di fumo: l'app parte e i suoi servizi rispondono.

```python
from remige.modules.health import Health


def test_the_application_is_ready(app: Application) -> None:
    report = app.resolve(Health).run()
    assert report.ready, report.to_dict()
```

Per un controllo tuo, crea la classe con dipendenze finte e chiama `check()`, come per ogni
altra classe:

```python
from remige.modules.health import Result


def test_payments_warns_if_the_gateway_doesnt_answer() -> None:
    class GatewayDown:
        def ping(self) -> bool:
            return False

    assert Payments(GatewayDown()).check() == Result.fail("the gateway doesn't answer")
```

## Riferimento

### Funzioni

| Funzione | Async | Cosa fa |
|---|---|---|
| `health_app(application)` | — | da `remige.asgi`: un'app ASGI con `/livez`, `/readyz` e `/healthz`, da montare nella tua app web ([dettagli](#4-nella-tua-app-web-health_app)) |
| `Health(app, timeout=5.0)` | — | l'elenco dei controlli e chi li esegue. La crea `HealthProvider` (con `HEALTH_TIMEOUT`): la chiedi al container |
| `health_of(app)` | — | la `Health` dell'applicazione; `ConfigError` se manca `HealthProvider` |
| `health.check(name, target, *, critical=False, timeout=None)` | — | aggiunge un controllo e restituisce `health`; un nome che c'è già: `ValueError` ([dettagli](#healthcheck-parametro-per-parametro)). Non c'è una versione async: un `target` `async` si aggiunge allo stesso modo, e gira nel suo thread |
| `health.run(only=None, *, critical_only=False)` | — | esegue i controlli, tutti insieme, e restituisce un `Report`. `only`: solo questi nomi (uno che non c'è: `ValueError`); `critical_only`: solo i critici |
| `health.drain()` | — | segna che il processo si sta fermando: da lì `/readyz` risponde 503 |
| `Result.ok(detail="")` | — | funziona |
| `Result.warn(detail)` | — | funziona, ma guardaci: non toglie mai l'app dal traffico |
| `Result.fail(detail)` | — | non funziona |
| `Report.named(status)` | — | i nomi dei controlli con quell'esito, per esempio `report.named("warn")` |
| `Report.to_dict(details=True)` | — | il report come dizionario, per il JSON; con `details=False` solo `{"status": ...}` |

### Campi e proprietà

| Cosa | Cos'è |
|---|---|
| `health.checks` | i controlli registrati: `{nome: Check}` |
| `health.timeout` | il tempo massimo di default, in secondi (`HEALTH_TIMEOUT`) |
| `health.draining` | `True` dopo `drain()` |
| `report.checks` | la lista dei `CheckResult`, nell'ordine in cui i controlli sono stati aggiunti |
| `report.status` | `fail` se un controllo è fallito, `warn` se uno avvisa, altrimenti `ok` |
| `report.ready` | `True` se nessun controllo **critico** è fallito |
| `CheckResult` | `name`, `status`, `detail`, `duration_ms`, `critical` |
| `Result` | `status` (`ok`, `warn` o `fail`) e `detail` |

### Le risposte HTTP

| Percorso | 200 | 503 | Corpo |
|---|---|---|---|
| `/livez` | il processo (o il ciclo del worker) è vivo | il ciclo del worker è fermo | `{"status": "ok"}` |
| `/readyz` | nessun controllo critico fallito | un critico fallito, o processo in chiusura | il report dei soli critici (in produzione: con il token) |
| `/healthz` | nessun controllo fallito (gli avvisi vanno bene) | almeno un controllo fallito | il report completo (in produzione: con il token) |
| altro | — | — | 404 |

## Impostazioni

| Impostazione | Default | Cosa fa |
|---|---|---|
| `HEALTH_TIMEOUT` | `5` | secondi al massimo per un controllo; oltre, conta come fallito |
| `HEALTH_TOKEN` | — | in produzione, chi manda `Authorization: Bearer <token>` vede i dettagli di `/readyz` e `/healthz` |
| `HEALTH_QUEUE_MAX_WAIT` | `300` | secondi oltre i quali un job in attesa è "in ritardo" |
| `HEALTH_SCHEDULE_MAX_DELAY` | `180` | secondi di tolleranza prima di dire che un'attività dello scheduler non è partita |
| `HEALTH_MAIL` | `false` | `true` per controllare anche il server SMTP |

Un valore sbagliato (`HEALTH_TIMEOUT=x`, `HEALTH_MAIL=forse`) ferma l'avvio con un messaggio
chiaro, come le impostazioni degli altri moduli, anche se il controllo che lo usa non c'è.

## Comandi

| Comando | Cosa fa |
|---|---|
| `remige health [--ready] [--only NAMES] [--json]` | esegue i controlli; esce con 1 se un controllo critico fallisce |
| `remige queue:work --health-port PORT` | il worker, con `/livez`, `/readyz` e `/healthz` su quella porta |
| `remige schedule:work --health-port PORT` | lo scheduler, con gli stessi indirizzi |

## Cosa non c'è

- **Uno storico.** I controlli dicono come stanno le cose adesso. Per i grafici nel tempo
  serve il tuo sistema di monitoraggio, che chiede `/healthz` e se lo ricorda.
- **Metriche** (Prometheus, OpenTelemetry). La salute è un sì o un no con una spiegazione; i
  numeri (richieste al secondo, durata dei job) sono un altro lavoro.
- **Il controllo dello scheduler senza database.** Senza un posto comune a tutti i container
  dove lo scheduler scriva "sono passato", non c'è niente di affidabile da guardare.
