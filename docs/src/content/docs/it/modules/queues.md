---
title: "Code e job"
---

Certi lavori sono lenti: mandare una mail con un server SMTP, generare un PDF, chiamare l'API
di un'altra azienda, ridimensionare una foto. Se avvengono durante una richiesta l'utente
aspetta, e se l'altro server non risponde la richiesta fallisce.

Una **coda** porta quel lavoro **fuori dalla richiesta**: la richiesta scrive "c'è da fare
questo" e risponde subito; un processo a parte, il **worker**, prende il lavoro e lo esegue,
riprovando se qualcosa va storto.

```python
queue.push(SendInvoice(order_id=7))   # un millisecondo: la fattura parte in background
```

## Attivarlo

Il modulo è **spento** finché non aggiungi `QueueProvider` ai provider dell'applicazione. In un
progetto creato con `remige new` la lista è `ENABLED_PROVIDERS`, in `bootstrap/app.py`:

```python title="bootstrap/app.py"
from providers.app_provider import AppProvider
from remige import Application, QueueProvider

ENABLED_PROVIDERS = [
    QueueProvider,
    AppProvider,
]

app = Application(providers=ENABLED_PROVIDERS)
```

Con `QueueProvider` puoi chiedere `Queue`, scelta da `QUEUE_DRIVER` (`sync` di default: i
job partono subito, senza worker), e `remige` ha `queue:work`, `queue:table`, `queue:failed`,
`queue:retry`, `queue:forget`, `queue:flush` e `make:job`. Con `QUEUE_DRIVER=database` serve
anche `DatabaseProvider`: senza, l'avvio si ferma e lo dice.

## Funzioni

| Funzione | Async | Cosa fa |
|---|---|---|
| `push(job, *, delay=0, queue=None)` | `push_async` | mette `job` in coda: `delay` in secondi (o un `timedelta`), `queue` il nome della coda. Dentro una transazione, solo dopo il commit. `push_async` serve con `QUEUE_DRIVER=sync` e un job con `async def handle` ([dettagli](#2-mettere-in-coda-un-job)) |
| `Job.failed(error)` | — | da sovrascrivere: chiamato una volta, dopo l'ultimo tentativo, con l'ultima eccezione. Può essere `async def` |
| `Job.should_retry(error)` | — | da sovrascrivere: `False` e il job fallisce subito, senza i tentativi rimasti. Di default `True` |
| `FakeQueue(default_queue="default")` | — | per i test: registra i job nella lista `pushed` (job, coda e ritardo) invece di eseguirli |
| `FakeQueue.jobs(job_class)` | — | i job registrati di quella classe, per guardarli |
| `FakeQueue.assert_pushed(job_class, where=None, *, queue=None)` | — | controlla che ne sia andato in coda almeno uno (con `where`, uno per cui restituisce `True`; con `queue`, su quella coda) |
| `FakeQueue.assert_pushed_times(job_class, times)` | — | controlla che ne siano andati in coda esattamente `times` |
| `FakeQueue.assert_not_pushed(job_class)` | — | controlla che non ne sia andato in coda nessuno |
| `FakeQueue.assert_nothing_pushed()` | — | controlla che non sia andato in coda nessun job |

## Le parole, spiegate semplici

| Parola | Cos'è |
|---|---|
| **job** ("lavoro") | un lavoro da fare più tardi: una dataclass con i **dati** (i campi) e il **codice** (`handle()`) |
| **coda** (*queue*) | l'elenco dei job in attesa. Possono essercene più d'una, con un nome: `default`, `emails`, `reports`... |
| **push** ("spingere") | mettere un job in coda: `queue.push(job)` |
| **worker** ("lavoratore") | il processo che prende i job dalla coda, uno alla volta, e li esegue: `remige queue:work` |
| **driver** | dove sta la coda: `sync` (niente coda, il job parte subito) o `database` (una tabella) |
| **job fallito** | un job che ha esaurito i tentativi: viene messo da parte, per guardarlo e riprovarlo |

Un paragone di tutti i giorni: un ristorante. Il cameriere (la richiesta) prende l'ordinazione
e lascia il foglietto in cucina (**push**); i foglietti aspettano in fila (la **coda**); il
cuoco (il **worker**) li prepara uno dopo l'altro. Il cameriere non resta ai fornelli: torna ai
tavoli.

## Un esempio completo

Con `QUEUE_DRIVER=sync` (il default) non c'è nessun worker da avviare: il job parte subito,
**ma esattamente come lo eseguirebbe il worker**, in uno scope suo e dopo essere passato per il
formato della coda. È l'impostazione per lo sviluppo, e permette di scrivere il codice adesso e
passare a una coda nel database senza riscrivere i job o i listener.

L'esempio mette in coda un job e lancia un [evento](events.md) il cui listener ha
`queued = True`: finiscono in coda tutti e due. Copialo in `app.py` e lancialo con
`python app.py`.

<!-- test: run and compare -->
```python title="app.py"
from dataclasses import dataclass

from remige import Application, Config, EventsProvider, QueueProvider, ServiceProvider
from remige.modules.events import Events
from remige.modules.queue import Job, Queue


class Mailer:  # (1)
    def send(self, to: str, text: str) -> None:
        print(f"  [email to {to}] {text}")


@dataclass
class SendInvoice(Job):  # (2)
    order_id: int
    email: str

    tries = 3  # (3)
    backoff = [10, 60]

    def handle(self, mailer: Mailer) -> None:  # (4)
        mailer.send(self.email, f"here is the invoice for order {self.order_id}")


@dataclass(frozen=True)
class UserRegistered:
    email: str


class SendWelcome:
    queued = True  # (5)

    def __init__(self, mailer: Mailer) -> None:
        self.mailer = mailer

    def handle(self, event: UserRegistered) -> None:
        self.mailer.send(event.email, "welcome!")


class AppProvider(ServiceProvider):
    listen = {UserRegistered: [SendWelcome]}

    def register(self) -> None:
        self.app.singleton(Mailer)


app = Application(
    providers=[EventsProvider, QueueProvider, AppProvider],
    config=Config({"QUEUE_DRIVER": "sync"}),  # (6)
)

with app.scope():
    queue = app.resolve(Queue)
    print("push the job:")
    queue.push(SendInvoice(order_id=7, email="ada@example.com"))
    print("dispatch the event:")
    app.resolve(Events).dispatch(UserRegistered("bob@example.com"))
    print("done")
```

1.  Un finto servizio di posta, così l'esempio stampa invece di spedire.
2.  Un **job**: una `@dataclass` che eredita da `Job`. I suoi campi sono i dati salvati in
    coda.
3.  Gli attributi di classe **senza annotazione di tipo** sono opzioni, non dati: qui, fino a 3
    tentativi, aspettando 10 s e poi 60 s tra uno e l'altro. (`sync` esegue il job una volta
    sola: i tentativi sono compito del worker.)
4.  Le dipendenze sono **parametri di `handle()`**, con il loro tipo: il worker le risolve
    quando esegue il job, come il container fa con i costruttori.
5.  Un listener che gira in coda: vedi [Eventi](events.md#6-in-background-queued).
6.  In un progetto vero è `QUEUE_DRIVER=sync` nel `.env`; `sync` è anche il default.

```text
push the job:
  [email to ada@example.com] here is the invoice for order 7
dispatch the event:
  [email to bob@example.com] welcome!
done
```

- Dopo `push the job:`, `queue.push(...)` fa passare `SendInvoice` nel formato della coda
  e lo esegue subito in uno scope dedicato. La riga con la fattura appare prima che
  `queue.push` ritorni.
- Dopo `dispatch the event:`, `Events.dispatch(...)` vede `queued = True` su `SendWelcome`
  e avvolge il listener in un job. La coda sincrona esegue quel job prima che `dispatch` ritorni.
- Quando lo script stampa `done`, entrambi i job sono già terminati. Non resta lavoro per
  un altro processo.

Con la [coda nel database](#in-produzione-la-coda-nel-database) il tuo script stampa solo
`push the job:`, `dispatch the event:` e `done`: le due email le manda più tardi
`remige queue:work`, in un altro processo, e le loro righe compaiono nel suo terminale.

Questo esempio, così com'è, non può mostrarlo, per due motivi:

- imposta `sync` nel codice (`Config(...)`) e non registra `DatabaseProvider`, quindi
  cambiare solo il `.env` non cambia niente;
- il worker deve importare il job, l'evento e il listener, e non può importarli dallo script
  lanciato con `python app.py` (`__main__`). Remige ti ferma già al `push`:

```text
PayloadError: job: SendInvoice is defined in the running script (__main__): another process (the
worker, another pod) couldn't import it. Move it to a module, e.g. app/.
```

In un progetto stanno in un modulo, per esempio `app/jobs.py`: la prossima sezione mostra come.

## In produzione: la coda nel database

Con `QUEUE_DRIVER=database` i job vengono salvati in una tabella e li esegue un worker. Serve
il modulo database (`DatabaseProvider`) e quattro passi, da fare una volta sola:

```text
$ remige queue:table                       # 1. la migrazione delle tabelle jobs e failed_jobs
Created: database/migrations/2026_12_11_172901_create_jobs_table.py
Next: remige migrate
$ remige migrate                           # 2. crea le tabelle
Migrated: 2026_12_11_172901_create_jobs_table
$ echo "QUEUE_DRIVER=database" >> .env     # 3. accende la coda vera
$ remige queue:work                        # 4. avvia il worker (e lo lascia acceso)
2026-12-11 17:29:01,204 INFO     remige.queue: Worker started on the queues: default. Ctrl+C to stop it.
```

Da qui in poi `push` scrive una riga in `jobs` e torna. Il worker, in un altro terminale (o in
un altro container), esegue i job e li scrive nel log, nel logger `remige.queue`:

```text
2026-12-11 17:29:11,018 DEBUG    remige.queue: Job SendInvoice: running
2026-12-11 17:29:11,034 INFO     remige.queue: Job SendInvoice: done in 16 ms
2026-12-11 17:29:11,035 DEBUG    remige.queue: Job SendInvoice: running
2026-12-11 17:29:11,035 WARNING  remige.queue: Job SendInvoice: failed (attempt 1 of 3, 0 ms), retrying in 30 s: SMTP timeout
2026-12-11 17:29:11,036 DEBUG    remige.queue: Job SendWelcomeEmail (UserRegistered): running
2026-12-11 17:29:11,045 INFO     remige.queue: Job SendWelcomeEmail (UserRegistered): done in 9 ms
```

Ogni job è una riga `DEBUG` quando parte, una `INFO` quando è fatto, un `WARNING` se fallisce
e verrà riprovato, un `ERROR` se fallisce all'ultimo tentativo, con il traceback. In produzione
il livello è `INFO` ([Log](logging.md#impostazioni)): vedi l'avvio, i job fatti, i problemi e
l'arresto, senza le righe "in corso".

Una volta configurata la coda nel database, il job, il listener e le chiamate alla coda non cambiano.

### I job sono firmati: `APP_KEY`

Una riga di `jobs` nomina una classe (`app.jobs:SendInvoice`) e i suoi campi, e il worker
importa quella classe e la esegue. Chi riesce a scrivere nella tabella (un utente del database
condiviso con un altro programma, un vecchio backup rimesso, una SQL injection da qualche altra
parte) potrebbe far importare al worker un modulo ed eseguire una classe a sua scelta.

Per questo `push` **firma** ogni job con `APP_KEY`. Questa è la riga di `SendInvoice(order_id=7)`:

```text
v1.udDynVuuAnACp_zTfCrfuMqILcQ-cnRSDljJ3qMLeRM.{"__remige__":"dataclass","class":"app.jobs:SendInvoice","fields":{"order_id":7}}
```

- `v1.` e il codice fino al punto successivo sono la **firma**: è calcolata dal JSON e da
  `APP_KEY`. Senza la chiave nessuno può calcolarla, e cambiare anche un solo carattere del
  JSON la rende sbagliata.
- Dopo, il JSON resta leggibile: puoi continuare a guardare la tabella. Firmato non vuol dire
  cifrato, quindi non mettere segreti nei campi di un job.

Il worker controlla la firma **prima di leggere qualunque cosa**. Un job non firmato, o
cambiato dopo essere stato messo in coda, non viene mai letto (nessun modulo viene importato):
il worker scrive un `ERROR` e lo sposta tra i [job falliti](#6-job-falliti).

```text
2026-12-11 17:29:21,512 ERROR    remige.queue: Job #12: unreadable: the job's signature doesn't match: it was changed after it was queued, or signed with a key that is no longer in APP_KEY or APP_PREVIOUS_KEYS.
```

Anche con una firma valida, il worker controlla altre due cose:

- la classe deve essere un `Job`: un testo firmato che nomina un'altra classe non viene mai
  costruito;
- un [listener in coda](events.md#6-in-background-queued) viene eseguito solo se è ancora un
  listener di quell'evento in `listen`.

Cosa vuol dire per te:

- **`APP_KEY` è obbligatoria** con `QUEUE_DRIVER=database`. `remige new` l'ha già scritta nel
  `.env`; senza, l'applicazione si ferma all'avvio:

  ```text
  ConfigError: QUEUE_DRIVER=database signs the jobs it saves with APP_KEY. APP_KEY is missing, the key for signing and encrypting: create it with remige key:generate (or set it in the environment variables).
  ```

- **Ogni processo usa la stessa `APP_KEY`**: l'API che mette in coda i job, il worker che li
  esegue, lo scheduler, ogni pod. Con una chiave diversa il worker rifiuta i job.
- **Cambiare la chiave** con [`remige key:generate --rotate`](security.md#6-cambiare-la-chiave)
  non rompe niente: la vecchia chiave va in `APP_PREVIOUS_KEYS` e i job già in coda vengono
  ancora eseguiti. Toglila da lì quando la coda non contiene più job messi prima del cambio.

<div class="callout warning" role="note">

**Aggiornare da una versione precedente alla 0.1.0b1.** I job messi in coda da una versione
precedente non sono firmati: dopo l'aggiornamento finirebbero tra i falliti con "the job isn't
signed". Prima di aggiornare, svuota la coda: ferma ciò che mette in coda nuovi job, lascia
finire il worker con `remige queue:work --stop-when-empty`, e riprova (`remige queue:retry`) i
job falliti che vuoi ancora. Poi aggiorna.

</div>

## 1. Scrivere un job

`remige make:job` crea il file in `app/jobs/` (impostazione `JOBS_PATH`):

```text
$ remige make:job SendInvoice
Created: app/jobs/send_invoice.py
```

Un job è una **dataclass** che eredita da `Job`, con un metodo `handle()`:

```python title="app/jobs/send_invoice.py"
from dataclasses import dataclass

from remige.modules.database import Connection
from remige.modules.mail import Mailer, Message
from remige.modules.queue import Job


@dataclass
class SendInvoice(Job):
    order_id: int                      # (1)
    copy_to_accounting: bool = False

    tries = 3                          # (2)
    backoff = 60

    def handle(self, db: Connection, mailer: Mailer) -> None:  # (3)
        order = db.table("orders").find(self.order_id)
        if order is None:
            return                     # l'ordine è stato cancellato nel frattempo: niente da fare
        mailer.send(Message(to=order["email"], subject="Your invoice", text="..."))
```

1.  **Dati**: campi annotati, salvati in coda. Vanno bene anche campi con un valore di default.
2.  **Opzioni**: attributi di classe senza annotazione (non vengono salvati, sono della
    classe). Vedi [Tentativi](#4-tentativi-attese-e-failed).
3.  **Dipendenze**: parametri di `handle()`, risolti in uno scope aperto per il job. La
    `Connection` è nuova, e viene chiusa alla fine.

Regole per `handle()`:

- ogni parametro vuole un tipo (il worker lo usa per trovare il servizio); un parametro con un
  valore di default viene passato solo se il suo tipo è registrato nel container;
- può essere `async def handle(...)`: il worker lo attende;
- per far fallire il job, solleva un'eccezione: il worker la registra e decide se riprovare.

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Scrivi job che possono girare due volte</span>


La coda promette che ogni job gira **almeno una volta**, non esattamente una: se il worker si
ferma a metà (un deploy, un crash), o il job dura più di
[`QUEUE_RETRY_AFTER`](#5-il-worker-queuework), il job viene rieseguito. Scrivi `handle()` in
modo che una seconda esecuzione non faccia danni: controlla prima di agire ("questa fattura è
già partita?"), usa `INSERT ... ON CONFLICT`, e così via.

</div>
</div>

## 2. Mettere in coda un job

Chiedi `Queue` nel costruttore:

```python title="app/services/checkout.py"
from datetime import timedelta

from remige.modules.queue import Queue


class Checkout:
    def __init__(self, db: Connection, queue: Queue) -> None:
        self.db = db
        self.queue = queue

    @transactional(Connection)
    def pay(self, order_id: int) -> None:
        self.db.table("orders").where("id", order_id).update({"status": "paid"})
        self.queue.push(SendInvoice(order_id=order_id))                         # appena possibile
        self.queue.push(AskForReview(order_id=order_id), delay=timedelta(days=3)) # tra 3 giorni
        self.queue.push(UpdateReports(month="2026-12"), queue="reports")       # su un'altra coda
```

| Argomento | Cosa fa |
|---|---|
| `job` | il job, un'istanza della dataclass |
| `delay=` | secondi (o un `timedelta`) prima che il job possa partire; `sync` lo ignora |
| `queue=` | il nome della coda; senza, l'attributo `queue` del job, o `QUEUE_NAME` (`default`) |

**Dentro una transazione il job va in coda dopo il commit.** Nell'esempio sopra, se `pay()`
finisce con un rollback, nessuna fattura va in coda: il worker non troverebbe l'ordine pagato.
Fuori da una transazione va in coda subito.

Nel codice `async` c'è `await queue.push_async(...)`, con gli stessi argomenti. Serve con
`QUEUE_DRIVER=sync` e un job con `async def handle` (un `push` normale solleverebbe
`AsyncResourceError`, che te lo dice); con il driver `database` vanno bene tutti e due.

## 3. Cosa si può mettere in un job

I campi del job vengono salvati in coda come **JSON** (Remige non usa `pickle`: una coda non
esegue mai codice trovato in una tabella). `push` li controlla subito, così un errore si vede
dove fai il push, non nel worker.

| Ammessi | Esempi |
|---|---|
| `None`, `bool`, `int`, `float`, `str` | `42`, `"ada@example.com"` |
| `list`, `tuple`, `dict` con chiavi `str` | `[1, 2, 3]`, `{"lang": "en"}` |
| `datetime`, `date`, `time`, `timedelta` | `date(2026, 12, 1)` |
| `Decimal`, `UUID`, `bytes` | `Decimal("19.90")` |
| un `Enum` | `Status.PAID` |
| un'altra dataclass, con questi tipi | `Address(city="Turin", zip="10100")` |

| Non ammessi | Perché |
|---|---|
| connessioni, file, socket, `Mailer` e altri servizi | hanno senso solo nel processo che li ha creati: chiedili in `handle()` |
| funzioni, lambda | sono codice, non dati |
| classi definite dentro una funzione | il worker non può importarle |

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Passa gli id, non le righe</span>


`SendInvoice(order_id=7)`, non `SendInvoice(order=order_dict)`. Il job legge l'ordine
quando parte, quindi vede i dati **come sono allora**, non com'erano un minuto (o tre
giorni) prima.

</div>
</div>

La classe del job dev'essere in un modulo che il worker può importare
(`app/jobs/send_invoice.py`), non in `__main__` né dentro una funzione: il worker è un altro
processo, e ritrova la classe per nome. (`sync` e il finto dei test girano nello stesso
processo, quindi accettano anche classi dello script che stai lanciando, come l'esempio in cima
alla pagina.)

## 4. Tentativi, attese e `failed()`

| Attributo | Default | Cosa fa |
|---|---|---|
| `tries` | `1` | quante volte eseguire il job prima di darlo per fallito |
| `backoff` | `0` | i secondi di attesa prima di riprovare; una lista per tentativo: `[10, 60, 300]` (l'ultimo valore vale per i successivi) |
| `queue` | `QUEUE_NAME` | la coda in cui va il job |

```python title="app/jobs/call_partner_api.py"
@dataclass
class CallPartnerApi(Job):
    order_id: int

    tries = 5
    backoff = [10, 60, 300]   # 10 s, 1 min, poi 5 min tra gli altri
    queue = "partners"

    def handle(self, client: PartnerClient) -> None:
        client.notify(self.order_id)          # un'eccezione = un tentativo fallito

    def failed(self, error: BaseException) -> None:
        print(f"order {self.order_id}: the partner never answered ({error})")
```

`failed(error)` viene chiamato **una volta**, dopo l'ultimo tentativo, con l'ultima eccezione:
il posto per avvisare qualcuno, o segnare l'ordine. Può essere `async def`. Il job finisce poi
tra i [job falliti](#6-job-falliti).

**Non tutti gli errori meritano un altro tentativo.** Un server che non risponde può tornare tra
un minuto; un dato sbagliato sarà sbagliato anche tra un'ora. `should_retry(error)` lo decide:
se restituisce `False` il job non viene riprovato, anche se ha ancora tentativi, e va subito a
`failed()` e tra i job falliti. Di default restituisce sempre `True`.

```python title="app/jobs/call_partner_api.py"
@dataclass
class CallPartnerApi(Job):
    order_id: int

    tries = 5
    backoff = [10, 60, 300]

    def handle(self, client: PartnerClient) -> None:
        client.notify(self.order_id)

    def should_retry(self, error: BaseException) -> bool:
        # 4xx: la richiesta è sbagliata, riprovare non serve; rete e 5xx: forse tra poco va
        return not (isinstance(error, PartnerError) and 400 <= error.status < 500)
```

Il job delle email in coda (`SendMail`, di `mailer.queue()`) lo usa così: riprova un server giù,
non un indirizzo inesistente (vedi [Mail](mail.md#gli-errori)).

## 5. Il worker: `queue:work`

```text
remige queue:work [--queue QUEUES] [--sleep SECONDS] [--once] [--stop-when-empty]
                  [--max-jobs N] [--max-time SECONDS] [--health-port PORT]
```

| Opzione | Cosa fa |
|---|---|
| `--queue emails,default` | le code da servire, **in ordine di priorità**: un job in `emails` passa sempre prima di uno in `default` (default: `QUEUE_NAME`) |
| `--sleep 3` | i secondi di attesa a coda vuota, prima di guardare di nuovo |
| `--once` | esegue un job ed esce |
| `--stop-when-empty` | esce quando non c'è più niente da fare (comodo negli script e in CI) |
| `--max-jobs 1000` | esce dopo questo numero di job |
| `--max-time 3600` | esce dopo questi secondi |
| `--health-port 8081` | risponde a `/livez`, `/readyz` e `/healthz` su questa porta, per le sonde di Kubernetes ([dettagli](health.md#6-il-worker-e-lo-scheduler---health-port)) |

Il worker esegue i job **uno alla volta**, ognuno in uno scope suo (la sua connessione, i suoi
servizi `scoped`), come se fosse una richiesta. L'eccezione di un job non ferma il worker:
viene registrata e il worker passa al successivo. Lo stesso vale per un job che chiude il
processo (`sys.exit()`, anche in un modulo che importa) o viene annullato
(`asyncio.CancelledError`): per il worker è un errore come gli altri, con i suoi tentativi.

**Fermarlo con garbo.** Con `Ctrl+C` o `SIGTERM` (quello che mandano Docker, Kubernetes e
systemd) il worker **finisce il job in corso**, poi esce:

```text
^C
2026-12-11 18:02:40,512 INFO     remige.queue: Stop requested: finishing the current job.
2026-12-11 18:02:40,530 INFO     remige.queue: Worker stopped: 12 jobs run.
```

**Nel log in JSON.** Con [`LOG_FORMAT=json`](logging.md#il-formato-testo-o-json) ogni riga
del worker porta anche i suoi campi: `event.name` (`remige.job.done`, `remige.job.retry`,
`remige.job.failed`, ...), il nome del job, il suo numero, la coda, il tentativo e la durata
in millisecondi.

```json
{"severity_text": "INFO", "body": "Job SendInvoice: done in 16 ms",
 "attributes": {..., "event.name": "remige.job.done", "remige.job.name": "SendInvoice",
   "remige.job.id": 42, "remige.job.queue": "default", "remige.job.attempt": 1,
   "remige.job.duration_ms": 16}}
```

Così in Grafana o Datadog trovi "i job `SendInvoice` falliti oggi" o "il tempo medio di ogni
job" senza leggere il testo. Tutti i campi sono nella [tabella del log](logging.md#i-campi-di-remige).

Un job si porta dietro il [`trace_id`](logging.md#seguire-un-lavoro-trace_id-e-span_id) di chi
l'ha messo in coda: filtrando per quel codice vedi la richiesta e il suo job insieme, anche se
girano in processi diversi. Ogni tentativo ha il suo `span_id`.

**Più worker.** Per fare più lavoro insieme, avvia più worker (più processi, o più repliche).
Con PostgreSQL ogni job va a un worker solo (`FOR UPDATE SKIP LOCKED`). Con SQLite, che scrive
una cosa alla volta, un worker è il numero giusto.

**`QUEUE_RETRY_AFTER`** (default 90 secondi). Se un worker muore a metà di un job (la macchina
si spegne, il processo viene ucciso), il job resta "preso". Dopo `QUEUE_RETRY_AFTER` secondi
torna disponibile, e lo esegue un altro worker. Impostalo **più lungo del tuo job più lento**,
altrimenti un job ancora in corso verrebbe avviato una seconda volta. L'ora è quella
dell'orologio di ogni worker: con worker su più server, tieni gli orologi sincronizzati (NTP,
già attivo su quasi tutte le macchine e i cluster Kubernetes).

Se succede lo stesso, i due worker non si pestano i piedi: ogni volta che un worker prende un
job riceve una prenotazione sua, e quando il primo finisce in ritardo la sua prenotazione non
vale più. Non cancella il job, non lo rimette in coda e non lo sposta tra i job falliti (tocca
al secondo worker, il cui tentativo può ancora riuscire), e non chiama `failed()`. Scrive un
avviso, così sai che `QUEUE_RETRY_AFTER` è troppo corto:

```text
WARNING  remige.queue: Job SendInvoice: it took longer than QUEUE_RETRY_AFTER (90 s) and another worker took it again: this worker leaves the job to that one, so it may run twice. Set QUEUE_RETRY_AFTER longer than the slowest job.
```

Un job che fa morire il worker ogni volta (riempie la memoria, manda in crash Python)
tornerebbe all'infinito. Non succede: ogni volta che un worker prende un job conta come un
tentativo, anche se non finisce. Quando un worker lo riprende senza più tentativi, il job
finisce tra i [job falliti](#6-job-falliti) senza essere eseguito, e viene chiamato `failed()`:

```text
ERROR    remige.queue: Job SendInvoice: failed for good: attempt 3 of 3 never finished: the worker stopped in the middle (it was killed or ran out of memory) or the job took longer than QUEUE_RETRY_AFTER. It isn't tried again.
```

## 6. Job falliti

Un job che ha esaurito i tentativi finisce nella tabella `failed_jobs`, con l'errore. Non si
perde niente:

```text
$ remige queue:failed
#1     2026-12-11 17:29:17  default    SendInvoice
       ConnectionError: the invoicing service is not answering

1 failed job. To retry them: remige queue:retry <id> (or: all)
```

| Comando | Cosa fa |
|---|---|
| `remige queue:failed` | elenca i job falliti, con l'errore |
| `remige queue:retry 1 4 7` | rimette in coda quei job (con i tentativi da capo) |
| `remige queue:retry all` | li rimette in coda tutti |
| `remige queue:forget 1` | elimina un job fallito |
| `remige queue:flush` | elimina tutti i job falliti |

La sequenza tipica: il servizio di un partner è giù per un'ora, i job falliscono; quando torna,
`remige queue:retry all`.

Questi comandi, come `queue:work`, vogliono `QUEUE_DRIVER=database`; con `sync` lo dicono ed
escono con codice 1.

## 7. `sync` o `database`?

| | `sync` | `database` |
|---|---|---|
| dove gira il job | subito, nel processo che lo mette in coda | nel worker, in un altro processo |
| chi aspetta | chi chiama `push` | nessuno |
| `delay` | ignorato | rispettato |
| `tries`, `backoff`, `failed()` | no: un errore arriva a chi chiama `push` | sì |
| cosa serve | niente | le tabelle (`queue:table`, `migrate`) e `remige queue:work` acceso |
| quando usarlo | sviluppo, piccoli script | produzione |

Anche con `sync` il job passa da JSON e ritorno: un campo che non si può salvare dà errore già
in sviluppo, non il giorno in cui passi a `database`.

## 8. Il worker in produzione

Il worker è un processo che resta acceso, come il server web: deve partire con il sistema,
essere riavviato se si ferma, ed essere **riavviato dopo ogni deploy** (carica il tuo codice una
volta sola, all'avvio).

<div class="tabset">
<div class="tablist" role="tablist">
<button role="tab" id="tg1-t0" aria-selected="true" aria-controls="tg1-p0">Docker Compose</button>
<button role="tab" id="tg1-t1" aria-selected="false" aria-controls="tg1-p1" tabindex="-1">Kubernetes</button>
<button role="tab" id="tg1-t2" aria-selected="false" aria-controls="tg1-p2" tabindex="-1">systemd</button>
</div>
<div role="tabpanel" id="tg1-p0" aria-labelledby="tg1-t0">


```yaml title="compose.yaml"
services:
  web:
    build: .
    command: uvicorn main:api --host 0.0.0.0 --port 8000
    env_file: .env
  worker:
    build: .                                   # la stessa immagine del server web
    command: remige queue:work --queue emails,default
    env_file: .env
    restart: unless-stopped
    stop_grace_period: 2m                      # il tempo per finire il job in corso
```

</div>
<div role="tabpanel" id="tg1-p1" aria-labelledby="tg1-t1" hidden>


```yaml title="worker.yaml"
apiVersion: apps/v1
kind: Deployment
metadata:
  name: worker
spec:
  replicas: 2                                  # con PostgreSQL
  selector:
    matchLabels: {app: worker}
  template:
    metadata:
      labels: {app: worker}
    spec:
      terminationGracePeriodSeconds: 120       # il tempo per finire il job in corso
      containers:
        - name: worker
          image: registry.example.com/my-project:1.4.0
          command: ["remige", "queue:work", "--max-time", "3600", "--health-port", "8081"]
          envFrom:
            - secretRef: {name: my-project-env}
          livenessProbe:                         # il ciclo gira ancora?
            httpGet: {path: /livez, port: 8081}
            periodSeconds: 30
```

</div>
<div role="tabpanel" id="tg1-p2" aria-labelledby="tg1-t2" hidden>


```ini title="/etc/systemd/system/my-project-worker.service"
[Unit]
Description=my-project queue worker
After=network.target postgresql.service

[Service]
WorkingDirectory=/srv/my-project
EnvironmentFile=/srv/my-project/.env
ExecStart=/srv/my-project/.venv/bin/remige queue:work
Restart=always
TimeoutStopSec=120

[Install]
WantedBy=multi-user.target
```

</div>
</div>

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">`--max-jobs` e `--max-time`</span>


Con un supervisore che riavvia il worker (tutti e tre quelli sopra lo fanno),
`--max-time 3600` o `--max-jobs 1000` fanno uscire il worker ogni tanto e ripartire
pulito: una difesa semplice contro le piccole perdite di memoria delle librerie.

</div>
</div>

Il periodo di grazia (`stop_grace_period`, `terminationGracePeriodSeconds`, `TimeoutStopSec`)
dovrebbe essere più lungo del tuo job più lento, come `QUEUE_RETRY_AFTER`: è il tempo che il
worker ha per finire quello che sta facendo prima di essere ucciso.

## 9. Nei test: `FakeQueue`

`FakeQueue` registra i job invece di eseguirli: il test controlla che sia andato in coda il
job giusto, con i dati giusti.

```python
from remige.modules.queue import FakeQueue, Queue


def test_payment_queues_the_invoice(app: Application) -> None:
    queue = FakeQueue()
    with app.override(Queue, queue), app.scope():
        app.resolve(Checkout).pay(order_id=7)

    queue.assert_pushed(SendInvoice)
    queue.assert_pushed(SendInvoice, lambda job: job.order_id == 7)
    queue.assert_pushed(UpdateReports, queue="reports")
    queue.assert_pushed_times(SendInvoice, 1)
    queue.assert_not_pushed(RefundOrder)
    assert queue.jobs(SendInvoice)[0].order_id == 7
```

I controlli sono nella [tabella delle funzioni](#funzioni).

Come la coda vera, `FakeQueue` rispetta le transazioni (rollback, nessun job) e controlla che i
dati si possano salvare.

Il job in sé si testa chiamando `handle()` con dipendenze finte:

```python
def test_send_invoice(db: Connection) -> None:
    db.table("orders").insert({"id": 7, "email": "ada@example.com"})
    mailer = FakeMailer()
    SendInvoice(order_id=7).handle(db, mailer)
    assert mailer.sent_to("ada@example.com")
```

## Impostazioni

| Impostazione | Default | Cosa fa |
|---|---|---|
| `QUEUE_DRIVER` | `sync` | `sync` (esegue subito) o `database` (una tabella e un worker) |
| `APP_KEY` | nessuno | obbligatoria con `database`: [firma i job](#i-job-sono-firmati-app_key); ogni processo deve avere la stessa |
| `QUEUE_NAME` | `default` | la coda dei job che non ne indicano una, e quella servita da `queue:work` |
| `QUEUE_TABLE` | `jobs` | la tabella dei job |
| `QUEUE_FAILED_TABLE` | `failed_jobs` | la tabella dei job falliti |
| `QUEUE_RETRY_AFTER` | `90` | i secondi dopo i quali un job preso da un worker che non l'ha finito torna disponibile |
| `JOBS_PATH` | `app/jobs` | la cartella di `make:job` |

## Comandi

| Comando | Cosa fa |
|---|---|
| `remige make:job NAME [--path FOLDER]` | crea un job in `JOBS_PATH` |
| `remige queue:table [--path FOLDER]` | crea la migrazione delle tabelle `jobs` e `failed_jobs` |
| `remige queue:work [opzioni]` | avvia il worker ([opzioni](#5-il-worker-queuework)) |
| `remige queue:failed` | elenca i job falliti |
| `remige queue:retry ID... \| all` | rimette in coda i job falliti |
| `remige queue:forget ID` | elimina un job fallito |
| `remige queue:flush` | elimina tutti i job falliti |
