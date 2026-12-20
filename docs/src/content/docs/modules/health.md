---
title: "Application health"
---

In production you are not the one watching your application: **Kubernetes**, the load
balancer and the monitoring system are. Each of them asks "are you OK?" every now and then,
and decides what to do from the answer: restart the container, stop sending it requests, wake
somebody up.

Remige answers that question for you. It checks its own modules by itself (database,
storage, cache, queue, scheduler, mail), lets you add your own checks, and gives the answer
in three forms:

- a command, `remige health`, for you and for scripts;
- three HTTP paths, `/livez`, `/readyz` and `/healthz`, for Kubernetes and monitoring;
- a small server on the same paths for the processes that have no web app: the queue worker
  and the scheduler.

```text
$ remige health
database   ok             3 ms  answers (postgresql)
storage    ok             1 ms  writes and deletes
cache      ok             0 ms  stores and reads back
queue      warning        4 ms  2 jobs failed: remige queue:failed
scheduler  ok             2 ms  4 tasks on time

Status: ready, with warnings: queue
```

## Enabling it

The module is **off** until you add `HealthProvider` to the application's providers. In a project
created with `remige new` the list is `ENABLED_PROVIDERS`, in `bootstrap/app.py`:

```python title="bootstrap/app.py"
from providers.app_provider import AppProvider
from remige import Application, HealthProvider

ENABLED_PROVIDERS = [
    HealthProvider,
    AppProvider,
]

app = Application(providers=ENABLED_PROVIDERS)
```

With `HealthProvider` you can ask for `Health`, providers can have the `health()` method,
`remige` gets the `health` command, and `health_app()` (the HTTP endpoints) and the workers'
`--health-port` work. Remige's checks only cover the modules that are on: without
`DatabaseProvider` there's no `database` check, and so on.

Without `HealthProvider`, a provider with the `health()` method stops `Application(...)` at
startup, and `health_app()` and `--health-port` stop with a message saying to add it. Health
checks are optional: `remige new --fastapi` doesn't turn them on, nor mount `/health` (how to do
it is in [section 4](#4-in-your-web-app-health_app)).

## The words, in plain terms

| Word | What it is |
|---|---|
| **check** | a quick test of one part of the app: "does the database answer?", "did the scheduler come by at 8?" |
| **outcome** | how a check went: `ok`, `warn` (it works, but look at it) or `fail` (it doesn't work) |
| **critical** | a check without which the app **cannot serve requests**: if it fails, the app is not ready |
| **probe** | the question Kubernetes asks by itself, every few seconds, to an HTTP path of the container |
| **liveness** ("are you alive?") | does the process answer, or is it stuck? If not, Kubernetes **restarts** the container |
| **readiness** ("are you ready?") | can it take requests now? If not, Kubernetes **sends it no traffic**, but doesn't restart it |
| **report** | the list of all the checks with their outcome: for you and for monitoring |

## 1. Three different questions

The most important part of this page is understanding why there are **three** questions and
not one.

| | `/livez` | `/readyz` | `/healthz` |
|---|---|---|---|
| **The question** | is the process alive? | can I send you requests? | how is everything? |
| **Who asks** | Kubernetes (`livenessProbe`) | Kubernetes (`readinessProbe`), the load balancer | you, monitoring |
| **What it looks at** | **nothing**: if it answers, it's alive | only the **critical** checks | all the checks |
| **If it goes wrong** | the container is restarted | the container leaves the traffic, until it is ready again | somebody is alerted |
| **Answer** | 200 or 503 | 200 or 503 | 200, or 503 if a check failed; with the report as JSON |

Why not check everything everywhere? Because each question has a different consequence, and
asking the wrong one does real damage.

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">Never the database in `/livez`</span>


Imagine `/livez` checks the database. The database stops for two minutes for an upgrade:
**all** the containers answer "I'm not alive", and Kubernetes restarts **all** of them.
Restarting them doesn't fix the database; on the other hand, when the database comes back
it finds all the containers starting together and connecting at the same instant. A
two-minute problem becomes a longer outage.

That's why Remige's `/livez` **checks nothing**: if the process answers, it's alive. The
restart is only for a process that is really stuck, where restarting is the only cure.

</div>
</div>

With the same stopped database, here is what the three questions answer:

| What happens | `/livez` | `/readyz` | `/healthz` |
|---|---|---|---|
| all good | 200 | 200 | 200, all `ok` |
| the database is down | 200: the process is fine | **503**: without a database it can't serve requests | 503, `database` is `fail` |
| 500 jobs queued for half an hour | 200 | 200: the API works anyway | 200, `queue` is `warn` |
| the scheduler didn't come by at 8 | 200 | 200 | 200, `scheduler` is `warn` |
| the cache doesn't answer | 200 | 200: the cache isn't critical | 503, `cache` is `fail` |
| the process is stuck | no answer → restart | no answer | no answer |

Two things to notice:

- **the queue and the scheduler never take the app out of traffic.** If the workers are
  behind, API requests work anyway: taking them out of traffic would turn a delay into an
  outage. That's why the queue and the scheduler only give **warnings** (`warn`), never
  `fail`;
- **`/healthz` can answer 503 while `/readyz` answers 200.** It's not a contradiction:
  "something is wrong" (cache down) is different from "I can't work" (database down).

## 2. Remige's checks

Remige registers the checks of the modules you use by itself. You don't write anything: if
`DatabaseProvider` is there, the database check is there, and so on.

| Check | It's there if... | Critical | What it looks at |
|---|---|---|---|
| `database` | `DatabaseProvider` is there | yes | `SELECT 1`; warns if there are migrations to run |
| `storage` | `StorageProvider` is there | yes | writes and deletes a test file |
| `cache` | `CacheProvider` is there | no | saves, reads back and deletes a key |
| `queue` | `QUEUE_DRIVER=database` | no, warnings only | late jobs, jobs stuck halfway, failed jobs |
| `scheduler` | there are a database and some tasks | no, warnings only | each task started when it should have, and the last time it went well |
| `mail` | `MAIL_DRIVER=smtp` or `failover`, and `HEALTH_MAIL=true` | no | the SMTP server answers |

The checks run **all together**, each in its own thread: the total takes as long as the
slowest, not the sum. Each one has a time limit (`HEALTH_TIMEOUT`, 5 seconds): one that
doesn't answer in time counts as failed, so a stuck database doesn't block the answer too.

### database

It connects and sends `SELECT 1`, the simplest possible query: if an answer comes back, the
database is there and accepts connections.

Then it looks at the [migrations](../database/migrations.md): if there's one in the folder not
run yet, the outcome is `warn`:

```text
database   warning        5 ms  answers, but 1 migration to run: remige migrate
```

It's a warning and not a failure: the app may work anyway, but it's the classic sign of a
deployment where `remige migrate` didn't run.

### storage

It writes a test file (`.remige-health/...`), reads it back and deletes it. It's critical
because storage is usually a disk of this pod (or mounted on this pod): if it can't write,
it's this pod's problem, and another pod can work in its place. A full disk is the typical
case.

### cache

It saves a key, reads it back and deletes it. It's not critical: without a cache the app is
slower, not stopped. It's only there if you also enabled the cache with `CacheProvider`
([Cache](cache.md#enabling-it)).

### queue

Only with the [database queue](queues.md) (`QUEUE_DRIVER=database`). It looks at three
things, and gives a warning for each:

| What | When it warns | What it usually means |
|---|---|---|
| the oldest **waiting** job | it's been waiting for more than `HEALTH_QUEUE_MAX_WAIT` seconds (300) | no worker is running, or there are too few |
| jobs **taken and never finished** | a worker took it more than `QUEUE_RETRY_AFTER` seconds ago (90) | a worker stopped halfway (restarted, out of memory, ...) |
| **failed** jobs | there's at least one in `failed_jobs` | something to look at with `remige queue:failed` |

```text
queue      warning        4 ms  the oldest job has been waiting for 14 min (limit 5 min): are the workers running?
```

A "waiting" job is one available now and not taken by anybody: the ones queued with a delay
(`delay=3600`) don't count until their time comes.

### scheduler

Only with the database and at least one [scheduled task](scheduling.md). At every run the
scheduler writes in its [table](scheduling.md#8-what-it-remembers-the-tasks-table) "I came by
at 08:00". The check does the sum backwards, task by task:

1. **when should it have started last?** For a task at `08:00`, at 10:30 the answer is
   "today at 08:00";
2. **did the scheduler come by?** If the last visit in the table is from yesterday, no:
   warning;
3. **did the last run go well?** If it `failed`, warning with the error message.

```text
scheduler  warning        3 ms  'nightly backup' was due at 2026-12-15 02:00 and the scheduler didn't come by: is schedule:run or schedule:work running?
```

A few details that avoid false alarms:

- there's a tolerance, `HEALTH_SCHEDULE_MAX_DELAY` (180 seconds): at 08:01 the 08:00 task is
  not yet expected to be recorded;
- a **just added** task doesn't warn: if it appeared after the last time it was due, it
  couldn't have started yet;
- a task with `environments("production")` is only checked in production;
- a task that never fires (`February 31st`) is not checked.

**Without a database there is no such check.** Without a shared place where the scheduler
writes "I came by", there's nothing reliable to look at: a file on one container's disk isn't
seen by another container. In that case `remige health` simply doesn't show the `scheduler`
line.

### mail

Only if you ask for it, with `HEALTH_MAIL=true`, and with `MAIL_DRIVER=smtp`. It connects to
the SMTP server and sends `NOOP` (the protocol's "are you there?"), without sending anything
and without logging in.

With `MAIL_DRIVER=failover` it checks every SMTP server in `MAIL_FAILOVER`: if they all answer
it's `ok`, if at least one answers it's `warn` (emails go out, but from the backup), if none
answers it's `fail`. The message says which one doesn't answer:
`backup.example.com:587 doesn't answer (...); smtp.example.com:587 answers`. To try a real send, with login, there's
[`remige mail:test`](mail.md#checking-delivery-remige-mailtest).

It's off by default because many external SMTP servers limit connections: a probe every 10
seconds from every pod can be enough to get you blocked.

### Events: why there's no check

There's no `events` check, on purpose. [Events](events.md) are not a separate service that
can stop:

- a **normal** listener runs in the same process, during `dispatch()`: if the app answers,
  events work;
- a **queued** listener (`ShouldQueue`) becomes a job: `queue` already checks it.

## 3. The `remige health` command

```text
$ remige health
database   ok             3 ms  answers (postgresql)
storage    ok             1 ms  writes and deletes
cache      ok             0 ms  stores and reads back
queue      warning        4 ms  2 jobs failed: remige queue:failed
scheduler  ok             2 ms  4 tasks on time

Status: ready, with warnings: queue
```

Each line: the name, the outcome (`ok`, `warning`, `FAILED`), how long it took, and a
sentence that explains. The last line sums it up:

| Last line | It means | Exit code |
|---|---|---|
| `Status: all ok` | every check is `ok` | 0 |
| `Status: ready, with warnings: queue` | something to look at, but the app works | 0 |
| `Status: ready, but not working: cache` | a **non-critical** check failed | 0 |
| `Status: NOT READY, not working: database` | a **critical** check failed | 1 |

The exit code follows the same rule as `/readyz`: 1 only if the app can't work. So
`remige health` can be used wherever a yes or no is needed (a deployment script, Docker's
`HEALTHCHECK`).

| Option | What it does |
|---|---|
| `--ready` | only the critical checks, like `/readyz` |
| `--only database,queue` | only these checks (a wrong name: it lists the existing ones and exits with 2) |
| `--json` | the report as JSON, like `/healthz` |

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

## 4. In your web app: `health_app`

`health_app(app)` is a small ASGI app with the three paths. You **mount** it inside your web
app, under the prefix you like. `remige new --fastapi` doesn't do it for you, because health
checks are optional: you need `HealthProvider` in `ENABLED_PROVIDERS` (see
[Enabling it](#enabling-it)) and these two lines in `main.py`:

```python title="main.py" hl_lines="1 7"
from remige.asgi import RemigeMiddleware, health_app


def create_api(application: Application) -> FastAPI:
    api = FastAPI(title="Shop")
    api.add_middleware(RemigeMiddleware, application=application)
    api.mount("/health", health_app(application))  # (1)
    api.include_router(router)
    return api
```

1.  From here: `/health/livez`, `/health/readyz` and `/health/healthz`. With Starlette it's
    the same: `Mount("/health", app=health_app(app))` in the `routes`.

With `DatabaseProvider`, `StorageProvider` and `HealthProvider` enabled:

```text
$ curl -i localhost:8000/health/readyz
HTTP/1.1 200 OK
content-type: application/json
cache-control: no-store

{"status": "ok", "checks": {"database": {"status": "ok", "detail": "answers (postgresql)", "duration_ms": 3, "critical": true}, "storage": {"status": "ok", "detail": "writes and deletes", "duration_ms": 1, "critical": true}}}
```

How it behaves:

- only the **last segment** of the path counts: `/health/livez`, `/api/v1/livez` and `/livez`
  are the same thing. You can mount it wherever you like;
- it answers `GET` and `HEAD`; other methods get 405;
- the checks run in a thread, so they don't stop other requests while they wait for the
  database. `/livez` answers straight away, without a thread and without checking anything;
- the answers have `cache-control: no-store`: no proxy should remember an old answer;
- if `HealthProvider` is missing, `health_app()` stops straight away and says to add it, and in
  which file.

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Outside authentication</span>


Kubernetes sends no tokens or cookies: if your app requires login on every path, leave
`/health` out. Mounted with `api.mount(...)`, `health_app` doesn't go through the FastAPI
dependencies of your endpoints, but it does go through the middleware you add to `api`.

</div>
</div>

### What shows in production

The `/healthz` report says a lot: service names, errors, sometimes an address. It's useful to
you, and it's useful to whoever is looking for a weak spot too. So:

| Where | What `/readyz` and `/healthz` show |
|---|---|
| outside production (`APP_ENV` is not `production`) | the whole report |
| in production, without a token | only `{"status": "ok"}` (or `fail`), with the same HTTP code |
| in production, with `Authorization: Bearer <HEALTH_TOKEN>` | the whole report |

The HTTP code (200 or 503) is always the right one: that's all Kubernetes needs. The detail is
for you and for monitoring, which can send the token:

```text
$ curl -H "Authorization: Bearer $HEALTH_TOKEN" https://shop.example.com/health/healthz
```

A token is generated with `python -c "import secrets; print(secrets.token_urlsafe(32))"` and
goes with the secrets, like passwords. Without `HEALTH_TOKEN`, in production the detail is
never visible over HTTP: there's still `remige health`, from the container's terminal.

## 5. Your own checks

What Remige doesn't know about, you check: an external service, a certificate about to
expire, disk space. They go in a provider's `health()` method, like tasks in the `schedule()`
method:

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

`warehouse` failed, but the app is ready: `warehouse` isn't critical. `/healthz` would answer
503, `/readyz` 200.

### `health.check()`, parameter by parameter

```text
health.check(name, target, *, critical=False, timeout=None)
```

| Parameter | What it is |
|---|---|
| `name` | the name in the report and in `remige health --only`. Two checks with the same name: error |
| `target` | **a class with a `check()` method** (created by the container: dependencies in the constructor) **or a function** (dependencies as parameters, with their type, as in [jobs](queues.md)). It can be `async` |
| `critical` | `True` if, when it fails, the app **must not receive requests**. Default `False` |
| `timeout` | maximum seconds for this check. Default: `HEALTH_TIMEOUT` (5) |

Each check runs in its own [scope](../under-the-hood/scopes.md): a `scoped` service (a
connection, for instance) is its own and is closed at the end.

### What to return

| The check... | Outcome |
|---|---|
| returns `Result.ok("sentence")` | `ok` |
| returns `Result.warn("sentence")` | `warn`: it works, but somebody should look at it |
| returns `Result.fail("sentence")` | `fail` |
| returns `None` (no `return`) | `ok` |
| raises an exception | `fail`, with the type and the first line of the message |
| doesn't answer within `timeout` | `fail`: `no answer in 3 s` |
| returns something else (`True`, a string...) | `fail`: it must return a `Result` |

The sentence (`detail`) is read by a person, maybe at 3 in the morning: write what's wrong
and, if you can, what to do. "2 jobs failed: remige queue:failed" is better than
"failed_count=2".

### Critical or not?

It's the choice that matters most, and the rule is strict: **critical only if, without that
thing, this pod can't serve any request, and another pod could**.

| The check | Critical? | Why |
|---|---|---|
| the main database | yes | without it, almost no request works |
| an external API (payments, maps) | **no** | it's the same for every pod: if it goes down, they all go down together, and the load balancer is left with no ready pods. Better an API that answers "payments unavailable" than one that doesn't answer at all |
| a certificate that expires in 10 days | no | it works today: it's a warning |
| a missing local configuration file | yes | it's this pod's problem: the others can work |

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">The critical check that switches everything off</span>


If a critical check looks at something **shared by every pod** and that something stops,
every pod becomes "not ready" at the same moment. Kubernetes takes them all out of traffic
and users see a load balancer error, instead of your "service temporarily unavailable"
page. The database is the accepted exception, because without a database the app can do
almost nothing anyway.

</div>
</div>

### Keep them fast

Kubernetes asks `/readyz` every 10 seconds, from every pod. A check should be a question, not
a job: `SELECT 1`, not `SELECT count(*) FROM orders`. If a check is expensive by nature, don't
make it critical: only `/healthz` will ask for it, much more rarely.

## 6. The worker and the scheduler: `--health-port`

`remige queue:work` and `remige schedule:work` have no web app, so they have no paths to ask.
With `--health-port` they start a small HTTP server next to their work, with the same three
paths:

```text
$ remige queue:work --health-port 8081
2026-12-14 10:00:00,101 INFO     remige.health: Health checks on :8081 (/livez, /readyz, /healthz).
2026-12-14 10:00:00,102 INFO     remige.queue: Worker started on the queues: default. Ctrl+C to stop it.
```

For a worker, though, "being alive" means something precise: **its loop is still running**.
A worker can have its process up but be stuck, for instance on a network call that never
returns. To notice it, the loop records a **heartbeat** every time it goes round, and
`/livez` looks at how old it is:

| Process | The heartbeat... | `/livez` answers 503 if... |
|---|---|---|
| `queue:work` | at every round: before taking a job, or after waiting on an empty queue | the last heartbeat is older than `QUEUE_RETRY_AFTER` + 60 seconds (150) |
| `schedule:work` | every second | the last heartbeat is older than 90 seconds |

Why exactly `QUEUE_RETRY_AFTER` + 60? While it runs a job the worker doesn't beat: a long job
is normal. But after `QUEUE_RETRY_AFTER` seconds the queue considers the job abandoned and
gives it to another worker: from then on, this worker is working on something that is no
longer its own. The extra minute is the margin. If you have jobs that take 10 minutes, raise
`QUEUE_RETRY_AFTER` (the queue needs it anyway) and the `/livez` limit follows by itself.

The other two paths:

- `/readyz` answers 503 if the loop is stopped **or** if the process is shutting down
  (`SIGTERM` arrived). A worker receives no traffic, so it matters little to Kubernetes; it's
  useful to see from outside that it's shutting down;
- `/healthz` is the full report, as in the web app: database, queue, scheduler, and yours.

The server listens on every interface (`0.0.0.0`), because Kubernetes asks from outside the
container. The rules about details in production (`HEALTH_TOKEN`) are the same as the web
app's.

## 7. In Kubernetes (GKE), step by step

### The web app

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

1.  **startupProbe**: at startup, until it answers, Kubernetes doesn't start the other two.
    Here: up to 30 attempts every 2 seconds, so one minute to start. Without it, an impatient
    `livenessProbe` could restart an app just because it's slow to start.
2.  **livenessProbe** on `/livez`: three missed answers in a row (30 seconds) and the
    container is restarted. It doesn't look at the database, so a stopped database causes no
    restarts.
3.  **readinessProbe** on `/readyz`: two 503 answers in a row and the pod leaves the traffic,
    until it answers 200 again. `timeoutSeconds` (6) must be **longer** than `HEALTH_TIMEOUT`
    (5), otherwise Kubernetes stops waiting before Remige has finished the checks.
4.  **preStop**: see below, "Shutting down".

| Field | What it means | The value here |
|---|---|---|
| `periodSeconds` | how often it asks | 10 seconds |
| `timeoutSeconds` | how long it waits for the answer | 2 for `/livez` (it does nothing), 6 for `/readyz` |
| `failureThreshold` | how many errors in a row before acting | 3 to restart, 2 to take out of traffic |

With a GKE **Ingress**, Google's load balancer also checks the pods on its own: if the pod
has an HTTP `readinessProbe`, GKE derives its check's path from it (here `/health/readyz`).
If your Ingress uses a `BackendConfig` with a `healthCheck`, put the same path there.

### Shutting down: why `preStop` is needed

When Kubernetes stops a pod (a deployment, a scale-down), it does **two things at once**: it
sends `SIGTERM` to the container and removes it from the list of pods to send traffic to. "At
once" means neither waits for the other: for a few seconds the load balancer and the other
nodes haven't heard anything yet and **keep sending requests** to a pod that, having received
`SIGTERM`, has already stopped accepting them. Those requests fail.

<!-- test: translated -->
```text
without preStop:
0 s    SIGTERM: uvicorn stops accepting requests
0-5 s  the load balancer doesn't know yet and sends requests → errors  ✗

with preStop sleep 10:
0 s    preStop: the pod sleeps, and meanwhile keeps serving normally
0-5 s  the load balancer and the nodes remove the pod from the list
10 s   SIGTERM: uvicorn finishes the requests in flight and exits; no new ones arrive  ✓
```

The solution actually used on GKE is the one in the YAML: a `preStop` that **waits** a few
seconds before `SIGTERM`. `terminationGracePeriodSeconds` (40) must cover the wait (10) plus
the time to finish the requests in flight. Since Kubernetes 1.30 you can also write
`preStop: {sleep: {seconds: 10}}`, without needing the `sleep` command in the image.

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">Why `/readyz` isn't enough, on its own</span>


It comes naturally to think: on `SIGTERM`, `/readyz` answers 503 and Kubernetes stops
sending traffic. It doesn't work, for two reasons: Kubernetes already takes the pod out of
traffic when it stops it, without waiting for the probe (the problem is only that it takes
a few seconds to tell everyone); and uvicorn, on `SIGTERM`, stops accepting requests
straight away, so it wouldn't even answer the probe. That's why Remige doesn't try tricks
on the web server's `SIGTERM`: the right fix lives in the YAML.

</div>
</div>

### The queue worker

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
      terminationGracePeriodSeconds: 120   # more than the longest job: it finishes the current one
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

For a worker the `livenessProbe` is enough: it receives no traffic, so the `readinessProbe`
isn't needed. Port 8081 doesn't need to be exposed in a `Service`: only the kubelet asks for
it, inside the node.

### The scheduler

| How you run it | Probes |
|---|---|
| a **CronJob** with `schedule:run` every minute | none: each container lives a few seconds. If a run fails, Kubernetes records it in the Job; if the scheduler stops running, the `scheduler` check of `/healthz` notices |
| a **Deployment** with `schedule:work` | a `livenessProbe`, like the worker: `["remige", "schedule:work", "--health-port", "8081"]` and `httpGet: {path: /livez, port: 8081}` |

In both cases the `scheduler` check (in the web app and in `remige health`) tells you whether
the tasks really started: it's the only way to notice a CronJob suspended by mistake, or a
scheduler that was never switched on.

## 8. With Docker and Docker Compose

Docker has its own check, `HEALTHCHECK`: a command run inside the container at intervals.
`remige health --ready` is made for it: it exits with 1 only if the app is not ready.

```dockerfile title="Dockerfile"
HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
  CMD ["remige", "health", "--ready"]
```

Each time, `remige health` loads the application from scratch: it costs a few hundred
milliseconds, which is fine every 30 seconds. To check more often, ask the HTTP path with a
program that's in the image (`python:*-slim` images have no `curl`):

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

`urlopen` raises an exception for a 503 answer, so the command exits with an error and Docker
marks the container as `unhealthy`.

## 9. In tests

`Health` is requested like any service. A test that goes through every check is a good smoke
test: the app starts and its services answer.

```python
from remige.modules.health import Health


def test_the_application_is_ready(app: Application) -> None:
    report = app.resolve(Health).run()
    assert report.ready, report.to_dict()
```

For a check of your own, create the class with fake dependencies and call `check()`, as for
any other class:

```python
from remige.modules.health import Result


def test_payments_warns_if_the_gateway_doesnt_answer() -> None:
    class GatewayDown:
        def ping(self) -> bool:
            return False

    assert Payments(GatewayDown()).check() == Result.fail("the gateway doesn't answer")
```

## Reference

### Functions

| Function | Async | What it does |
|---|---|---|
| `health_app(application)` | — | from `remige.asgi`: an ASGI app with `/livez`, `/readyz` and `/healthz`, to mount in your web app ([details](#4-in-your-web-app-health_app)) |
| `Health(app, timeout=5.0)` | — | the list of checks and what runs them. `HealthProvider` creates it (with `HEALTH_TIMEOUT`): you ask the container for it |
| `health_of(app)` | — | the application's `Health`; `ConfigError` if `HealthProvider` is missing |
| `health.check(name, target, *, critical=False, timeout=None)` | — | adds a check and returns `health`; a name already there: `ValueError` ([details](#healthcheck-parameter-by-parameter)). There's no async version: an `async` `target` is added the same way, and runs in its own thread |
| `health.run(only=None, *, critical_only=False)` | — | runs the checks, all together, and returns a `Report`. `only`: only these names (an unknown one: `ValueError`); `critical_only`: only the critical ones |
| `health.drain()` | — | records that the process is shutting down: from then on `/readyz` answers 503 |
| `Result.ok(detail="")` | — | it works |
| `Result.warn(detail)` | — | it works, but look at it: it never takes the app out of traffic |
| `Result.fail(detail)` | — | it doesn't work |
| `Report.named(status)` | — | the names of the checks with that outcome, e.g. `report.named("warn")` |
| `Report.to_dict(details=True)` | — | the report as a dictionary, for JSON; with `details=False` only `{"status": ...}` |

### Fields and properties

| What | What it is |
|---|---|
| `health.checks` | the registered checks: `{name: Check}` |
| `health.timeout` | the default time limit, in seconds (`HEALTH_TIMEOUT`) |
| `health.draining` | `True` after `drain()` |
| `report.checks` | the list of `CheckResult`, in the order the checks were added |
| `report.status` | `fail` if a check failed, `warn` if one warns, otherwise `ok` |
| `report.ready` | `True` if no **critical** check failed |
| `CheckResult` | `name`, `status`, `detail`, `duration_ms`, `critical` |
| `Result` | `status` (`ok`, `warn` or `fail`) and `detail` |

### The HTTP answers

| Path | 200 | 503 | Body |
|---|---|---|---|
| `/livez` | the process (or the worker's loop) is alive | the worker's loop is stuck | `{"status": "ok"}` |
| `/readyz` | no critical check failed | a critical one failed, or the process is shutting down | the report of the critical ones only (in production: with the token) |
| `/healthz` | no check failed (warnings are fine) | at least one check failed | the full report (in production: with the token) |
| anything else | — | — | 404 |

## Settings

| Setting | Default | What it does |
|---|---|---|
| `HEALTH_TIMEOUT` | `5` | maximum seconds for a check; beyond that, it counts as failed |
| `HEALTH_TOKEN` | — | in production, whoever sends `Authorization: Bearer <token>` sees the details of `/readyz` and `/healthz` |
| `HEALTH_QUEUE_MAX_WAIT` | `300` | seconds beyond which a waiting job is "late" |
| `HEALTH_SCHEDULE_MAX_DELAY` | `180` | seconds of tolerance before saying a scheduler task didn't start |
| `HEALTH_MAIL` | `false` | `true` to check the SMTP server too |

A wrong value (`HEALTH_TIMEOUT=x`, `HEALTH_MAIL=maybe`) stops the startup with a clear message,
like the settings of the other modules, even if the check that uses it isn't there.

## Commands

| Command | What it does |
|---|---|
| `remige health [--ready] [--only NAMES] [--json]` | runs the checks; exits with 1 if a critical check fails |
| `remige queue:work --health-port PORT` | the worker, with `/livez`, `/readyz` and `/healthz` on that port |
| `remige schedule:work --health-port PORT` | the scheduler, with the same paths |

## What's not included

- **A history.** Checks say how things are now. For charts over time you need your monitoring
  system, which asks `/healthz` and remembers.
- **Metrics** (Prometheus, OpenTelemetry). Health is a yes or no with an explanation; numbers
  (requests per second, job duration) are another job.
- **The scheduler check without a database.** Without a place shared by every container where
  the scheduler writes "I came by", there's nothing reliable to look at.
