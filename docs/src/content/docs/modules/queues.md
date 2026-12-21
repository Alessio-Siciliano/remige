---
title: "Queues and jobs"
---

Some work is slow: sending an email through an SMTP server, generating a PDF, calling another
company's API, resizing a picture. If it happens during a request, the user waits, and if the
other server is down the request fails.

A **queue** moves that work **out of the request**: the request writes "this needs doing" and
answers straight away; a separate process, the **worker**, picks the work up and does it,
retrying if something goes wrong.

```python
queue.push(SendInvoice(order_id=7))   # takes a millisecond: the invoice goes out in the background
```

## Enabling it

The module is **off** until you add `QueueProvider` to the application's providers. In a project
created with `remige new` the list is `ENABLED_PROVIDERS`, in `bootstrap/app.py`:

```python title="bootstrap/app.py"
from providers.app_provider import AppProvider
from remige import Application, QueueProvider

ENABLED_PROVIDERS = [
    QueueProvider,
    AppProvider,
]

app = Application(providers=ENABLED_PROVIDERS)
```

With `QueueProvider` you can ask for `Queue`, chosen by `QUEUE_DRIVER` (`sync` by default:
jobs run right away, without a worker), and `remige` gets `queue:work`, `queue:table`,
`queue:failed`, `queue:retry`, `queue:forget`, `queue:flush` and `make:job`. With
`QUEUE_DRIVER=database` you also need `DatabaseProvider`: without it, startup stops and says
so.

## Functions

| Function | Async | What it does |
|---|---|---|
| `push(job, *, delay=0, queue=None)` | `push_async` | puts `job` on the queue: `delay` in seconds (or a `timedelta`), `queue` the queue's name. Inside a transaction, only after the commit. `push_async` is needed with `QUEUE_DRIVER=sync` and an `async def handle` job ([details](#2-pushing-a-job)) |
| `Job.failed(error)` | — | yours to override: called once, after the last attempt, with the last exception. It can be `async def` |
| `Job.should_retry(error)` | — | yours to override: `False` and the job fails at once, without the attempts left. By default `True` |
| `FakeQueue(default_queue="default")` | — | for tests: records the jobs in the `pushed` list (job, queue and delay) instead of running them |
| `FakeQueue.jobs(job_class)` | — | the recorded jobs of that class, to inspect them |
| `FakeQueue.assert_pushed(job_class, where=None, *, queue=None)` | — | checks that at least one was pushed (with `where`, one for which it returns `True`; with `queue`, on that queue) |
| `FakeQueue.assert_pushed_times(job_class, times)` | — | checks that exactly `times` were pushed |
| `FakeQueue.assert_not_pushed(job_class)` | — | checks that none was pushed |
| `FakeQueue.assert_nothing_pushed()` | — | checks that no job at all was pushed |

## The words, in plain terms

| Word | What it is |
|---|---|
| **job** | a piece of work to do later: a dataclass with the **data** (the fields) and the **code** (`handle()`) |
| **queue** | the list of jobs waiting. There can be several, with names: `default`, `emails`, `reports`... |
| **push** | put a job in the queue: `queue.push(job)` |
| **worker** | the process that takes the jobs from the queue, one at a time, and runs them: `remige queue:work` |
| **driver** | where the queue lives: `sync` (no queue, the job runs at once) or `database` (a table) |
| **failed job** | a job that has used up all its attempts: it is kept aside, to look at and retry |

An everyday comparison: a restaurant. The waiter (the request) takes the order and leaves a
ticket at the kitchen (**push**); the tickets wait in line (the **queue**); the cook (the
**worker**) prepares them one after another. The waiter doesn't stand by the stove waiting: they go
back to the tables.

## A complete example

With `QUEUE_DRIVER=sync` (the default) there is no worker to start: the job runs at once,
**but exactly as the worker would run it**, in a scope of its own and after passing through
the queue's format. It is the setting for development, and it lets you write the code now and
switch to a database queue later without rewriting the jobs or listeners.

The example puts a job in the queue and launches an [event](events.md) whose listener has
`queued = True`: they both end up in the queue. Copy it into `app.py` and run it with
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

1.  A stand-in for a real mail service, so the example prints instead of sending.
2.  A **job**: a `@dataclass` that inherits from `Job`. Its fields are the data saved in the
    queue.
3.  Class attributes **without a type annotation** are options, not data: here, up to 3
    attempts, waiting 10 s and then 60 s between them. (`sync` runs the job only once: the
    attempts are the worker's job.)
4.  The dependencies are **parameters of `handle()`**, with their type: the worker resolves
    them when it runs the job, like the container does with constructors.
5.  A listener that runs in the queue: see [Events](events.md#6-in-the-background-queued).
6.  In a real project this is `QUEUE_DRIVER=sync` in `.env`; `sync` is also the default.

```text
push the job:
  [email to ada@example.com] here is the invoice for order 7
dispatch the event:
  [email to bob@example.com] welcome!
done
```

- After `push the job:`, `queue.push(...)` sends `SendInvoice` through the queue format and
  runs it immediately in its own scope. The invoice line appears before `queue.push` returns.
- After `dispatch the event:`, `Events.dispatch(...)` sees `queued = True` on `SendWelcome`
  and wraps the listener in a job. The sync queue runs that job before `dispatch` returns.
- By the time the script prints `done`, both jobs have finished. There is no work left for a
  separate process.

With the [database queue](#in-production-the-queue-in-the-database) your script prints only
`push the job:`, `dispatch the event:` and `done`: the two emails are sent later by
`remige queue:work`, in another process, and their lines appear in its terminal.

This example can't show it as it is, for two reasons:

- it sets `sync` in the code (`Config(...)`) and doesn't register `DatabaseProvider`, so
  editing `.env` alone changes nothing;
- the worker has to import the job, the event and the listener, and it can't import them from
  the script started with `python app.py` (`__main__`). Remige stops you at `push`:

```text
PayloadError: job: SendInvoice is defined in the running script (__main__): another process (the
worker, another pod) couldn't import it. Move it to a module, e.g. app/.
```

In a project they live in a module, such as `app/jobs.py`: the next section shows the setup.

## In production: the queue in the database

With `QUEUE_DRIVER=database` the jobs are saved in a table and a worker runs them. You need
the database module (`DatabaseProvider`) and four steps, done once:

```text
$ remige queue:table                       # 1. the migration for the jobs and failed_jobs tables
Created: database/migrations/2026_12_11_172901_create_jobs_table.py
Next: remige migrate
$ remige migrate                           # 2. creates the tables
Migrated: 2026_12_11_172901_create_jobs_table
$ echo "QUEUE_DRIVER=database" >> .env     # 3. turns on the real queue
$ remige queue:work                        # 4. starts the worker (and leaves it running)
2026-12-11 17:29:01,204 INFO     remige.queue: Worker started on the queues: default. Ctrl+C to stop it.
```

From now on `push` writes a row in `jobs` and returns. The worker, in another terminal (or
another container), runs the jobs and writes them in the log, in the `remige.queue` logger:

```text
2026-12-11 17:29:11,018 DEBUG    remige.queue: Job SendInvoice: running
2026-12-11 17:29:11,034 INFO     remige.queue: Job SendInvoice: done in 16 ms
2026-12-11 17:29:11,035 DEBUG    remige.queue: Job SendInvoice: running
2026-12-11 17:29:11,035 WARNING  remige.queue: Job SendInvoice: failed (attempt 1 of 3, 0 ms), retrying in 30 s: SMTP timeout
2026-12-11 17:29:11,036 DEBUG    remige.queue: Job SendWelcomeEmail (UserRegistered): running
2026-12-11 17:29:11,045 INFO     remige.queue: Job SendWelcomeEmail (UserRegistered): done in 9 ms
```

Each job is a `DEBUG` line when it starts, an `INFO` line when it's done, a `WARNING` if it
fails and will be retried, an `ERROR` if it fails at the last attempt, with the traceback. In
production the level is `INFO` ([Logging](logging.md#settings)): you see the start, the jobs
done, the problems and the stop, without the "running" lines.

Once the database queue is set up, the job, listener and calls to the queue stay the same.

### The jobs are signed: `APP_KEY`

A row of `jobs` names a class (`app.jobs:SendInvoice`) and its fields, and the worker imports
that class and runs it. Whoever can write into the table (a database account shared with
another program, an old backup put back, an SQL injection somewhere else) could make the worker
import a module and run a class of their choice.

So `push` **signs** every job with `APP_KEY`. This is the row of `SendInvoice(order_id=7)`:

```text
v1.udDynVuuAnACp_zTfCrfuMqILcQ-cnRSDljJ3qMLeRM.{"__remige__":"dataclass","class":"app.jobs:SendInvoice","fields":{"order_id":7}}
```

- `v1.` and the code up to the next dot are the **signature**: it is computed from the JSON and
  from `APP_KEY`. Without the key nobody can compute it, and changing even one character of
  the JSON makes it wrong.
- After it, the JSON stays readable: you can still look at the table. Signed doesn't mean
  encrypted, so don't put secrets in the fields of a job.

The worker checks the signature **before reading anything**. A job that isn't signed, or was
changed after it was queued, is never read (no module is imported): the worker writes an
`ERROR` and moves it among the [failed jobs](#6-failed-jobs).

```text
2026-12-11 17:29:21,512 ERROR    remige.queue: Job #12: unreadable: the job's signature doesn't match: it was changed after it was queued, or signed with a key that is no longer in APP_KEY or APP_PREVIOUS_KEYS.
```

Even with a valid signature, the worker checks two more things:

- the class must be a `Job`: a signed text naming another class is never built;
- a [queued listener](events.md#6-in-the-background-queued) runs only if it is still a
  listener of that event in `listen`.

What it means for you:

- **`APP_KEY` is required** with `QUEUE_DRIVER=database`. `remige new` already wrote it in
  `.env`; without it the application stops at startup:

  ```text
  ConfigError: QUEUE_DRIVER=database signs the jobs it saves with APP_KEY. APP_KEY is missing, the key for signing and encrypting: create it with remige key:generate (or set it in the environment variables).
  ```

- **Every process uses the same `APP_KEY`**: the API that pushes the jobs, the worker that
  runs them, the scheduler, every pod. With a different key the worker refuses the jobs.
- **Changing the key** with [`remige key:generate --rotate`](security.md#6-changing-the-key)
  breaks nothing: the old key goes to `APP_PREVIOUS_KEYS` and the jobs already queued still run.
  Remove it from there once the queue no longer holds jobs queued before the change.

<div class="callout warning" role="note">

**Upgrading from a version before 0.1.0b1.** The jobs queued by an older version aren't signed:
after the upgrade they would end up among the failed jobs with "the job isn't signed". Before
upgrading, empty the queue: stop what pushes new jobs, let the worker finish with
`remige queue:work --stop-when-empty`, and retry (`remige queue:retry`) the failed jobs you
still want. Then upgrade.

</div>

## 1. Writing a job

`remige make:job` creates the file in `app/jobs/` (setting `JOBS_PATH`):

```text
$ remige make:job SendInvoice
Created: app/jobs/send_invoice.py
```

A job is a **dataclass** that inherits from `Job`, with a `handle()` method:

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
            return                     # the order has been deleted in the meantime: nothing to do
        mailer.send(Message(to=order["email"], subject="Your invoice", text="..."))
```

1.  **Data**: annotated fields, saved in the queue. Fields with a default value are allowed.
2.  **Options**: class attributes without annotation (they are not saved, they belong to the
    class). See [Attempts](#4-attempts-backoff-and-failed).
3.  **Dependencies**: parameters of `handle()`, resolved in a scope opened for the job. The
    `Connection` is a new one, and closed at the end.

Rules for `handle()`:

- every parameter needs a type (the worker uses it to find the service); a parameter with a
  default value is passed only if its type is registered in the container;
- it can be `async def handle(...)`: the worker awaits it;
- to make the job fail, raise an exception: the worker records it and decides whether to try
  again.

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Write jobs that can run twice</span>


The queue promises that every job runs **at least once**, not exactly once: if the worker
stops halfway (a deployment, a crash), or the job runs longer than
[`QUEUE_RETRY_AFTER`](#5-the-worker-queuework), the job is run again. Write `handle()` so that
a second run does no damage: check before acting ("has this invoice already been sent?"), use
`INSERT ... ON CONFLICT`, and so on.

</div>
</div>

## 2. Pushing a job

Ask for `Queue` in the constructor:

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
        self.queue.push(SendInvoice(order_id=order_id))                         # as soon as possible
        self.queue.push(AskForReview(order_id=order_id), delay=timedelta(days=3)) # in 3 days
        self.queue.push(UpdateReports(month="2026-12"), queue="reports")       # on another queue
```

| Argument | What it does |
|---|---|
| `job` | the job, an instance of the dataclass |
| `delay=` | seconds (or a `timedelta`) before the job can start; ignored by `sync` |
| `queue=` | the queue's name; without it, the job's `queue` attribute, or `QUEUE_NAME` (`default`) |

**Inside a transaction the job is queued after the commit.** In the example above, if
`pay()` ends with a rollback, no invoice is queued: the worker would not find the order paid.
Outside a transaction, it is queued at once.

In `async` code there is `await queue.push_async(...)`, with the same arguments. It is
needed with `QUEUE_DRIVER=sync` and a job with `async def handle` (a plain `push` would raise
`AsyncResourceError` telling you so); with the `database` driver both work.

## 3. What can go in a job

The fields of the job are saved in the queue as **JSON** (Remige doesn't use `pickle`: a
queue never runs code it finds in a table). `push` checks them straight away, so an error
shows up where you push, not in the worker.

| Allowed | Examples |
|---|---|
| `None`, `bool`, `int`, `float`, `str` | `42`, `"ada@example.com"` |
| `list`, `tuple`, `dict` with `str` keys | `[1, 2, 3]`, `{"lang": "en"}` |
| `datetime`, `date`, `time`, `timedelta` | `date(2026, 12, 1)` |
| `Decimal`, `UUID`, `bytes` | `Decimal("19.90")` |
| an `Enum` | `Status.PAID` |
| another dataclass, with these types | `Address(city="Turin", zip="10100")` |

| Not allowed | Why |
|---|---|
| connections, files, sockets, `Mailer` and other services | they only make sense in the process that created them: ask for them in `handle()` |
| functions, lambdas | they are code, not data |
| classes defined inside a function | the worker cannot import them |

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Pass ids, not rows</span>


`SendInvoice(order_id=7)`, not `SendInvoice(order=order_dict)`. The job reads the order
when it runs, so it sees the data **as it is then**, not as it was a minute (or three
days) earlier.

</div>
</div>

The job's class must be in a module the worker can import (`app/jobs/send_invoice.py`), not
in `__main__` or inside a function: the worker is another process, and finds the class by its
name. (`sync` and the test fake run in the same process, so they also accept classes from the
script you are running, like the example at the top of the page.)

## 4. Attempts, backoff and `failed()`

| Attribute | Default | What it does |
|---|---|---|
| `tries` | `1` | how many times to run the job before declaring it failed |
| `backoff` | `0` | seconds to wait before trying again; a list for each attempt: `[10, 60, 300]` (the last value holds for the following ones) |
| `queue` | `QUEUE_NAME` | the queue the job goes in |

```python title="app/jobs/call_partner_api.py"
@dataclass
class CallPartnerApi(Job):
    order_id: int

    tries = 5
    backoff = [10, 60, 300]   # 10 s, 1 min, then 5 min between the others
    queue = "partners"

    def handle(self, client: PartnerClient) -> None:
        client.notify(self.order_id)          # an exception = a failed attempt

    def failed(self, error: BaseException) -> None:
        print(f"order {self.order_id}: the partner never answered ({error})")
```

`failed(error)` is called **once**, after the last attempt, with the last exception: the place
to warn someone, or mark the order. It can be `async def`. The job then ends up among the
[failed jobs](#6-failed-jobs).

**Not every error deserves another attempt.** A server that doesn't answer may be back in a
minute; wrong data will still be wrong in an hour. `should_retry(error)` decides: if it returns
`False` the job isn't retried, even with attempts left, and goes straight to `failed()` and the
failed jobs. By default it always returns `True`.

```python title="app/jobs/call_partner_api.py"
@dataclass
class CallPartnerApi(Job):
    order_id: int

    tries = 5
    backoff = [10, 60, 300]

    def handle(self, client: PartnerClient) -> None:
        client.notify(self.order_id)

    def should_retry(self, error: BaseException) -> bool:
        # 4xx: the request is wrong, retrying won't help; network and 5xx: it may work soon
        return not (isinstance(error, PartnerError) and 400 <= error.status < 500)
```

The job for queued emails (`SendMail`, from `mailer.queue()`) uses it this way: it retries a
server that's down, not an address that doesn't exist (see [Mail](mail.md#errors)).

## 5. The worker: `queue:work`

```text
remige queue:work [--queue QUEUES] [--sleep SECONDS] [--once] [--stop-when-empty]
                  [--max-jobs N] [--max-time SECONDS] [--health-port PORT]
```

| Option | What it does |
|---|---|
| `--queue emails,default` | the queues to serve, **in order of priority**: a job in `emails` always goes before one in `default` (default: `QUEUE_NAME`) |
| `--sleep 3` | seconds to wait when the queue is empty, before looking again |
| `--once` | runs one job and exits |
| `--stop-when-empty` | exits when there is nothing left to do (useful in scripts and in CI) |
| `--max-jobs 1000` | exits after this many jobs |
| `--max-time 3600` | exits after this many seconds |
| `--health-port 8081` | answers `/livez`, `/readyz` and `/healthz` on this port, for Kubernetes probes ([details](health.md#6-the-worker-and-the-scheduler---health-port)) |

The worker runs the jobs **one at a time**, each in a scope of its own (its own connection,
its own `scoped` services), as if it were a request. A job's exception does not stop the
worker: it is recorded and the worker moves on to the next one. The same goes for a job that
ends the process (`sys.exit()`, also in a module it imports) or is cancelled
(`asyncio.CancelledError`): for the worker it's an error like any other, with its attempts.

**Stopping it gracefully.** With `Ctrl+C` or `SIGTERM` (what Docker, Kubernetes and systemd
send) the worker **finishes the job in progress**, then exits:

```text
^C
2026-12-11 18:02:40,512 INFO     remige.queue: Stop requested: finishing the current job.
2026-12-11 18:02:40,530 INFO     remige.queue: Worker stopped: 12 jobs run.
```

**In the JSON log.** With [`LOG_FORMAT=json`](logging.md#the-format-text-or-json) every line
of the worker also carries its fields: `event.name` (`remige.job.done`, `remige.job.retry`,
`remige.job.failed`, ...), the job's name, its number, the queue, the attempt and the duration
in milliseconds.

```json
{"severity_text": "INFO", "body": "Job SendInvoice: done in 16 ms",
 "attributes": {..., "event.name": "remige.job.done", "remige.job.name": "SendInvoice",
   "remige.job.id": 42, "remige.job.queue": "default", "remige.job.attempt": 1,
   "remige.job.duration_ms": 16}}
```

So in Grafana or Datadog you find "the `SendInvoice` jobs that failed today" or "the average
time of each job" without reading the text. All the fields are in the
[log's table](logging.md#remiges-fields).

A job carries the [`trace_id`](logging.md#following-a-piece-of-work-trace_id-and-span_id) of
whoever queued it: filtering by that id you see the request and its job together, even if they
run in different processes. Every attempt has its own `span_id`.

**More workers.** To do more work at the same time, start more workers (more processes, or
more replicas). With PostgreSQL each job goes to only one worker (`FOR UPDATE SKIP LOCKED`).
With SQLite, which writes one thing at a time, one worker is the right number.

**`QUEUE_RETRY_AFTER`** (default 90 seconds). If a worker dies in the middle of a job (the
machine is switched off, the process is killed), the job stays "taken". After
`QUEUE_RETRY_AFTER` seconds it becomes available again, and another worker runs it. Set it
**longer than your slowest job**, otherwise a job that is still running would be started a
second time. The time is each worker's clock: with workers on several servers, keep their
clocks in sync (NTP, already on in almost every machine and Kubernetes cluster).

If it happens anyway, the two workers don't get in each other's way: every time a worker takes
a job it gets its own reservation, and when the first one finishes late its reservation is no
longer valid. It doesn't delete the job, put it back or move it among the failed jobs (that is
up to the second worker, whose attempt may still succeed), and it doesn't call `failed()`. It
writes a warning, so you know `QUEUE_RETRY_AFTER` is too short:

```text
WARNING  remige.queue: Job SendInvoice: it took longer than QUEUE_RETRY_AFTER (90 s) and another worker took it again: this worker leaves the job to that one, so it may run twice. Set QUEUE_RETRY_AFTER longer than the slowest job.
```

A job that kills the worker every time (it fills the memory, it crashes Python) would come
back for ever. It doesn't: every time a worker takes a job counts as an attempt, even if it
never finishes. When a worker takes it again with no attempts left, the job goes among the
[failed jobs](#6-failed-jobs) without running, and `failed()` is called:

```text
ERROR    remige.queue: Job SendInvoice: failed for good: attempt 3 of 3 never finished: the worker stopped in the middle (it was killed or ran out of memory) or the job took longer than QUEUE_RETRY_AFTER. It isn't tried again.
```

## 6. Failed jobs

A job that has used up its attempts goes to the `failed_jobs` table, with the error. Nothing
is lost:

```text
$ remige queue:failed
#1     2026-12-11 17:29:17  default    SendInvoice
       ConnectionError: the invoicing service is not answering

1 failed job. To retry them: remige queue:retry <id> (or: all)
```

| Command | What it does |
|---|---|
| `remige queue:failed` | lists the failed jobs, with the error |
| `remige queue:retry 1 4 7` | puts those jobs back in the queue (with their attempts starting again) |
| `remige queue:retry all` | puts all of them back |
| `remige queue:forget 1` | deletes one failed job |
| `remige queue:flush` | deletes all failed jobs |

The usual sequence: a partner's service is down for an hour, the jobs fail; when it is back,
`remige queue:retry all`.

These commands, like `queue:work`, need `QUEUE_DRIVER=database`; with `sync` they say so and
exit with code 1.

## 7. `sync` or `database`?

| | `sync` | `database` |
|---|---|---|
| where the job runs | at once, in the process that pushes it | in the worker, in another process |
| who waits | whoever calls `push` | nobody |
| `delay` | ignored | respected |
| `tries`, `backoff`, `failed()` | no: an error reaches whoever calls `push` | yes |
| what you need | nothing | the tables (`queue:table`, `migrate`) and `remige queue:work` running |
| when to use it | development, small scripts | production |

Even with `sync` the job passes through JSON and back: a field that cannot be saved gives an
error already in development, not on the day you switch to `database`.

## 8. Running the worker in production

The worker is a long-running process, like the web server: it must start with the system,
be restarted if it stops, and be **restarted after every deployment** (it loads your code once,
at startup).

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
    build: .                                   # the same image as the web server
    command: remige queue:work --queue emails,default
    env_file: .env
    restart: unless-stopped
    stop_grace_period: 2m                      # time to finish the job in progress
```

</div>
<div role="tabpanel" id="tg1-p1" aria-labelledby="tg1-t1" hidden>


```yaml title="worker.yaml"
apiVersion: apps/v1
kind: Deployment
metadata:
  name: worker
spec:
  replicas: 2                                  # with PostgreSQL
  selector:
    matchLabels: {app: worker}
  template:
    metadata:
      labels: {app: worker}
    spec:
      terminationGracePeriodSeconds: 120       # time to finish the job in progress
      containers:
        - name: worker
          image: registry.example.com/my-project:1.4.0
          command: ["remige", "queue:work", "--max-time", "3600", "--health-port", "8081"]
          envFrom:
            - secretRef: {name: my-project-env}
          livenessProbe:                         # is the loop still running?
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
<span class="title">`--max-jobs` and `--max-time`</span>


With a supervisor that restarts the worker (all three above do), `--max-time 3600` or
`--max-jobs 1000` make the worker exit now and then and start again fresh: a simple
defence against slow memory leaks in libraries.

</div>
</div>

The grace period (`stop_grace_period`, `terminationGracePeriodSeconds`, `TimeoutStopSec`)
should be longer than your slowest job, like `QUEUE_RETRY_AFTER`: it is the time the worker is
given to finish what it is doing before being killed.

## 9. In tests: `FakeQueue`

`FakeQueue` records the jobs instead of running them: the test checks that the right job
was queued, with the right data.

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

The assertions are in [the table of functions](#functions).

Like the real queue, `FakeQueue` respects transactions (a rollback, no job) and checks that
the data can be saved.

The job itself is tested by calling `handle()` with fake dependencies:

```python
def test_send_invoice(db: Connection) -> None:
    db.table("orders").insert({"id": 7, "email": "ada@example.com"})
    mailer = FakeMailer()
    SendInvoice(order_id=7).handle(db, mailer)
    assert mailer.sent_to("ada@example.com")
```

## Settings

| Setting | Default | What it does |
|---|---|---|
| `QUEUE_DRIVER` | `sync` | `sync` (runs at once) or `database` (a table and a worker) |
| `APP_KEY` | none | required with `database`: it [signs the jobs](#the-jobs-are-signed-app_key); every process needs the same one |
| `QUEUE_NAME` | `default` | the queue of jobs that don't name one, and the one `queue:work` serves |
| `QUEUE_TABLE` | `jobs` | the jobs table |
| `QUEUE_FAILED_TABLE` | `failed_jobs` | the failed jobs table |
| `QUEUE_RETRY_AFTER` | `90` | seconds after which a job taken by a worker that never finished it is available again |
| `JOBS_PATH` | `app/jobs` | the folder of `make:job` |

## Commands

| Command | What it does |
|---|---|
| `remige make:job NAME [--path FOLDER]` | creates a job in `JOBS_PATH` |
| `remige queue:table [--path FOLDER]` | creates the migration for the `jobs` and `failed_jobs` tables |
| `remige queue:work [options]` | starts the worker ([options](#5-the-worker-queuework)) |
| `remige queue:failed` | lists the failed jobs |
| `remige queue:retry ID... \| all` | puts failed jobs back in the queue |
| `remige queue:forget ID` | deletes a failed job |
| `remige queue:flush` | deletes all the failed jobs |
