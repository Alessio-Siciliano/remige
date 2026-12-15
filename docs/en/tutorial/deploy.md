---
title: Going to production
---

# Going to production

**At the end of this chapter** the newsletter runs as it will on a server: one container
image, PostgreSQL instead of SQLite, the settings from the environment, and the four processes
of the first chapter in four containers. You try everything on your computer with Docker
Compose, then you see the same thing in Kubernetes, and how GitHub runs the tests at every
push.

The code of the application doesn't change: what changes is where it runs.

## What changes in production

| | On your computer | In production |
|---|---|---|
| Database | SQLite, a file | PostgreSQL, a server shared by every process |
| Settings | `.env` | the environment variables of the container |
| `APP_ENV` | `local` | `production`: the commands that change the database ask for confirmation |
| `APP_KEY` | the one `remige new` created | a new one, kept secret, only for production |
| Emails | `MAIL_DRIVER=log` | `MAIL_DRIVER=smtp`, a real mail server |
| `APP_URL` | `http://127.0.0.1:8000` | the public address: it's in the confirmation links |
| Processes | four terminals | four containers from the same image |

The tests stay on SQLite: they need no server, and each one has its own database.

## PostgreSQL

Remige talks to PostgreSQL with `psycopg`, which comes with the `postgres` extra. In
`pyproject.toml` add `[postgres]` after `remige`:

```toml title="pyproject.toml" hl_lines="2"
dependencies = [
    "remige[postgres]>=0.1.0a10",
    "fastapi>=0.110",
    "uvicorn>=0.30",
]
```

The version stays the one `remige new` wrote. Nothing else: the migrations of the previous
chapters are written with the schema builder, and they create the same tables on SQLite and on
PostgreSQL. Only `DATABASE_URL` changes.

## The image

One image for all four processes. It contains Python, the dependencies and the code; the
settings arrive from outside, when the container starts.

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

| Line | Why |
|---|---|
| `pip install .` | installs the dependencies of `pyproject.toml`, `remige[postgres]` included |
| `useradd`, `USER app` | the processes don't run as `root`: many clusters require it |
| `mkdir -p storage`, `chown` | the only folder the application writes to: the CSV files to import |
| `APP_ENV=production` | the default of the image; the environment can still change it |
| `PYTHONUNBUFFERED=1` | what the worker and the scheduler print reaches the logs at once, not in blocks |
| `CMD` | the web process, with two uvicorn processes; worker and scheduler give another command |

What must **not** go into the image is listed in `.dockerignore`:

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

`.env` holds your development `APP_KEY`, `database.sqlite3` your test subscribers: an image
can end up in a registry that other people read. Without `.dockerignore`, `COPY . .` would
copy them too.

```bash
docker build -t newsletter .
```

## The production settings

The settings of production stay in a file of their own, `.env.production`, used by Docker
Compose here and by Kubernetes later. It contains a password and the key: **out of git**, like
`.env`. In `.gitignore`, one line under `.env`:

```text title=".gitignore" hl_lines="2"
.env
.env.production
```

First a new key, different from the one in `.env`:

```text
$ remige key:generate --show
APP_KEY=uTUcmDXjIac8Cw1qLwh8sUYEKtuII8u8EINcmqh65g0
```

`--show` prints it without touching `.env`. Then the file:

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

`MAIL_DRIVER=log` and `APP_URL=http://localhost:8000` are for the trial on your computer: the
emails end up in the worker's log, with links that work in your browser. On the real server
they become `smtp` and the public address (see [Before the real users](#before-the-real-users)).

`MAIL_FROM` has no quotes, unlike in `.env`: Docker Compose would remove them, but
Kubernetes, later, would keep them as part of the address.

`SCHEDULE_TIMEZONE` matters more here than on your computer: the clock of the containers is in
UTC, and "Monday at 08:00" would be 08:00 in London.

No `LOG_` setting, on purpose. The log goes to the container's terminal, the `console` channel,
and `docker compose logs` reads it there, later `kubectl logs`: the platform keeps and rotates
it for you. A log file inside the container would vanish with the container at every deploy.
With `APP_ENV=production` the level is `INFO`: the events and the problems, without the
details. And the format stays `text`, because here you read the log yourself; when a program
reads it, it'll be `LOG_FORMAT=json` (see [Before the real users](#before-the-real-users)).

If one day you put it on a server without containers, you want the log on disk too, one file
per day that doesn't grow forever:

```ini
LOG_CHANNELS=console,daily:WARNING
LOG_FILE=/var/log/newsletter/app.log
LOG_RETENTION_DAYS=30
```

The terminal as before, and in `/var/log/newsletter/app-2026-12-20.log` only the day's
problems, kept for a month ([The channels](../digging-deeper/logging.md#where-the-log-goes-the-channels)).

## Trying it with Docker Compose

Docker Compose starts several containers together, described in one file. Here they are
PostgreSQL and the four processes of the newsletter: the same as production, on your
computer.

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

1.  What the four Remige containers have in common, written once: the image built from the
    `Dockerfile`, the settings of `.env.production`, the `storage` folder on a volume. Each
    service takes it with `<<: *app` and adds its own `command`.
2.  Web, worker and scheduler start only after the migrations have finished well: none of
    them finds a table missing.
3.  `migrate` runs once and exits. `--force` because with `APP_ENV=production` the command
    asks for confirmation, and in a container nobody answers. It waits for PostgreSQL to be
    ready (`pg_isready`), not only started.
4.  Docker asks `/health/readyz` every 10 seconds, the path of the previous chapter. The
    `python:*-slim` images have no `curl`: Python asks. Worker and scheduler answer on the
    port of `--health-port`, with `/livez`.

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

`--wait` returns when every container is healthy, or says which one isn't. `migrate` has
exited with 0: it did its job.

If a migration fails, `migrate` exits with 1 and web, worker and scheduler don't start. The
reason is in its log, in an `ERROR` line
([Errors nobody handles](../digging-deeper/logging.md#errors-nobody-handles)):

```text
$ docker compose logs migrate
migrate-1  | 2026-12-14 13:59:12,804 ERROR    remige: Comando migrate fallito: La migrazione '2026_12_20_090000_add_name_to_subscribers_table' (up) è fallita: ...
```

("Command migrate failed: the migration ... failed".)

### A subscription, from start to end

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

The API answered, the worker sent the email: two containers, one database. Open the link and
the subscription is confirmed; `curl http://localhost:8000/subscribers/count` says
`{"subscribers":1}`, and the worker's log has the welcome email.

### Commands, in a container

`docker compose exec` runs a command in a container that is already running, with its
settings:

```text
$ docker compose exec web remige health
database   ok           147 ms  risponde (postgresql)
storage    ok           146 ms  scrive e cancella
cache      ok           157 ms  salva e rilegge
queue      ok           155 ms  0 in attesa, nessuno fallito
scheduler  ok           154 ms  2 attività in orario

Stato: tutto ok
```

The database "answers (postgresql)" now. The import of chapter 10 reads the file from the
storage: first you copy the file into the container, then you run the command. It's the file
of chapter 10, with Ada, Bob and a line without an address:

```text
$ docker compose cp old-newsletter.csv web:/app/storage/old-newsletter.csv
$ docker compose exec web remige subscribers:import old-newsletter.csv
Imported: 1
Already subscribed: 1
Line 4, not an email: 'not-an-email'
```

Ada had already subscribed through the API: only Bob is new. The `storage` folder is on a
volume shared by web, worker and scheduler, and it survives `docker compose down`.

### Stopping

```text
$ docker compose stop
$ docker compose logs worker scheduler --tail 2
worker-1     | 2026-12-14 14:05:02,410 INFO     remige.queue: Arresto richiesto: finisco il job in corso.
worker-1     | 2026-12-14 14:05:02,415 INFO     remige.queue: Worker fermato: 1 job eseguito.
scheduler-1  | 2026-12-14 14:05:02,412 INFO     remige.schedule: Arresto richiesto: aspetto le attività in corso.
scheduler-1  | 2026-12-14 14:05:02,413 INFO     remige.schedule: Scheduler fermato.
```

On `SIGTERM` the worker finishes the email it is sending, the scheduler the task in progress:
then they exit. A deployment never cuts an email in half. ("Stop requested: I finish the job
in progress"; "Worker stopped: 1 job run".)

`docker compose down` removes the containers and keeps the volumes, so the subscribers;
`docker compose down -v` removes the volumes too, and starts again from an empty database.

## In Kubernetes

In Kubernetes the pieces are the same, with other names:

| Docker Compose | Kubernetes |
|---|---|
| `.env.production` | a **Secret** |
| the `migrate` service | a **Job**, before every deployment |
| `web`, `worker`, `scheduler` | three **Deployments**, from the same image |
| `ports: 8000:8000` | a **Service** (and an Ingress, for the internet) |
| `healthcheck` | the probes: `livenessProbe`, `readinessProbe` |
| `db` | a managed PostgreSQL (Cloud SQL, RDS, ...): the database stays out of the cluster |

The image must be in a registry the cluster can read:

```bash
docker build -t registry.example.com/newsletter:1.0.0 .
docker push registry.example.com/newsletter:1.0.0
```

### The settings, in a Secret

The same `.env.production`, with the values of production (the address of the managed
database in `DATABASE_URL`, the public `APP_URL`, the SMTP server), becomes a Secret:

```bash
kubectl create secret generic newsletter-env --from-env-file=.env.production
```

Every container receives it as environment variables with `envFrom`. The Secret stays in the
cluster, not in a YAML file in git. How to change `APP_KEY` later is explained in
[Passwords, signing and encryption](../digging-deeper/security.md#in-kubernetes-gke-the-key-in-a-secret).

### The migrations: a Job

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

1.  A migration that fails is not retried: you read its log (`kubectl logs job/newsletter-migrate`)
    and you decide.

### The web app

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

1.  No `command`: the web process is the `CMD` of the image.
2.  Kubernetes removes the pod from the traffic and sends `SIGTERM` at the same moment: the
    `sleep` gives the load balancer time to find out, before uvicorn stops accepting requests.

Each probe and each number is explained in
[In Kubernetes, step by step](../digging-deeper/health.md#7-in-kubernetes-gke-step-by-step).
The `Service` gives the pods one address inside the cluster; to reach it from the internet, an
Ingress or a `LoadBalancer`, depending on your cluster.

### The worker and the scheduler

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

1.  With PostgreSQL you can have more than one: two workers never take the same email.
2.  The time to finish the email in progress after `SIGTERM`. An email takes a few seconds;
    a job that lasts minutes would need more.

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

1.  **One**, always: two schedulers would start every task twice.
2.  During a deployment Kubernetes normally starts the new pod before stopping the old one.
    `Recreate` stops the old one first: for a few seconds there's no scheduler, never two.

Here the port is 8081 for the scheduler too: each pod has its own network, and two containers
in different pods don't collide. In Compose they were on different ports only to tell them
apart.

### A deployment

The first time, and at every new version, in this order:

```bash
kubectl delete job newsletter-migrate --ignore-not-found  # (1)!
kubectl apply -f k8s/migrate.yaml
kubectl wait --for=condition=complete job/newsletter-migrate --timeout=5m  # (2)!
kubectl apply -f k8s/web.yaml -f k8s/worker.yaml -f k8s/scheduler.yaml
```

1.  A Job runs once: to run it again, the old one is deleted.
2.  The new code starts only after the migrations. If they fail, `wait` exits with an error
    and the old version keeps running.

For a new version, the image tag changes (`1.0.1`) in the four files: the Job migrates, the
Deployments replace the pods a few at a time, and the probes decide when a new pod gets
traffic.

The commands run with `kubectl exec`, in a pod that is already running:

```bash
kubectl exec deploy/newsletter-web -- remige health
```

For the import, the file goes into the same pod that imports it:

```bash
POD=$(kubectl get pod -l app=newsletter-web -o name | head -1 | cut -d/ -f2)
kubectl cp old-newsletter.csv "$POD:/app/storage/old-newsletter.csv"
kubectl exec "$POD" -- remige subscribers:import old-newsletter.csv
```

The `storage` folder of a pod disappears with the pod: fine for a file that is needed only for
the duration of the import.

## The tests, at every push

The tests of the previous chapters protect the newsletter only if someone runs them. GitHub
Actions runs them at every push and on every pull request:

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

There is no `.env` in git, and the tests don't need it: `tests/conftest.py` gives each test its
own settings, with SQLite in a temporary folder, emails that don't leave and the queue that
runs at once. No database server to start in the workflow.

A red test on a pull request means "don't merge": with
[branch protection](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches)
GitHub can refuse the merge until it turns green.

## Before the real users

What the trial on your computer doesn't check:

- [ ] **The emails**: `MAIL_DRIVER=smtp` with `MAIL_HOST`, `MAIL_USERNAME`, `MAIL_PASSWORD`, and
  a `MAIL_FROM` of a domain with SPF, DKIM and DMARC. `remige mail:test you@example.com` tries
  a real send ([Mail](../digging-deeper/mail.md)).
- [ ] **`APP_URL`** is the public address, with `https://`: the confirmation links point
  there.
- [ ] **`TEAM_EMAIL`** is the real address of the team.
- [ ] **The database**: automatic backups, and connections enough. Every web process, worker
  and scheduler has its own pool: with 2 pods × 2 uvicorn processes, plus worker, scheduler and
  commands, the total must stay under the server's `max_connections`
  ([How many database connections?](../getting-started/deployment.md#how-many-database-connections)).
- [ ] **The log**: who looks at it, and where. In Kubernetes it stays on the terminal; if the
  platform doesn't keep the pods' logs long enough, add a collector (e.g. Loki, or your
  cloud's), not a file, and `LOG_FORMAT=json` in the Secret: the collector reads level,
  message and traceback as fields, instead of guessing them from the text
  ([The format](../digging-deeper/logging.md#the-format-text-or-json)). In JSON every line also
  has the [`trace_id`](../digging-deeper/logging.md#following-a-piece-of-work-trace_id-and-span_id):
  the `POST /subscribers` of a subscription and the job of its confirmation email have the same
  one, so an email that doesn't arrive can be traced starting from the request. `LOG_LEVEL=WARNING` if
  the `INFO` lines are too many to read.
- [ ] **`HEALTH_TOKEN`** in the Secret, if the monitoring has to see the details of
  `/health/healthz`.

The general list, for any Remige application, is the [Deployment](../getting-started/deployment.md#checklist)
checklist.

## What you have

| File | What it does |
|---|---|
| `pyproject.toml` | `remige[postgres]` |
| `Dockerfile`, `.dockerignore` | one image for the four processes, without secrets |
| `.env.production` | the settings of production, out of git |
| `compose.yaml` | production on your computer: PostgreSQL, migrations, web, worker, scheduler |
| `k8s/` | the same in Kubernetes: a Job and three Deployments |
| `.github/workflows/tests.yml` | the tests at every push |

The newsletter is complete: an API, signed links, a queue with its worker, events, a weekly
task, a cache, a command, logs and health checks, and now a way to production. Every piece
has its guide, linked from the chapter that used it: from there you go deeper.
