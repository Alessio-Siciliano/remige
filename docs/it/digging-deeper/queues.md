# Code e job

Certi lavori sono lenti: mandare una mail con un server SMTP, generare un PDF, chiamare l'API
di un'altra azienda, ridimensionare una foto. Se avvengono durante una richiesta l'utente
aspetta, e se l'altro server non risponde la richiesta fallisce.

Una **coda** porta quel lavoro **fuori dalla richiesta**: la richiesta scrive "c'è da fare
questo" e risponde subito; un processo a parte, il **worker**, prende il lavoro e lo esegue,
riprovando se qualcosa va storto.

```python
queue.push(MandaFattura(ordine_id=7))   # un millisecondo: la fattura parte in background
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

## Le parole, spiegate semplici

| Parola | Cos'è |
|---|---|
| **job** ("lavoro") | un lavoro da fare più tardi: una dataclass con i **dati** (i campi) e il **codice** (`handle()`) |
| **coda** (*queue*) | l'elenco dei job in attesa. Possono essercene più d'una, con un nome: `default`, `mail`, `report`... |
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
passare a una coda vera più avanti, senza cambiare una riga.

L'esempio mette in coda un job e lancia un [evento](events.md) il cui listener ha
`queued = True`: finiscono in coda tutti e due. Copialo in `app.py` e lancialo con
`python app.py`.

<!-- test: esegui e confronta -->
```python title="app.py"
from dataclasses import dataclass

from remige import Application, Config, EventsProvider, QueueProvider, ServiceProvider
from remige.modules.events import Events
from remige.modules.queue import Job, Queue


class Mailer:  # (1)!
    def send(self, to: str, text: str) -> None:
        print(f"  [mail a {to}] {text}")


@dataclass
class MandaFattura(Job):  # (2)!
    ordine_id: int
    email: str

    tries = 3  # (3)!
    backoff = [10, 60]

    def handle(self, mailer: Mailer) -> None:  # (4)!
        mailer.send(self.email, f"ecco la fattura dell'ordine {self.ordine_id}")


@dataclass(frozen=True)
class UtenteRegistrato:
    email: str


class MandaBenvenuto:
    queued = True  # (5)!

    def __init__(self, mailer: Mailer) -> None:
        self.mailer = mailer

    def handle(self, evento: UtenteRegistrato) -> None:
        self.mailer.send(evento.email, "benvenuto!")


class AppProvider(ServiceProvider):
    listen = {UtenteRegistrato: [MandaBenvenuto]}

    def register(self) -> None:
        self.app.singleton(Mailer)


app = Application(
    providers=[EventsProvider, QueueProvider, AppProvider],
    config=Config({"QUEUE_DRIVER": "sync"}),  # (6)!
)

with app.scope():
    queue = app.resolve(Queue)
    print("push del job:")
    queue.push(MandaFattura(ordine_id=7, email="ada@example.com"))
    print("dispatch dell'evento:")
    app.resolve(Events).dispatch(UtenteRegistrato("bruno@example.com"))
    print("fatto")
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
push del job:
  [mail a ada@example.com] ecco la fattura dell'ordine 7
dispatch dell'evento:
  [mail a bruno@example.com] benvenuto!
fatto
```

## In produzione: la coda nel database

Con `QUEUE_DRIVER=database` i job vengono salvati in una tabella e li esegue un worker. Serve
il modulo database (`DatabaseProvider`) e quattro passi, da fare una volta sola:

```text
$ remige queue:table                       # 1. la migrazione delle tabelle jobs e failed_jobs
Creato: database/migrations/2026_12_11_172901_create_jobs_table.py
Ora: remige migrate
$ remige migrate                           # 2. crea le tabelle
Eseguita: 2026_12_11_172901_create_jobs_table
$ echo "QUEUE_DRIVER=database" >> .env     # 3. accende la coda vera
$ remige queue:work                        # 4. avvia il worker (e lo lascia acceso)
2026-12-11 17:29:01,204 INFO     remige.queue: Worker avviato sulle code: default. Ctrl+C per fermarlo.
```

Da qui in poi `push` scrive una riga in `jobs` e torna. Il worker, in un altro terminale (o in
un altro container), esegue i job e li scrive nel log, nel logger `remige.queue`:

```text
2026-12-11 17:29:11,018 DEBUG    remige.queue: Job MandaFattura: in corso
2026-12-11 17:29:11,034 INFO     remige.queue: Job MandaFattura: fatto in 16 ms
2026-12-11 17:29:11,035 DEBUG    remige.queue: Job MandaFattura: in corso
2026-12-11 17:29:11,035 WARNING  remige.queue: Job MandaFattura: fallito (tentativo 1 di 3, 0 ms), riprovo tra 30 s: SMTP timeout
2026-12-11 17:29:11,036 DEBUG    remige.queue: Job MandaMailDiBenvenuto (UtenteRegistrato): in corso
2026-12-11 17:29:11,045 INFO     remige.queue: Job MandaMailDiBenvenuto (UtenteRegistrato): fatto in 9 ms
```

Ogni job è una riga `DEBUG` quando parte, una `INFO` quando è fatto, un `WARNING` se fallisce
e verrà riprovato, un `ERROR` se fallisce all'ultimo tentativo, con il traceback. In produzione
il livello è `INFO` ([Log](logging.md#impostazioni)): vedi l'avvio, i job fatti, i problemi e
l'arresto, senza le righe "in corso".

Il tuo codice non cambia tra `sync` e `database`: cambia solo l'impostazione.

## 1. Scrivere un job

`remige make:job` crea il file in `app/jobs/` (impostazione `JOBS_PATH`):

```text
$ remige make:job MandaFattura
Creato: app/jobs/manda_fattura.py
```

Un job è una **dataclass** che eredita da `Job`, con un metodo `handle()`:

```python title="app/jobs/manda_fattura.py"
from dataclasses import dataclass

from remige.modules.database import Connection
from remige.modules.mail import Mailer, Message
from remige.modules.queue import Job


@dataclass
class MandaFattura(Job):
    ordine_id: int                     # (1)!
    copia_all_amministrazione: bool = False

    tries = 3                          # (2)!
    backoff = 60

    def handle(self, db: Connection, mailer: Mailer) -> None:  # (3)!
        ordine = db.table("orders").find(self.ordine_id)
        if ordine is None:
            return                     # l'ordine è stato cancellato nel frattempo: niente da fare
        mailer.send(Message(to=ordine["email"], subject="La tua fattura", text="..."))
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

!!! tip "Scrivi job che possono girare due volte"

    Se il worker si ferma a metà (un deploy, un crash), il job viene rieseguito più tardi.
    Scrivi `handle()` in modo che una seconda esecuzione non faccia danni: controlla prima di
    agire ("questa fattura è già partita?"), usa `INSERT ... ON CONFLICT`, e così via.

## 2. Mettere in coda un job

Chiedi `Queue` nel costruttore:

```python
from datetime import timedelta

from remige.modules.queue import Queue


class Cassa:
    def __init__(self, db: Connection, queue: Queue) -> None:
        self.db = db
        self.queue = queue

    @transactional(Connection)
    def paga(self, ordine_id: int) -> None:
        self.db.table("orders").where("id", ordine_id).update({"status": "paid"})
        self.queue.push(MandaFattura(ordine_id=ordine_id))                              # appena possibile
        self.queue.push(ChiediRecensione(ordine_id=ordine_id), delay=timedelta(days=3)) # tra 3 giorni
        self.queue.push(AggiornaReport(mese="2026-12"), queue="report")                 # su un'altra coda
```

| Argomento | Cosa fa |
|---|---|
| `job` | il job, un'istanza della dataclass |
| `delay=` | secondi (o un `timedelta`) prima che il job possa partire; `sync` lo ignora |
| `queue=` | il nome della coda; senza, l'attributo `queue` del job, o `QUEUE_NAME` (`default`) |

**Dentro una transazione il job va in coda dopo il commit.** Nell'esempio sopra, se `paga()`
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
| `list`, `tuple`, `dict` con chiavi `str` | `[1, 2, 3]`, `{"lingua": "it"}` |
| `datetime`, `date`, `time`, `timedelta` | `date(2026, 12, 1)` |
| `Decimal`, `UUID`, `bytes` | `Decimal("19.90")` |
| un `Enum` | `Stato.PAGATO` |
| un'altra dataclass, con questi tipi | `Indirizzo(citta="Torino", cap="10100")` |

| Non ammessi | Perché |
|---|---|
| connessioni, file, socket, `Mailer` e altri servizi | hanno senso solo nel processo che li ha creati: chiedili in `handle()` |
| funzioni, lambda | sono codice, non dati |
| classi definite dentro una funzione | il worker non può importarle |

!!! tip "Passa gli id, non le righe"

    `MandaFattura(ordine_id=7)`, non `MandaFattura(ordine=ordine_dict)`. Il job legge l'ordine
    quando parte, quindi vede i dati **come sono allora**, non com'erano un minuto (o tre
    giorni) prima.

La classe del job dev'essere in un modulo che il worker può importare
(`app/jobs/manda_fattura.py`), non in `__main__` né dentro una funzione: il worker è un altro
processo, e ritrova la classe per nome. (`sync` e il finto dei test girano nello stesso
processo, quindi accettano anche classi dello script che stai lanciando, come l'esempio in cima
alla pagina.)

## 4. Tentativi, attese e `failed()`

| Attributo | Default | Cosa fa |
|---|---|---|
| `tries` | `1` | quante volte eseguire il job prima di darlo per fallito |
| `backoff` | `0` | i secondi di attesa prima di riprovare; una lista per tentativo: `[10, 60, 300]` (l'ultimo valore vale per i successivi) |
| `queue` | `QUEUE_NAME` | la coda in cui va il job |

```python
@dataclass
class ChiamaApiPartner(Job):
    ordine_id: int

    tries = 5
    backoff = [10, 60, 300]   # 10 s, 1 min, poi 5 min tra gli altri
    queue = "partner"

    def handle(self, client: ClientPartner) -> None:
        client.notifica(self.ordine_id)       # un'eccezione = un tentativo fallito

    def failed(self, errore: BaseException) -> None:
        print(f"ordine {self.ordine_id}: il partner non ha mai risposto ({errore})")
```

`failed(errore)` viene chiamato **una volta**, dopo l'ultimo tentativo, con l'ultima eccezione:
il posto per avvisare qualcuno, o segnare l'ordine. Può essere `async def`. Il job finisce poi
tra i [job falliti](#6-job-falliti).

**Non tutti gli errori meritano un altro tentativo.** Un server che non risponde può tornare tra
un minuto; un dato sbagliato sarà sbagliato anche tra un'ora. `should_retry(errore)` lo decide:
se restituisce `False` il job non viene riprovato, anche se ha ancora tentativi, e va subito a
`failed()` e tra i job falliti. Di default restituisce sempre `True`.

```python
@dataclass
class ChiamaApiPartner(Job):
    ordine_id: int

    tries = 5
    backoff = [10, 60, 300]

    def handle(self, client: ClientPartner) -> None:
        client.notifica(self.ordine_id)

    def should_retry(self, errore: BaseException) -> bool:
        # 4xx: la richiesta è sbagliata, riprovare non serve; rete e 5xx: forse tra poco va
        return not (isinstance(errore, ErrorePartner) and 400 <= errore.status < 500)
```

Il job delle email in coda (`SendMail`, di `mailer.queue()`) lo usa così: riprova un server giù,
non un indirizzo inesistente (vedi [Mail](mail.md#gli-errori)).

## 5. Il worker: `queue:work`

```text
remige queue:work [--queue CODE] [--sleep SECONDI] [--once] [--stop-when-empty]
                  [--max-jobs N] [--max-time SECONDI] [--health-port PORTA]
```

| Opzione | Cosa fa |
|---|---|
| `--queue mail,default` | le code da servire, **in ordine di priorità**: un job in `mail` passa sempre prima di uno in `default` (default: `QUEUE_NAME`) |
| `--sleep 3` | i secondi di attesa a coda vuota, prima di guardare di nuovo |
| `--once` | esegue un job ed esce |
| `--stop-when-empty` | esce quando non c'è più niente da fare (comodo negli script e in CI) |
| `--max-jobs 1000` | esce dopo questo numero di job |
| `--max-time 3600` | esce dopo questi secondi |
| `--health-port 8081` | risponde a `/livez`, `/readyz` e `/healthz` su questa porta, per le sonde di Kubernetes ([dettagli](health.md#6-il-worker-e-lo-scheduler-health-port)) |

Il worker esegue i job **uno alla volta**, ognuno in uno scope suo (la sua connessione, i suoi
servizi `scoped`), come se fosse una richiesta. L'eccezione di un job non ferma il worker:
viene registrata e il worker passa al successivo.

**Fermarlo con garbo.** Con `Ctrl+C` o `SIGTERM` (quello che mandano Docker, Kubernetes e
systemd) il worker **finisce il job in corso**, poi esce:

```text
^C
2026-12-11 18:02:40,512 INFO     remige.queue: Arresto richiesto: finisco il job in corso.
2026-12-11 18:02:40,530 INFO     remige.queue: Worker fermato: 12 job eseguiti.
```

**Nel log in JSON.** Con [`LOG_FORMAT=json`](logging.md#il-formato-testo-o-json) ogni riga
del worker porta anche i suoi campi: `event.name` (`remige.job.done`, `remige.job.retry`,
`remige.job.failed`, ...), il nome del job, il suo numero, la coda, il tentativo e la durata
in millisecondi.

```json
{"severity_text": "INFO", "body": "Job MandaFattura: fatto in 16 ms",
 "attributes": {..., "event.name": "remige.job.done", "remige.job.name": "MandaFattura",
   "remige.job.id": 42, "remige.job.queue": "default", "remige.job.attempt": 1,
   "remige.job.duration_ms": 16}}
```

Così in Grafana o Datadog trovi "i job `MandaFattura` falliti oggi" o "il tempo medio di ogni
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
altrimenti un job ancora in corso verrebbe avviato una seconda volta.

## 6. Job falliti

Un job che ha esaurito i tentativi finisce nella tabella `failed_jobs`, con l'errore. Non si
perde niente:

```text
$ remige queue:failed
#1     2026-12-11 17:29:17  default    MandaFattura
       ConnectionError: il servizio di fatturazione non risponde

1 job fallito. Per riprovarli: remige queue:retry <id> (o: all)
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

=== "Docker Compose"

    ```yaml title="compose.yaml"
    services:
      web:
        build: .
        command: uvicorn main:api --host 0.0.0.0 --port 8000
        env_file: .env
      worker:
        build: .                                   # la stessa immagine del server web
        command: remige queue:work --queue mail,default
        env_file: .env
        restart: unless-stopped
        stop_grace_period: 2m                      # il tempo per finire il job in corso
    ```

=== "Kubernetes"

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
              image: registry.example.com/mio-progetto:1.4.0
              command: ["remige", "queue:work", "--max-time", "3600", "--health-port", "8081"]
              envFrom:
                - secretRef: {name: mio-progetto-env}
              livenessProbe:                         # il ciclo gira ancora?
                httpGet: {path: /livez, port: 8081}
                periodSeconds: 30
    ```

=== "systemd"

    ```ini title="/etc/systemd/system/mio-progetto-worker.service"
    [Unit]
    Description=worker della coda di mio-progetto
    After=network.target postgresql.service

    [Service]
    WorkingDirectory=/srv/mio-progetto
    EnvironmentFile=/srv/mio-progetto/.env
    ExecStart=/srv/mio-progetto/.venv/bin/remige queue:work
    Restart=always
    TimeoutStopSec=120

    [Install]
    WantedBy=multi-user.target
    ```

!!! tip "`--max-jobs` e `--max-time`"

    Con un supervisore che riavvia il worker (tutti e tre quelli sopra lo fanno),
    `--max-time 3600` o `--max-jobs 1000` fanno uscire il worker ogni tanto e ripartire
    pulito: una difesa semplice contro le piccole perdite di memoria delle librerie.

Il periodo di grazia (`stop_grace_period`, `terminationGracePeriodSeconds`, `TimeoutStopSec`)
dovrebbe essere più lungo del tuo job più lento, come `QUEUE_RETRY_AFTER`: è il tempo che il
worker ha per finire quello che sta facendo prima di essere ucciso.

## 9. Nei test: `FakeQueue`

`FakeQueue` registra i job invece di eseguirli: il test controlla che sia andato in coda il
job giusto, con i dati giusti.

```python
from remige.modules.queue import FakeQueue, Queue


def test_il_pagamento_mette_in_coda_la_fattura(app: Application) -> None:
    queue = FakeQueue()
    with app.override(Queue, queue), app.scope():
        app.resolve(Cassa).paga(ordine_id=7)

    queue.assert_pushed(MandaFattura)
    queue.assert_pushed(MandaFattura, lambda job: job.ordine_id == 7)
    queue.assert_pushed(AggiornaReport, queue="report")
    queue.assert_pushed_times(MandaFattura, 1)
    queue.assert_not_pushed(RimborsaOrdine)
    assert queue.jobs(MandaFattura)[0].ordine_id == 7
```

| Metodo | Controlla che |
|---|---|
| `assert_pushed(Job, where=None, queue=None)` | sia andato in coda almeno un `Job` (che soddisfa `where`, su quella coda) |
| `assert_pushed_times(Job, n)` | ne siano andati in coda esattamente `n` |
| `assert_not_pushed(Job)` | non ne sia andato in coda nessuno |
| `assert_nothing_pushed()` | non sia andato in coda nessun job |
| `jobs(Job)` | (non è un controllo) i `Job` messi in coda, per guardarli |
| `pushed` | (non è un controllo) tutto quello che è andato in coda, con coda e ritardo |

Come la coda vera, `FakeQueue` rispetta le transazioni (rollback, nessun job) e controlla che i
dati si possano salvare.

Il job in sé si testa chiamando `handle()` con dipendenze finte:

```python
def test_manda_fattura(db: Connection) -> None:
    db.table("orders").insert({"id": 7, "email": "ada@example.com"})
    mailer = FakeMailer()
    MandaFattura(ordine_id=7).handle(db, mailer)
    assert mailer.sent_to("ada@example.com")
```

## Impostazioni

| Impostazione | Default | Cosa fa |
|---|---|---|
| `QUEUE_DRIVER` | `sync` | `sync` (esegue subito) o `database` (una tabella e un worker) |
| `QUEUE_NAME` | `default` | la coda dei job che non ne indicano una, e quella servita da `queue:work` |
| `QUEUE_TABLE` | `jobs` | la tabella dei job |
| `QUEUE_FAILED_TABLE` | `failed_jobs` | la tabella dei job falliti |
| `QUEUE_RETRY_AFTER` | `90` | i secondi dopo i quali un job preso da un worker che non l'ha finito torna disponibile |
| `JOBS_PATH` | `app/jobs` | la cartella di `make:job` |

## Comandi

| Comando | Cosa fa |
|---|---|
| `remige make:job NOME [--path CARTELLA]` | crea un job in `JOBS_PATH` |
| `remige queue:table [--path CARTELLA]` | crea la migrazione delle tabelle `jobs` e `failed_jobs` |
| `remige queue:work [opzioni]` | avvia il worker ([opzioni](#5-il-worker-queuework)) |
| `remige queue:failed` | elenca i job falliti |
| `remige queue:retry ID... \| all` | rimette in coda i job falliti |
| `remige queue:forget ID` | elimina un job fallito |
| `remige queue:flush` | elimina tutti i job falliti |
