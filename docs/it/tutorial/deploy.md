---
title: In produzione
---

# In produzione

**Alla fine di questo capitolo** la newsletter gira come girerà su un server: un'immagine
container, PostgreSQL al posto di SQLite, le impostazioni dall'ambiente, e i quattro processi
del primo capitolo in quattro container. Provi tutto sul tuo computer con Docker Compose, poi
vedi la stessa cosa in Kubernetes, e come GitHub lancia i test a ogni push.

Il codice dell'applicazione non cambia: cambia dove gira.

## Cosa cambia in produzione

| | Sul tuo computer | In produzione |
|---|---|---|
| Database | SQLite, un file | PostgreSQL, un server condiviso da tutti i processi |
| Impostazioni | `.env` | le variabili d'ambiente del container |
| `APP_ENV` | `local` | `production`: i comandi che modificano il database chiedono conferma |
| `APP_KEY` | quella creata da `remige new` | una nuova, segreta, solo per la produzione |
| Email | `MAIL_DRIVER=log` | `MAIL_DRIVER=smtp`, un server di posta vero |
| `APP_URL` | `http://127.0.0.1:8000` | l'indirizzo pubblico: finisce nei link di conferma |
| Processi | quattro terminali | quattro container dalla stessa immagine |

I test restano su SQLite: non serve un server, e ognuno ha il suo database.

## PostgreSQL

Remige parla con PostgreSQL attraverso `psycopg`, che arriva con l'extra `postgres`. In
`pyproject.toml` aggiungi `[postgres]` dopo `remige`:

```toml title="pyproject.toml" hl_lines="2"
dependencies = [
    "remige[postgres]>=0.1.0a11",
    "fastapi>=0.110",
    "uvicorn>=0.30",
]
```

La versione resta quella scritta da `remige new`. Nient'altro: le migrazioni dei capitoli
precedenti sono scritte con lo schema builder, e creano le stesse tabelle su SQLite e su
PostgreSQL. Cambia solo `DATABASE_URL`.

## L'immagine

Una sola immagine per tutti e quattro i processi. Contiene Python, le dipendenze e il codice;
le impostazioni arrivano da fuori, quando il container parte.

```dockerfile title="Dockerfile"
FROM python:3.12-slim

WORKDIR /app
COPY . .
RUN pip install --no-cache-dir . \
    && useradd --system app \
    && mkdir -p storage \
    && chown app storage

USER app
ENV APP_ENV=production \
    PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["uvicorn", "main:api", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
```

| Riga | Perché |
|---|---|
| `pip install .` | installa le dipendenze di `pyproject.toml`, `remige[postgres]` compreso |
| `useradd`, `USER app` | i processi non girano come `root`: molti cluster lo chiedono |
| `mkdir -p storage`, `chown` | l'unica cartella in cui l'applicazione scrive: i file CSV da importare |
| `APP_ENV=production` | il valore predefinito dell'immagine; l'ambiente può comunque cambiarlo |
| `PYTHONUNBUFFERED=1` | quello che stampano il worker e lo scheduler arriva subito nei log, non a blocchi |
| `CMD` | il processo web, con due processi uvicorn; worker e scheduler danno un altro comando |

Quello che **non** deve finire nell'immagine è elencato in `.dockerignore`:

```text title=".dockerignore"
.env
.env.*
.venv/
**/__pycache__/
.pytest_cache/
database.sqlite3*
storage/
tests/
```

`.env` contiene l'`APP_KEY` di sviluppo, `database.sqlite3` i tuoi iscritti di prova:
un'immagine può finire in un registry che leggono altre persone. Senza `.dockerignore`,
`COPY . .` copierebbe anche loro.

```bash
docker build -t newsletter .
```

## Le impostazioni di produzione

Le impostazioni di produzione stanno in un file loro, `.env.production`, usato da Docker
Compose qui e da Kubernetes più avanti. Contiene una password e la chiave: **fuori da git**,
come `.env`. In `.gitignore`, una riga sotto `.env`:

```text title=".gitignore" hl_lines="2"
.env
.env.production
```

Prima una chiave nuova, diversa da quella di `.env`:

```text
$ remige key:generate --show
APP_KEY=uTUcmDXjIac8Cw1qLwh8sUYEKtuII8u8EINcmqh65g0
```

`--show` la stampa senza toccare `.env`. Poi il file:

```ini title=".env.production"
APP_NAME=Newsletter
APP_ENV=production
APP_KEY=uTUcmDXjIac8Cw1qLwh8sUYEKtuII8u8EINcmqh65g0
APP_URL=http://localhost:8000
DATABASE_URL=postgresql://newsletter:newsletter@db:5432/newsletter
DB_POOL=true
MAIL_DRIVER=log
MAIL_FROM=Newsletter <newsletter@example.com>
QUEUE_DRIVER=database
CACHE_DRIVER=database
TEAM_EMAIL=team@example.com
SCHEDULE_TIMEZONE=Europe/Rome
```

`MAIL_DRIVER=log` e `APP_URL=http://localhost:8000` servono alla prova sul tuo computer: le
email finiscono nel log del worker, con link che funzionano nel tuo browser. Sul server vero
diventano `smtp` e l'indirizzo pubblico (vedi [Prima degli utenti veri](#prima-degli-utenti-veri)).

`MAIL_FROM` è senza virgolette, a differenza di `.env`: Docker Compose le toglierebbe, ma
Kubernetes, più avanti, le terrebbe come parte dell'indirizzo.

`SCHEDULE_TIMEZONE` qui conta più che sul tuo computer: l'orologio dei container è in UTC, e
"lunedì alle 08:00" sarebbero le 08:00 di Londra.

Nessuna impostazione `LOG_`, ed è voluto. Il log va sul terminale del container, il canale
`console`, e lì lo legge `docker compose logs`, più avanti `kubectl logs`: la piattaforma
lo conserva e lo ruota per te. Un file di log dentro il container sparirebbe con il container
a ogni deploy. Con `APP_ENV=production` il livello è `INFO`: gli eventi e i problemi, senza i
dettagli. E il formato resta `text`, perché qui il log lo leggi tu; quando lo leggerà un
programma, sarà `LOG_FORMAT=json` (vedi [Prima degli utenti veri](#prima-degli-utenti-veri)).

Se un giorno la metti su un server senza container, il log lo vuoi anche su disco, un file al
giorno che non cresce per sempre:

```ini
LOG_CHANNELS=console,daily:WARNING
LOG_FILE=/var/log/newsletter/app.log
LOG_RETENTION_DAYS=30
```

Terminale come prima, e in `/var/log/newsletter/app-2026-12-20.log` solo i problemi del
giorno, tenuti un mese ([I canali](../digging-deeper/logging.md#dove-va-il-log-i-canali)).

## Provarla con Docker Compose

Docker Compose avvia insieme più container, descritti in un file. Qui sono PostgreSQL e i
quattro processi della newsletter: la stessa cosa della produzione, sul tuo computer.

```yaml title="compose.yaml"
x-app: &app # (1)!
  build: .
  env_file: .env.production
  volumes:
    - storage:/app/storage
  depends_on:
    migrate:
      condition: service_completed_successfully # (2)!

services:
  db:
    image: postgres:17
    environment:
      POSTGRES_USER: newsletter
      POSTGRES_PASSWORD: newsletter
      POSTGRES_DB: newsletter
    volumes:
      - db:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD", "pg_isready", "-U", "newsletter"]
      interval: 2s

  migrate: # (3)!
    <<: *app
    command: remige migrate --force
    depends_on:
      db:
        condition: service_healthy

  web:
    <<: *app
    ports:
      - "8000:8000"
    healthcheck: # (4)!
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/health/readyz', timeout=5)"]
      interval: 10s

  worker:
    <<: *app
    command: remige queue:work --health-port 8081
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8081/livez', timeout=5)"]
      interval: 30s

  scheduler:
    <<: *app
    command: remige schedule:work --health-port 8082
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8082/livez', timeout=5)"]
      interval: 30s

volumes:
  db:
  storage:
```

1.  Quello che i quattro container di Remige hanno in comune, scritto una volta: l'immagine
    costruita dal `Dockerfile`, le impostazioni di `.env.production`, la cartella `storage`
    su un volume. Ogni servizio lo prende con `<<: *app` e aggiunge il suo `command`.
2.  Web, worker e scheduler partono solo dopo che le migrazioni sono finite bene: nessuno
    trova una tabella mancante.
3.  `migrate` gira una volta ed esce. `--force` perché con `APP_ENV=production` il comando
    chiede conferma, e in un container nessuno risponde. Aspetta che PostgreSQL sia pronto
    (`pg_isready`), non solo avviato.
4.  Docker chiede `/health/readyz` ogni 10 secondi, il percorso del capitolo precedente. Le
    immagini `python:*-slim` non hanno `curl`: chiede Python. Worker e scheduler rispondono
    sulla porta di `--health-port`, con `/livez`.

```text
$ docker compose up -d --build --wait
...
 Container newsletter-web-1  Healthy
 Container newsletter-worker-1  Healthy
 Container newsletter-scheduler-1  Healthy
$ docker compose ps -a --format '{{.Service}}: {{.Status}}'
db: Up 35 seconds (healthy)
migrate: Exited (0) 31 seconds ago
scheduler: Up 31 seconds (healthy)
web: Up 31 seconds (healthy)
worker: Up 31 seconds (healthy)
```

`--wait` torna quando tutti i container sono sani, o dice quale non lo è. `migrate` è uscito
con 0: ha fatto il suo lavoro.

Se una migrazione fallisce, `migrate` esce con 1 e web, worker e scheduler non partono. Il
perché è nel suo log, in una riga `ERROR`
([Errori che nessuno gestisce](../digging-deeper/logging.md#errori-che-nessuno-gestisce)):

```text
$ docker compose logs migrate
migrate-1  | 2026-12-14 13:59:12,804 ERROR    remige: Command migrate failed: La migrazione '2026_12_20_090000_add_name_to_subscribers_table' (up) è fallita: ...
```

### Un'iscrizione, dall'inizio alla fine

```text
$ curl -X POST http://localhost:8000/subscribers \
    -H 'content-type: application/json' -d '{"email": "ada@example.com"}'
{"message":"Check your inbox to confirm the subscription."}
$ docker compose logs worker
worker-1  | 2026-12-14 13:59:20,114 INFO     remige.health: Controlli di salute su :8081 (/livez, /readyz, /healthz).
worker-1  | 2026-12-14 13:59:20,115 INFO     remige.queue: Worker avviato sulle code: default. Ctrl+C per fermarlo.
worker-1  | 2026-12-14 13:59:27,340 INFO     Newsletter: Email (non inviata, MAIL_DRIVER=log)
worker-1  |   Da:         Newsletter <newsletter@example.com>
worker-1  |   A:          ada@example.com
worker-1  |   Oggetto:    Confirm your subscription
...
worker-1  | http://localhost:8000/subscribers/confirm?token=eyJpZCI6MX0.1797861565.JnRkX1hK94DsEge58gw2UDV5Iup-c40m_nJ5pEdh_l8
...
worker-1  | 2026-12-14 13:59:27,349 INFO     remige.queue: Job SendMail "Confirm your subscription": fatto in 9 ms
```

L'API ha risposto, il worker ha spedito l'email: due container, un database. Apri il link e
l'iscrizione è confermata; `curl http://localhost:8000/subscribers/count` dice
`{"subscribers":1}`, e nel log del worker c'è l'email di benvenuto.

### I comandi, in un container

`docker compose exec` esegue un comando in un container già avviato, con le sue impostazioni:

```text
$ docker compose exec web remige health
database   ok           147 ms  risponde (postgresql)
storage    ok           146 ms  scrive e cancella
cache      ok           157 ms  salva e rilegge
queue      ok           155 ms  0 in attesa, nessuno fallito
scheduler  ok           154 ms  2 attività in orario

Stato: tutto ok
```

Adesso il database "risponde (postgresql)". L'import del capitolo 10 legge il file dallo
storage: prima copi il file nel container, poi lanci il comando. È il file del capitolo 10,
con Ada, Bob e una riga senza indirizzo:

```text
$ docker compose cp old-newsletter.csv web:/app/storage/old-newsletter.csv
$ docker compose exec web remige subscribers:import old-newsletter.csv
Imported: 1
Already subscribed: 1
Line 4, not an email: 'not-an-email'
```

Ada si era già iscritta dall'API: nuovo c'è solo Bob. La cartella `storage` sta su un volume
condiviso da web, worker e scheduler, e sopravvive a `docker compose down`.

### Fermarla

```text
$ docker compose stop
$ docker compose logs worker scheduler --tail 2
worker-1     | 2026-12-14 14:05:02,410 INFO     remige.queue: Arresto richiesto: finisco il job in corso.
worker-1     | 2026-12-14 14:05:02,415 INFO     remige.queue: Worker fermato: 1 job eseguito.
scheduler-1  | 2026-12-14 14:05:02,412 INFO     remige.schedule: Arresto richiesto: aspetto le attività in corso.
scheduler-1  | 2026-12-14 14:05:02,413 INFO     remige.schedule: Scheduler fermato.
```

Al `SIGTERM` il worker finisce l'email che sta spedendo, lo scheduler l'attività in corso:
poi escono. Un deploy non taglia mai un'email a metà.

`docker compose down` toglie i container e tiene i volumi, quindi gli iscritti;
`docker compose down -v` toglie anche i volumi, e si riparte da un database vuoto.

## In Kubernetes

In Kubernetes i pezzi sono gli stessi, con altri nomi:

| Docker Compose | Kubernetes |
|---|---|
| `.env.production` | un **Secret** |
| il servizio `migrate` | un **Job**, prima di ogni deploy |
| `web`, `worker`, `scheduler` | tre **Deployment**, dalla stessa immagine |
| `ports: 8000:8000` | un **Service** (e un Ingress, per internet) |
| `healthcheck` | le sonde: `livenessProbe`, `readinessProbe` |
| `db` | un PostgreSQL gestito (Cloud SQL, RDS, ...): il database resta fuori dal cluster |

L'immagine deve stare in un registry che il cluster può leggere:

```bash
docker build -t registry.example.com/newsletter:1.0.0 .
docker push registry.example.com/newsletter:1.0.0
```

### Le impostazioni, in un Secret

Lo stesso `.env.production`, con i valori di produzione (l'indirizzo del database gestito in
`DATABASE_URL`, l'`APP_URL` pubblico, il server SMTP), diventa un Secret:

```bash
kubectl create secret generic newsletter-env --from-env-file=.env.production
```

Ogni container lo riceve come variabili d'ambiente con `envFrom`. Il Secret resta nel
cluster, non in un file YAML in git. Come cambiare `APP_KEY` più avanti è spiegato in
[Password, firme e cifratura](../digging-deeper/security.md#in-kubernetes-gke-la-chiave-in-un-secret).

### Le migrazioni: un Job

```yaml title="k8s/migrate.yaml"
apiVersion: batch/v1
kind: Job
metadata:
  name: newsletter-migrate
spec:
  backoffLimit: 0 # (1)!
  template:
    spec:
      restartPolicy: Never
      containers:
        - name: migrate
          image: registry.example.com/newsletter:1.0.0
          command: ["remige", "migrate", "--force"]
          envFrom:
            - secretRef: {name: newsletter-env}
```

1.  Una migrazione che fallisce non viene ritentata: leggi il suo log
    (`kubectl logs job/newsletter-migrate`) e decidi tu.

### L'app web

```yaml title="k8s/web.yaml"
apiVersion: apps/v1
kind: Deployment
metadata:
  name: newsletter-web
spec:
  replicas: 2
  selector:
    matchLabels: {app: newsletter-web}
  template:
    metadata:
      labels: {app: newsletter-web}
    spec:
      terminationGracePeriodSeconds: 40
      containers:
        - name: web
          image: registry.example.com/newsletter:1.0.0 # (1)!
          ports:
            - containerPort: 8000
          envFrom:
            - secretRef: {name: newsletter-env}
          startupProbe:
            httpGet: {path: /health/livez, port: 8000}
            periodSeconds: 2
            failureThreshold: 30
          livenessProbe:
            httpGet: {path: /health/livez, port: 8000}
            periodSeconds: 10
            timeoutSeconds: 2
            failureThreshold: 3
          readinessProbe:
            httpGet: {path: /health/readyz, port: 8000}
            periodSeconds: 10
            timeoutSeconds: 6
            failureThreshold: 2
          lifecycle:
            preStop: # (2)!
              exec:
                command: ["sleep", "10"]
---
apiVersion: v1
kind: Service
metadata:
  name: newsletter-web
spec:
  selector: {app: newsletter-web}
  ports:
    - port: 80
      targetPort: 8000
```

1.  Niente `command`: il processo web è il `CMD` dell'immagine.
2.  Kubernetes toglie il pod dal traffico e manda `SIGTERM` nello stesso momento: lo `sleep`
    dà al load balancer il tempo di accorgersene, prima che uvicorn smetta di accettare
    richieste.

Ogni sonda e ogni numero sono spiegati in
[In Kubernetes, passo passo](../digging-deeper/health.md#7-in-kubernetes-gke-passo-passo). Il
`Service` dà ai pod un indirizzo unico dentro il cluster; per raggiungerlo da internet, un
Ingress o un `LoadBalancer`, secondo il tuo cluster.

### Il worker e lo scheduler

```yaml title="k8s/worker.yaml"
apiVersion: apps/v1
kind: Deployment
metadata:
  name: newsletter-worker
spec:
  replicas: 1 # (1)!
  selector:
    matchLabels: {app: newsletter-worker}
  template:
    metadata:
      labels: {app: newsletter-worker}
    spec:
      terminationGracePeriodSeconds: 60 # (2)!
      containers:
        - name: worker
          image: registry.example.com/newsletter:1.0.0
          command: ["remige", "queue:work", "--health-port", "8081"]
          envFrom:
            - secretRef: {name: newsletter-env}
          livenessProbe:
            httpGet: {path: /livez, port: 8081}
            periodSeconds: 30
            failureThreshold: 3
```

1.  Con PostgreSQL puoi averne più di uno: due worker non prendono mai la stessa email.
2.  Il tempo per finire l'email in corso dopo `SIGTERM`. Un'email richiede pochi secondi; un
    job che dura minuti ne vorrebbe di più.

```yaml title="k8s/scheduler.yaml"
apiVersion: apps/v1
kind: Deployment
metadata:
  name: newsletter-scheduler
spec:
  replicas: 1 # (1)!
  strategy:
    type: Recreate # (2)!
  selector:
    matchLabels: {app: newsletter-scheduler}
  template:
    metadata:
      labels: {app: newsletter-scheduler}
    spec:
      terminationGracePeriodSeconds: 60
      containers:
        - name: scheduler
          image: registry.example.com/newsletter:1.0.0
          command: ["remige", "schedule:work", "--health-port", "8081"]
          envFrom:
            - secretRef: {name: newsletter-env}
          livenessProbe:
            httpGet: {path: /livez, port: 8081}
            periodSeconds: 30
            failureThreshold: 3
```

1.  **Uno**, sempre: due scheduler farebbero partire ogni attività due volte.
2.  Durante un deploy Kubernetes di solito avvia il pod nuovo prima di fermare il vecchio.
    `Recreate` ferma prima il vecchio: per qualche secondo non c'è uno scheduler, mai due.

Qui la porta è 8081 anche per lo scheduler: ogni pod ha la sua rete, e due container in pod
diversi non si scontrano. In Compose stavano su porte diverse solo per distinguerli.

### Un deploy

La prima volta, e a ogni nuova versione, in quest'ordine:

```bash
kubectl delete job newsletter-migrate --ignore-not-found  # (1)!
kubectl apply -f k8s/migrate.yaml
kubectl wait --for=condition=complete job/newsletter-migrate --timeout=5m  # (2)!
kubectl apply -f k8s/web.yaml -f k8s/worker.yaml -f k8s/scheduler.yaml
```

1.  Un Job gira una volta: per rilanciarlo, si cancella il vecchio.
2.  Il codice nuovo parte solo dopo le migrazioni. Se falliscono, `wait` esce con un errore
    e resta in piedi la versione vecchia.

Per una nuova versione cambia il tag dell'immagine (`1.0.1`) nei quattro file: il Job migra,
i Deployment sostituiscono i pod pochi alla volta, e le sonde decidono quando un pod nuovo
riceve traffico.

I comandi si lanciano con `kubectl exec`, in un pod già avviato:

```bash
kubectl exec deploy/newsletter-web -- remige health
```

Per l'import, il file va nello stesso pod che lo importa:

```bash
POD=$(kubectl get pod -l app=newsletter-web -o name | head -1 | cut -d/ -f2)
kubectl cp old-newsletter.csv "$POD:/app/storage/old-newsletter.csv"
kubectl exec "$POD" -- remige subscribers:import old-newsletter.csv
```

La cartella `storage` di un pod sparisce con il pod: va bene per un file che serve solo per
la durata dell'import.

## I test, a ogni push

I test dei capitoli precedenti proteggono la newsletter solo se qualcuno li lancia. GitHub
Actions li lancia a ogni push e su ogni pull request:

```yaml title=".github/workflows/tests.yml"
name: tests

on:
  push:
    branches: [main]
  pull_request:

jobs:
  tests:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install -e ".[dev]"
      - run: pytest
```

In git non c'è `.env`, e ai test non serve: `tests/conftest.py` dà a ogni test le sue
impostazioni, con SQLite in una cartella temporanea, email che non partono e la coda che
esegue subito. Nessun server di database da avviare nel workflow.

Un test rosso su una pull request vuol dire "non unire": con la
[protezione dei branch](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches)
GitHub può rifiutare il merge finché non torna verde.

## Prima degli utenti veri

Quello che la prova sul tuo computer non controlla:

- [ ] **Le email**: `MAIL_DRIVER=smtp` con `MAIL_HOST`, `MAIL_USERNAME`, `MAIL_PASSWORD`, e un
  `MAIL_FROM` di un dominio con SPF, DKIM e DMARC. `remige mail:test tu@example.com` prova
  un invio vero ([Mail](../digging-deeper/mail.md)).
- [ ] **`APP_URL`** è l'indirizzo pubblico, con `https://`: i link di conferma puntano lì.
- [ ] **`TEAM_EMAIL`** è l'indirizzo vero del team.
- [ ] **Il database**: backup automatici, e connessioni sufficienti. Ogni processo web, worker
  e scheduler ha il suo pool: con 2 pod × 2 processi uvicorn, più worker, scheduler e
  comandi, il totale deve restare sotto il `max_connections` del server
  ([Quante connessioni al database?](../getting-started/deployment.md#quante-connessioni-al-database)).
- [ ] **Il log**: chi lo guarda, e dove. In Kubernetes resta sul terminale; se la piattaforma
  non conserva i log dei pod abbastanza a lungo, aggiungi un raccoglitore (es. Loki, o quello
  del tuo cloud), non un file, e `LOG_FORMAT=json` nel Secret: il raccoglitore legge livello,
  messaggio e traceback come campi, invece di indovinarli dal testo
  ([Il formato](../digging-deeper/logging.md#il-formato-testo-o-json)). In JSON ogni riga ha
  anche il [`trace_id`](../digging-deeper/logging.md#seguire-un-lavoro-trace_id-e-span_id):
  la `POST /subscribers` di un'iscrizione e il job della sua email di conferma hanno lo stesso,
  quindi un'email che non arriva si ritrova partendo dalla richiesta. `LOG_LEVEL=WARNING`
  se le righe `INFO` sono troppe da leggere.
- [ ] **`HEALTH_TOKEN`** nel Secret, se il monitoraggio deve vedere i dettagli di
  `/health/healthz`.

La lista generale, per qualunque applicazione Remige, è quella del
[Deploy](../getting-started/deployment.md#lista-di-controllo).

## Cosa hai

| File | Cosa fa |
|---|---|
| `pyproject.toml` | `remige[postgres]` |
| `Dockerfile`, `.dockerignore` | un'immagine per i quattro processi, senza segreti |
| `.env.production` | le impostazioni di produzione, fuori da git |
| `compose.yaml` | la produzione sul tuo computer: PostgreSQL, migrazioni, web, worker, scheduler |
| `k8s/` | la stessa cosa in Kubernetes: un Job e tre Deployment |
| `.github/workflows/tests.yml` | i test a ogni push |

La newsletter è completa: un'API, link firmati, una coda con il suo worker, eventi,
un'attività settimanale, una cache, un comando, log e controlli di salute, e adesso una strada
verso la produzione. Ogni pezzo ha la sua guida, collegata dal capitolo che lo usa: da lì vai
più a fondo.
