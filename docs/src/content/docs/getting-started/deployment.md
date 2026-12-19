---
title: "Deployment"
---

What changes when the application goes to production: settings, migrations, web server and
resources.

## Production settings

In production the settings come from the **environment variables** of the server (or the
container, or the hosting service), not from a `.env` file in the repository.

```ini
APP_ENV=production
DATABASE_URL=postgresql://app:secret-password@db.internal:5432/shop
DB_POOL=true
MAIL_DRIVER=smtp
MAIL_HOST=smtp.example.com
MAIL_USERNAME=noreply@example.com
MAIL_PASSWORD=...
MAIL_FROM=Shop <noreply@example.com>
LOG_CHANNELS=console,daily:WARNING
LOG_FILE=/var/log/shop/app.log
STORAGE_ROOT=/srv/shop/storage
```

Make sure that:

- `APP_ENV=production`, so dangerous commands ask for confirmation (see below);
- `MAIL_DRIVER=smtp`: with `log` emails end up in the log and never leave. After the deploy,
  `remige mail:test you@example.com` tries a real send;
- `STORAGE_ROOT` is a folder that survives deployments (a volume, not the code folder);
- the log goes where someone reads it. Here, on a server without containers: to the terminal,
  and to the day's file (`app-2026-12-15.log`) only from `WARNING` up, with files older than
  14 days deleted on their own. In a container remove `LOG_CHANNELS` and `LOG_FILE`: the log
  stays on the terminal, and `docker logs` or `kubectl logs` read it from there (see
  [Which channel to choose](../digging-deeper/logging.md#which-one-to-choose)). If a program
  collects the logs (Loki, Datadog, your cloud's logs), add `LOG_FORMAT=json`
  ([The format](../digging-deeper/logging.md#the-format-text-or-json));
- PostgreSQL is installed with the extra: `pip install "remige[postgres]"`.

A missing or wrong setting stops startup with a `ConfigError`: the deployment fails right
away, not on the first request.

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Passwords and keys in Kubernetes</span>


Secret values (`DATABASE_URL` with the password, `MAIL_PASSWORD`, `APP_KEY`,
`HEALTH_TOKEN`) go in a Kubernetes **Secret**, not in the Deployment's YAML: the container
gets them as environment variables with `secretKeyRef` or `envFrom`. The full steps, with
the `APP_KEY` example and how to change it with a `rollout restart`, are in
[Passwords, signing and encryption](../digging-deeper/security.md#in-kubernetes-gke-the-key-in-a-secret).

</div>
</div>

## Migrations during deployment

Run migrations on every deployment, **before** starting the new version of the code:

```bash
pip install -r requirements.txt
remige migrate --force          # pending migrations, no questions asked
# then restart the web server and the workers
```

Migrations that have already run are skipped: running `migrate` when there's nothing to do
changes nothing.

### Confirmations in production

With `APP_ENV=production` the commands that modify the database (`migrate`,
`migrate:rollback`, `migrate:reset`, `migrate:refresh`, `migrate:fresh`, `db:seed`,
`db:import`) ask for confirmation:

```text
$ remige migrate
This is production (APP_ENV=production). Go ahead? [y/N]
```

In a deployment script there's nobody to answer: without a terminal the command refuses and
asks for `--force`. That way a `migrate:fresh` run on the server by mistake doesn't drop your
tables.

### Reviewing the SQL first

If the SQL has to be approved (by a DBA, or in an environment without direct access),
`--pretend --output` writes it to a file, ready to run:

```bash
remige migrate --pretend --output deploy-2026-12-11.sql
```

See [Import and export](../database/import-export.md#4-migrate---pretend---output-migrations-as-sql).

## The web server

Remige is not a server: you use it with an ASGI server (uvicorn, hypercorn, granian) and the
framework of your choice, through `RemigeMiddleware` ([Web integration](../basics/web.md)).

```bash
uvicorn main:api --host 0.0.0.0 --port 8000 --workers 4
```

Each worker is a process with its own `Application`, its own singletons and, with
`DB_POOL=true`, its own pool. When the server shuts down, `RemigeMiddleware` closes
everything (`app.shutdown_async()`).

### How many database connections?

With pooling, each process holds at most `DB_POOL_MAX` connections:

| Workers | `DB_POOL_MAX` | Maximum connections |
|---|---|---|
| 4 | 10 | 40 |
| 8 | 10 | 80 |
| 8 | 20 | 160 ⚠️ |

Compare the total with PostgreSQL's `max_connections` (100 by default), leaving room for
`remige` commands, queue workers and admin tools.

## A Docker example

```dockerfile title="Dockerfile"
FROM python:3.13-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt   # includes remige[postgres]
COPY . .

ENV APP_ENV=production
CMD ["sh", "-c", "remige migrate --force && uvicorn main:api --host 0.0.0.0 --port 8000 --workers 4"]
```

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Multiple replicas</span>


With several container replicas, run migrations **once** (in a deployment job, or a
dedicated container) rather than at the startup of every replica.

</div>
</div>

## The queue worker

With `QUEUE_DRIVER=database` the [queue](../digging-deeper/queues.md) needs a worker running
next to the web server: the same image, another command.

```text
remige queue:work --queue emails,default --max-time 3600
```

- restart it on every deployment, after the migrations: it loads the code only at startup;
- give it a stop grace period longer than your slowest job: on `SIGTERM` it finishes the job
  in progress before exiting;
- with PostgreSQL you can run several replicas; with SQLite, one.

Ready-made Docker Compose, Kubernetes and systemd configurations are in
[Queues and jobs](../digging-deeper/queues.md#8-running-the-worker-in-production).

## The scheduler

If the application has [scheduled tasks](../digging-deeper/scheduling.md), something must run
`remige schedule:run` every minute: a crontab line, a Kubernetes CronJob, or a container with
`remige schedule:work`. Only **one** of them, otherwise every task runs more than once (or use
`without_overlapping()`).

```text
* * * * *  cd /srv/my-project && .venv/bin/remige schedule:run
```

The containers' clock is usually in UTC: set `TZ` or `SCHEDULE_TIMEZONE` if the times are
meant in another time zone ([details](../digging-deeper/scheduling.md#4-time-zone)).

## Health checks

Kubernetes, the load balancer and monitoring want to ask the app "are you OK?". Remige
answers on three paths, to mount in your web app:

```python
api.mount("/health", health_app(app))  # /health/livez, /health/readyz, /health/healthz
```

- `/livez` for the `livenessProbe`: it checks nothing, so a stopped database doesn't get the
  containers restarted;
- `/readyz` for the `readinessProbe`: only the critical checks (database, storage);
- `/healthz` for you and for monitoring: everything, queue and scheduler included.

The worker and `schedule:work` have the same paths with `--health-port 8081`. The complete
YAML for GKE, with `preStop` so no requests are lost during deployments, is in
[Application health](../digging-deeper/health.md#7-in-kubernetes-gke-step-by-step).

## Checklist

- [ ] `APP_ENV=production`
- [ ] the time zone you want: containers are in UTC unless you set [`TZ`](configuration.md#the-time-zone-the-tz-variable)
- [ ] settings from environment variables, no `.env` in the repository
- [ ] if you use signing or encryption: a production `APP_KEY`, different from the development one, as a secret (`remige key:generate --show`)
- [ ] `remige migrate --force` on every deployment, before the restart
- [ ] `MAIL_DRIVER=smtp`, with STARTTLS or SSL, a `MAIL_FROM` from a domain with SPF, DKIM and DMARC, and a successful `remige mail:test`
- [ ] `STORAGE_ROOT` on a disk that survives deployments
- [ ] the log: on the terminal in a container; on a server, `LOG_CHANNELS=console,daily` with `LOG_FILE` on a disk that survives deployments
- [ ] `DB_POOL=true` with PostgreSQL, and `workers × DB_POOL_MAX` below `max_connections`
- [ ] `database/exports/` and `storage/` kept out of git
- [ ] with `QUEUE_DRIVER=database`: `remige queue:work` running, restarted on every deployment
- [ ] if you use the cache (`CacheProvider`) with several processes or pods: `CACHE_DRIVER=database` (`remige cache:table`, `remige migrate`) and `cache:prune` in the scheduler, hourly
- [ ] with scheduled tasks: `schedule:run` every minute **or** `schedule:work`, in one place only
- [ ] in Kubernetes: `livenessProbe` on `/livez`, `readinessProbe` on `/readyz`, a `preStop` of a few seconds; `HEALTH_TOKEN` among the secrets if you want the details of `/healthz`
