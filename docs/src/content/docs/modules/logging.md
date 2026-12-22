---
title: "Logging"
---

The log is **always on**: Remige configures the Python standard library's `logging` from the
settings, and you can ask for it in the constructor like any other service, without enabling
anything.

```python title="app/services/orders.py"
import logging


class Orders:
    def __init__(self, log: logging.Logger) -> None:
        self.log = log

    def confirm(self, order_id: int) -> None:
        self.log.info("Order %d confirmed", order_id)
```

| Ask for | Scope | Provider |
|---|---|---|
| `logging.Logger` | `app_singleton` | none: always on |

It is a real `logging.Logger`: `debug`, `info`, `warning`, `error`, `exception`, with the `%s`
and `%d` placeholders (better than f-strings: the text is built only if the line is actually
written).

```text
2026-12-11 09:15:02,114 INFO     shop: Order 42 confirmed
```

Besides the logger, Remige gives you one function, in `remige`:

| Function | Async | What it does |
|---|---|---|
| `current_trace_id()` | — | the `trace_id` of the request, job, task or command in progress, the same as in the log lines; `None` outside a unit of work ([details](#the-trace-id-in-your-code-current_trace_id)) |

## Always on

When it's created, the `Application` connects two loggers to the terminal (the standard output):

- **the application logger**, the one you get with `logging.Logger`, named after `APP_NAME`;
- **Remige's logger**, `remige`, with its children: `remige.mail`, `remige.queue`,
  `remige.schedule`.

So the lines of Remige show up too, with date, level and name, even in a project just created
with `remige new` or started with `uvicorn main:api`. The emails of `MAIL_DRIVER=log`, for
example, are written in the terminal:

```text
2026-12-15 10:00:00,001 INFO     shop: Email (not sent, MAIL_DRIVER=log)
  From:       noreply@shop.com
  To:         ada@example.com
  Subject:    Welcome!
```

The terminal is only the starting point: with `LOG_CHANNELS` the log can also, or instead, go
to a file, one per day (see [Where the log goes](#where-the-log-goes-the-channels)).

There is no `LogProvider`: the log needs no provider. (Projects created before 0.1.0b1 may
still list it: remove it, it no longer exists.)

## A complete example

A service asks for the logger in its constructor, and the application uses it: nothing to
configure, and the lines come out in the terminal.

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

The line has the date, the level and the logger's name, which is `APP_NAME`. The `debug` line
isn't there: `LOG_LEVEL=INFO` shows only `INFO` and the levels above. Without `LOG_LEVEL`, in
development you see it too:

```text
2026-12-11 09:15:02,113 DEBUG    shop: Checking the stock of order 42
2026-12-11 09:15:02,114 INFO     shop: Order 42 confirmed
```

In a project `APP_NAME` and `LOG_LEVEL` go in `.env` (see [Settings](#settings)).

## Using your own logging

If you already configure Python's `logging` yourself, Remige steps aside: the lines, its own and
the application's, go to your configuration, **once**. It doesn't matter whether you configure
it before or after creating the `Application`:

```python
import logging

logging.basicConfig(level=logging.INFO, format="%(levelname)s [%(name)s] %(message)s")
```

```text
INFO [shop] Order 42 confirmed
```

The same happens with a `dictConfig` on the root logger, with a library that configures it for
you, and with pytest (see [In tests](#in-tests)).

To give the services a logger of your own instead, register it like any service:

```python
app.instance(logging.Logger, logging.getLogger("shop.orders"))
```

## Settings

| Setting | Default | What it does |
|---|---|---|
| `LOG_NAME` | `APP_NAME`, or `app` | the name of the application logger |
| `LOG_LEVEL` | `DEBUG`; `INFO` with `APP_ENV=production` | the minimum level: `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` |
| `LOG_CHANNELS` | `console`; `file` if `LOG_FILE` is set | where the log goes: `console`, `file`, `daily`, `null` ([the channels](#where-the-log-goes-the-channels)) |
| `LOG_FILE` | none | the file of the `file` and `daily` channels |
| `LOG_RETENTION_DAYS` | `14` | how many days of files `daily` keeps, today included |
| `LOG_FORMAT` | `text` | `text`, `json`, or a format of your own ([the format](#the-format-text-or-json)) |

They apply to the application logger and to Remige's. A wrong `LOG_LEVEL` stops startup:
`Invalid LOG_LEVEL 'VERBOSE'. Allowed: DEBUG, INFO, WARNING, ERROR, CRITICAL.`

Without `LOG_LEVEL` the level follows `APP_ENV`; if you set `LOG_LEVEL`, it always wins:

| In `.env` | Level | What you see |
|---|---|---|
| no `LOG_LEVEL`, `APP_ENV=local`, `APP_ENV=testing` or no `APP_ENV` | `DEBUG` | everything, details included |
| no `LOG_LEVEL`, `APP_ENV=production` | `INFO` | the events and the problems, without the details |
| `LOG_LEVEL=WARNING` (any `APP_ENV`) | `WARNING` | what `LOG_LEVEL` says |

Every `APP_ENV` other than `production` counts as development.

<div class="tabset">
<div class="tablist" role="tablist">
<button role="tab" id="tg1-t0" aria-selected="true" aria-controls="tg1-p0">Development, fewer lines</button>
<button role="tab" id="tg1-t1" aria-selected="false" aria-controls="tg1-p1" tabindex="-1">Production, only the problems</button>
<button role="tab" id="tg1-t2" aria-selected="false" aria-controls="tg1-p2" tabindex="-1">Production, read by a program</button>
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

## Where the log goes: the channels

A **channel** is a place the log writes to. You choose them with `LOG_CHANNELS`, separated by
commas:

| Channel | Where it writes | When you need it |
|---|---|---|
| `console` | the terminal (the standard output) | always in development; in Docker, Kubernetes and systemd, which collect the terminal |
| `file` | always the same file, `LOG_FILE` | when another program (e.g. `logrotate`) already manages the files |
| `daily` | one file per day, with the date in the name, and deletes the old ones | on a server without containers, to keep the logs on disk without them growing forever |
| `null` | nowhere | a command-line tool that must stay quiet |

Without `LOG_CHANNELS` the log goes to the terminal, or to `LOG_FILE` if you set it: an older
`.env` keeps working as it is.

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">No log file</span>


It's the default: without `LOG_CHANNELS` and without `LOG_FILE` the log goes only to the
terminal, and Remige creates no file. If you want to spell it out, `LOG_CHANNELS=console`.
Watch out for a `LOG_FILE` left in `.env`: on its own it turns on the `file` channel. If
you'd rather keep the line, leave it empty: `LOG_FILE=` counts as not written.

</div>
</div>

### Several channels together

```ini title=".env"
LOG_CHANNELS=console,daily
LOG_FILE=storage/logs/app.log
```

Every line goes both to the terminal and to today's file, `storage/logs/app-2026-12-15.log`.

### The level of a channel

After the channel name, with a colon, you can write its **minimum level**: the channel writes
the lines from that level up. A channel without a level uses `LOG_LEVEL`.

```ini title=".env"
LOG_LEVEL=INFO
LOG_CHANNELS=console,daily:WARNING
LOG_FILE=storage/logs/app.log
```

| Line | Terminal (`INFO`, from `LOG_LEVEL`) | Today's file (`WARNING`) |
|---|---|---|
| `DEBUG` | no | no |
| `INFO` | yes | no |
| `WARNING` | yes | yes |
| `ERROR` | yes | yes |
| `CRITICAL` | yes | yes |

The terminal shows the whole story, the file keeps only what needs a look, and stays small. An
error more serious than the minimum level always gets in: there's no way to lose a `CRITICAL`
by forgetting it.

A channel's level can also be **lower** than `LOG_LEVEL`: with `LOG_LEVEL=WARNING` and
`LOG_CHANNELS=console,daily:DEBUG` the terminal shows only the problems and the file keeps every
detail, for when you need to dig.

### The terminal: `console`

```ini title=".env"
LOG_CHANNELS=console
```

Every line goes to the standard output, the terminal of whoever started the process. It's the
default, so you only write it to spell it out, or together with other channels
(`LOG_CHANNELS=console,daily`). Docker, Kubernetes and systemd collect the terminal of every
process: there, it's the only channel you need ([which one to choose](#which-one-to-choose)).

### Always the same file: `file`

```ini title=".env"
LOG_CHANNELS=file
LOG_FILE=/var/log/shop/app.log
```

Every line is added at the end of `/var/log/shop/app.log`, and Remige never renames or deletes
it: the file grows until someone else takes care of it. That's what `logrotate` is for. Remige
keeps the file open, so tell `logrotate` to empty it with `copytruncate` instead of moving it:
after a move, Remige would go on writing in the moved file.

```text title="/etc/logrotate.d/shop"
/var/log/shop/app.log {
    daily
    rotate 14
    compress
    missingok
    copytruncate
}
```

If you don't need `logrotate`, use `daily`: it does the same on its own.

### One file per day: `daily`

```ini title=".env"
LOG_CHANNELS=daily
LOG_FILE=storage/logs/app.log
LOG_RETENTION_DAYS=30
```

`LOG_FILE` gives the name, `daily` adds the date to it:

<!-- test: translated -->
```text
storage/logs/
├── app-2026-11-16.log
├── app-2026-11-17.log
├── ...
└── app-2026-12-15.log    ← today
```

- **One file per day**, with the lines of that day: after 20 days you have 20 files. At
  midnight the new lines go to the next day's file.
- **`LOG_RETENTION_DAYS` days, today included** (default `14`): older files are deleted on
  their own, at startup and at every change of day. With `14`, if today is December 15, the
  oldest one left is from December 2.
- **A day without lines doesn't create the file.**
- **Only `daily`'s files are deleted**, the ones named `app-YYYY-MM-DD.log`: the other files in
  the folder stay where they are.
- **Several processes can write together**: the web server with several workers,
  `queue:work`, `schedule:work`. No file gets renamed: at midnight each one opens the next
  day's file, without stepping on the others' toes.
- **The folder of `LOG_FILE` is created** if it's missing, with `file` too.

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Reading the log files</span>


In containers the log doesn't go to a file: you read it with `docker compose logs -f web`
and `kubectl logs -f deployment/web`, and with systemd with `journalctl -u shop -f`. The
files of the `file` and `daily` channels, instead, are read with the usual tools, with
nothing from Remige. In the examples `$(date +%F)` is today's date, the one in the name of
the `daily` file.

=== "Linux and macOS"

    ```console
    $ tail -n 50 storage/logs/app-$(date +%F).log         # today's last 50 lines
    $ tail -f storage/logs/app-$(date +%F).log            # listening for new ones (Ctrl+C to quit)
    $ cat storage/logs/app-*.log | tail -n 50             # the last 50, also from the days before
    $ grep -A 20 ERROR storage/logs/app-2026-12-15.log    # the errors, with the 20 lines after
    ```

=== "With `LOG_FORMAT=json`"

    ```console
    $ tail -n 50 storage/logs/app-$(date +%F).log | jq -r '"\(.timestamp) \(.severity_text) \(.body)"'
    $ tail -f storage/logs/app-$(date +%F).log | jq -r --unbuffered '"\(.timestamp) \(.severity_text) \(.body)"'
    $ jq -c 'select(.severity_number >= 13)' storage/logs/app-*.log      # WARNING and above
    $ jq -r 'select(.severity_text == "ERROR") | .body, (.attributes["exception.stacktrace"] // empty)' storage/logs/app-$(date +%F).log
    $ jq -c 'select(.trace_id == "4bf92f3577b34da6a3ce929d0e0e4736")' storage/logs/app-*.log
    ```

    The first two give readable lines, the third only the problems, the fourth the errors
    with their traceback, the last every line of
    [a piece of work](#following-a-piece-of-work-trace_id-and-span_id).

=== "Windows (PowerShell)"

    ```powershell
    PS> Get-Content "storage\logs\app-$(Get-Date -Format yyyy-MM-dd).log" -Tail 50
    PS> Get-Content "storage\logs\app-$(Get-Date -Format yyyy-MM-dd).log" -Tail 20 -Wait
    PS> Select-String -Path storage\logs\app-2026-12-15.log -Pattern ERROR -CaseSensitive -Context 0,20
    PS> Get-Content storage\logs\app-2026-12-15.log | ConvertFrom-Json | Where-Object severity_number -ge 13
    ```

    `-Wait` keeps listening like `tail -f`; the last line is for `LOG_FORMAT=json`.

Three things to know:

- **`tail` counts the lines of the file**, and an error with its traceback takes more than
  one. To see it whole, `grep -A` with a big enough number, or `LOG_FORMAT=json`, where every
  log line is one line of the file.
- **`tail -f` follows the file it opened.** After midnight `daily` writes to the next day's
  file: run the command again, and `$(date +%F)` picks up the new date.
- **`app-*.log` is already in time order**, because the date in the name is year-month-day.

</div>
</div>

### No log: `null`

```ini title=".env"
LOG_CHANNELS=null
```

No line is written anywhere: for a command-line tool that must stay quiet, or for a script
whose output is read by another program. `null` can't go with other channels. If a `remige`
command fails, the error still reaches the standard error
([a command that fails](#a-remige-command-that-fails)).

### Which one to choose

<div class="tabset">
<div class="tablist" role="tablist">
<button role="tab" id="tg2-t0" aria-selected="true" aria-controls="tg2-p0">Development</button>
<button role="tab" id="tg2-t1" aria-selected="false" aria-controls="tg2-p1" tabindex="-1">Docker or Kubernetes</button>
<button role="tab" id="tg2-t2" aria-selected="false" aria-controls="tg2-p2" tabindex="-1">Server with systemd</button>
<button role="tab" id="tg2-t3" aria-selected="false" aria-controls="tg2-p3" tabindex="-1">Server without containers</button>
</div>
<div role="tabpanel" id="tg2-p0" aria-labelledby="tg2-t0">


Nothing: the log goes to the terminal, with every detail.

</div>
<div role="tabpanel" id="tg2-p1" aria-labelledby="tg2-t1" hidden>


```ini
APP_ENV=production
```

The log stays on the terminal: `docker compose logs` and `kubectl logs` read it from there,
and the platform keeps and rotates it for you. A file inside the container would vanish
with the container. If a collector reads the cluster's logs (Loki, Datadog, your cloud's
logs), add `LOG_FORMAT=json`.

</div>
<div role="tabpanel" id="tg2-p2" aria-labelledby="tg2-t2" hidden>


```ini
APP_ENV=production
```

The terminal here too: systemd collects it in the journal, and you read it with
`journalctl -u shop`.

</div>
<div role="tabpanel" id="tg2-p3" aria-labelledby="tg2-t3" hidden>


```ini
APP_ENV=production
LOG_CHANNELS=console,daily:WARNING
LOG_FILE=/var/log/shop/app.log
LOG_RETENTION_DAYS=30
```

The terminal for whoever watches the process, one file per day with the last month's
problems.

</div>
</div>

### Configuration errors

A wrong channel stops startup, before any file is opened, like a wrong `LOG_LEVEL`:

| In `.env` | Error |
|---|---|
| `LOG_CHANNELS=cosole` | `LOG_CHANNELS: invalid channel 'cosole'. Allowed: console, file, daily, null.` |
| `LOG_CHANNELS=console,daily:NOTICE` | `LOG_CHANNELS: invalid level 'NOTICE' for daily. Allowed: DEBUG, INFO, WARNING, ERROR, CRITICAL.` |
| `LOG_CHANNELS=daily`, without `LOG_FILE` | `LOG_CHANNELS contains daily: set LOG_FILE, the file to write to (e.g. LOG_FILE=storage/logs/app.log).` |
| `LOG_CHANNELS=console,console:ERROR` | `LOG_CHANNELS: the channel console appears twice.` |
| `LOG_CHANNELS=null,console` | `LOG_CHANNELS: null turns the log off, it can't go with other channels.` |
| `LOG_RETENTION_DAYS=0` | `LOG_RETENTION_DAYS must be at least 1 (today's file).` |

Case and spaces don't matter: `Console, daily:warning` is fine. An empty `LOG_` setting
(`LOG_LEVEL=`, `LOG_FILE=`) counts as not written: it uses its default. Python's short names
`WARN` and `FATAL` are fine too, and mean `WARNING` and `CRITICAL`.

If you use [your own logging](#using-your-own-logging), the channels stay quiet like the
terminal: the lines go to your configuration.

## The format: text or JSON

`LOG_FORMAT` decides how each line is written, in every channel:

| `LOG_FORMAT` | For whom | A line |
|---|---|---|
| `text` (the default) | for you, reading | `2026-12-15 08:00:03,412 ERROR    remige: Command newsletter:send failed: timeout` |
| `json` | for a program that collects the logs | `{"timestamp": "2026-12-15T08:00:03.412+01:00", "severity_text": "ERROR", ...}` |
| a format of your own | for you, your way | what you write, e.g. `%(levelname)s [%(name)s] %(message)s` |

**Choose `json` when a program reads your logs**: Grafana Loki, Datadog, Elastic, your cloud's
logs, an agent like Vector or Fluent Bit. If you read them yourself (the terminal,
`journalctl`, the day's file), stay on `text`.

### A line in JSON

A log line is a JSON line. Here it's "opened up" to read it better:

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

The names are [OpenTelemetry](https://opentelemetry.io/docs/specs/otel/logs/data-model/)'s, the
open standard for logs that those tools already know:

| Field | What it holds |
|---|---|
| `timestamp` | date and time, with the time zone |
| `severity_text` | the level: `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` |
| `severity_number` | the level as a number, to filter "from here up": `DEBUG` 5, `INFO` 9, `WARNING` 13, `ERROR` 17, `CRITICAL` 21 |
| `body` | the message |
| `attributes` | the details: who wrote the line (logger, function, file, line, thread), [Remige's fields](#remiges-fields), [your fields](#your-fields-extra) and, if there is one, the error with the traceback |
| `resource` | who the program is: `service.name` (`LOG_NAME`, or `APP_NAME`), `deployment.environment.name` (`APP_ENV`) and the process number |
| `trace_id`, `span_id` | the story and the piece of work the line belongs to ([below](#following-a-piece-of-work-trace_id-and-span_id)); outside a unit of work they're not there |

The traceback is **inside the line**, in the `exception.stacktrace` field: an error is one line,
not ten. `resource` tells projects and environments apart when everyone's logs end up in the
same place.

### Remige's fields

Every line Remige writes carries, besides the text, its **fields**: the job, the task, the
email, how long it took. In `text` they don't show; in `json` they go to `attributes`, and with
them you filter and chart without reading the text:

```json
{"severity_text": "INFO", "body": "Job SendMail: done in 120 ms",
 "attributes": {"logger": "remige.queue", ...,
   "event.name": "remige.job.done",
   "remige.job.name": "SendMail", "remige.job.id": 1234, "remige.job.queue": "default",
   "remige.job.attempt": 1, "remige.job.duration_ms": 120}}
```

- **`event.name` says what happened**, with a name that doesn't change: `remige.job.done`,
  `remige.mail.sent`. The text of the line can change (a word fixed, one day another
  language); `event.name` doesn't. An alert or a chart should be built on `event.name`, not on
  the text.
- **Remige's fields start with `remige.`**, so they don't clash with
  [yours](#your-fields-extra): an `extra={"job": ...}` of yours stays yours.
- **Durations are numbers in milliseconds** (`duration_ms`): they add up, and give averages
  and percentiles.
- **Never email addresses**: of the recipients there's the number, not who they are.

**The worker** (`remige.queue`, [Queues](queues.md)):

| `event.name` | When | Fields |
|---|---|---|
| `remige.worker.started` | the worker starts | `remige.worker.queues`: the queues, e.g. `["mail", "default"]` |
| `remige.job.started` | a job starts (`DEBUG`) | `remige.job.name`, `remige.job.id`, `remige.job.queue`, `remige.job.attempt` |
| `remige.job.done` | a job is done | the same, and `remige.job.duration_ms` |
| `remige.job.retry` | a job failed and will be retried | the same, and `remige.job.duration_ms`, `remige.job.max_tries`, `remige.job.retry_in_s` |
| `remige.job.failed` | a job failed at the last attempt | the same, and `remige.job.duration_ms`, `remige.job.max_tries` |
| `remige.job.unreadable` | a job in the queue can't be read | `remige.job.id`, `remige.job.queue` |
| `remige.job.failed_hook_error` | the job's `failed()` raises an exception | `remige.job.name` |
| `remige.worker.stopping` | Ctrl+C or `SIGTERM` arrives | none |
| `remige.worker.stopped` | the worker exits | `remige.worker.processed`: how many jobs it ran |

**The scheduler** (`remige.schedule`, [Scheduling](scheduling.md#9-logs-and-errors)):

| `event.name` | When | Fields |
|---|---|---|
| `remige.scheduler.started`, `remige.scheduler.stopping`, `remige.scheduler.stopped` | `schedule:work` starts, gets Ctrl+C or `SIGTERM`, exits | none |
| `remige.scheduler.idle` | `schedule:run` has nothing to do this minute (`DEBUG`) | none |
| `remige.task.started` | a task starts (`DEBUG`) | `remige.task.name`, `remige.task.schedule`: when it runs, e.g. `0 8 * * 1` |
| `remige.task.done`, `remige.task.failed` | a task is done, or failed | the same, and `remige.task.duration_ms` |
| `remige.task.skipped` | a task was skipped (`DEBUG`) | the same, and `remige.task.skip_reason` |
| `remige.task.lock_not_renewed`, `remige.task.lock_lost` | the lock of a running task was not renewed, or was lost (`WARNING`) | `remige.task.name`, `remige.task.schedule` |

**The emails** (`remige.mail`, [Mail](mail.md#in-the-log)):

| `event.name` | When | Fields |
|---|---|---|
| `remige.mail.sent` | sent with SMTP | `remige.mail.subject`, `remige.mail.transport`, `remige.mail.duration_ms`, `remige.mail.recipients`: how many recipients |
| `remige.mail.saved` | saved to a file (`MAIL_DRIVER=file`) | `remige.mail.subject`, `remige.mail.file` |
| `remige.mail.logged` | written to the log (`MAIL_DRIVER=log`) | `remige.mail.subject` |
| `remige.mail.cancelled` | stopped by a `MailSending` listener | `remige.mail.subject` |
| `remige.mail.failover` | a failover server doesn't answer | `remige.mail.subject`, `remige.mail.transport` |
| `remige.mail.refused` | the server refuses some recipients | `remige.mail.subject`, `remige.mail.refused`: how many |

The email's subject is in the text of the line and in the fields: **don't put personal data in
it** ("Hi Mario, your order…"), because it would end up in the log.

**The rest**:

| `event.name` | When | Fields |
|---|---|---|
| `remige.command.failed` | a `remige` command fails | `remige.command.name`, e.g. `newsletter:send` |
| `remige.error.unhandled` | an error nobody handles stops the program or a thread | `thread.name` (always there) |
| `remige.service.close_failed` | a service raises an exception while closing | `remige.service.name` |
| `remige.service.not_closed` | a service with an async close can't be closed here | `remige.service.name` |
| `remige.health.listening` | the `--health-port` health checks are on | `remige.health.port` |
| `remige.config.unknown_setting` | a setting's name looks like one of Remige's, misspelled (`WARNING`, [details](../getting-started/configuration.md#settings-are-checked-at-startup)) | `remige.config.setting`: the name, never the value |

### Following a piece of work: `trace_id` and `span_id`

A user subscribes: the web request writes its lines, queues the email, and the worker, in
another process, writes its own. With 50 subscriptions a minute those lines mix with the others.
To keep them together, every JSON line has two more fields:

```json
{"body": "New user subscribed", "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736", "span_id": "00f067aa0ba902b7", ...}
{"body": "Job SendMail: running", "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736", "span_id": "b7ad6b7169203331", ...}
{"body": "Job SendMail: failed (attempt 1 of 3, 5012 ms), retrying in 60 s: timeout", "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736", "span_id": "b7ad6b7169203331", ...}
{"body": "Job SendMail: running", "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736", "span_id": "e1c2d3f405a6b7c8", ...}
{"body": "Job SendMail: done in 120 ms", "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736", "span_id": "e1c2d3f405a6b7c8", ...}
```

- **`trace_id` is the whole story**: the same from the request to the job's last line, even if
  the job runs in another process and a minute later. The next subscription has another
  `trace_id`.
- **`span_id` is the piece of the story**: the request has its own, every attempt of the job its
  own. So you know whether a line was written by the request, the first attempt or the second.

In the tool you filter by `trace_id` and see only that story, from start to end. Tracing tools
(Grafana Tempo, Jaeger, Datadog APM) also use `span_id`, to show each line under its piece.

**You don't have to do anything**: Remige creates the ids on its own for every **unit of work**.

| Unit of work | `trace_id` | `span_id` |
|---|---|---|
| a web request ([`RemigeMiddleware`](web.md#what-the-middleware-does)) | new; if the `traceparent` header arrives, it continues that story | new |
| a queued job ([Queues](queues.md)) | the one of whoever queued it (a request, a task, a command) | new at every attempt |
| a scheduled task ([Scheduling](scheduling.md)) | new at every run | new |
| a `remige` command | new at every command | new |
| a script, the application's startup | none: the line doesn't have these fields | none |

A job inherits the story of whoever queues it: a task that queues 100 emails ties all 100 to
itself. With `QUEUE_DRIVER=sync` the job runs right away, but still has its own piece.

**Where it lives.** During the work the trace is in memory, in a Python context variable (like
Remige's scope): each request has its own, and when the work ends it's gone. When the work queues
a job, the `trace_id` is saved inside the job, in the queue table: the worker reads it back from
there, even hours later, in another process, at every attempt. No migration is needed; a job
queued before this version starts a new story.

**A story is a piece of work, not a user.** If Ada subscribes and five minutes later changes the
password, those are two requests, so two `trace_id`s. To see everything Ada did, add their
identifier yourself with [`extra`](#your-fields-extra) and filter by it:

```python
self.log.info("Password changed", extra={"user_id": user.id})
```

**`traceparent`.** It's the HTTP header of the
[W3C Trace Context](https://www.w3.org/TR/trace-context/) standard, used by OpenTelemetry,
Datadog, load balancers and cloud services:

```text
traceparent: 00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01
```

If another service, or your load balancer, sends it with the request, the request continues its
story: the logs of the two services have the same `trace_id`. A wrong header isn't an error: the
request starts a new story, as the standard asks.

**In the text format** the two fields don't show. In a [format of your own](#a-format-of-your-own)
you add them with `%(trace_id)s` and `%(span_id)s`; outside a unit of work they're empty:

```ini title=".env"
LOG_FORMAT=%(asctime)s [%(trace_id)s] %(levelname)s %(name)s: %(message)s
```

```text
2026-12-15 10:00:03,412 [4bf92f3577b34da6a3ce929d0e0e4736] INFO remige.queue: Job SendMail: done in 120 ms
```

### The trace id in your code: `current_trace_id()`

`current_trace_id()` returns the `trace_id` of the work in progress, the same as the log lines.
Shown to the user, it takes you straight to the lines of that story: the user sends you the id,
you search for it in the log.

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

- It works in endpoints, in the services they call, in jobs, tasks and commands.
- Outside a unit of work (a script, the startup) it returns `None`.
- It works in the handlers of **your** exceptions (`@api.exception_handler(PaymentRefused)`),
  but **not** in the generic one for 500 errors (`@api.exception_handler(Exception)`): FastAPI
  and Starlette run it outside all middlewares, when Remige's request is already over, and there
  `current_trace_id()` is `None`.

### The trace and threads

The trace follows the work on its own inside `async def`, in `asyncio` tasks, in FastAPI and
Starlette `def` endpoints (which run in a thread) and with `asyncio.to_thread`. **A thread you
start yourself** (`threading.Thread`, `ThreadPoolExecutor`) starts without it: its lines have no
`trace_id`. If you need it, start it with a copy of the context:

```python
import contextvars
import threading

context = contextvars.copy_context()
threading.Thread(target=context.run, args=(import_file, path)).start()
```

Two requests running together never mix: each has its own trace, even in the same process.

### Your fields: `extra`

With `extra`, the `logging` parameter, you add to the line the data you need to find it again:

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

In the tool you search for `order_id = 42` and find all the lines of that order, without
searching the text.

- In `text` the `extra` fields don't show: you can always pass them, even if today the log is
  text.
- A value JSON doesn't know (a date, a `Decimal`) becomes text: `"2026-12-15"`.
- Some names are already used by `logging` and can't be passed: `message`, `msg`, `args`,
  `name`, `levelname` and the other
  [`LogRecord` fields](https://docs.python.org/3/library/logging.html#logrecord-attributes).
  Python raises a `KeyError` (`Attempt to overwrite 'name' in LogRecord`) when the line is
  written: pick a name of your own (`order_id`, not `name`).
- **No personal data** (emails, names, addresses): a log is read by many and kept for long. An
  identifier (`customer_id`) is enough to find the rest.

### Reading the JSON with the tools

Remige writes JSON lines to the terminal or to a file; bringing them to the tool is the job of
its collector (the Datadog agent, Promtail or Grafana Alloy for Loki, the OpenTelemetry
Collector), which reads the containers' terminal or the files. Each tool needs configuring
once:

<div class="tabset">
<div class="tablist" role="tablist">
<button role="tab" id="tg3-t0" aria-selected="true" aria-controls="tg3-p0">Grafana Loki</button>
<button role="tab" id="tg3-t1" aria-selected="false" aria-controls="tg3-p1" tabindex="-1">Datadog</button>
<button role="tab" id="tg3-t2" aria-selected="false" aria-controls="tg3-p2" tabindex="-1">OpenTelemetry Collector</button>
</div>
<div role="tabpanel" id="tg3-p0" aria-labelledby="tg3-t0">


LogQL's `json` filter turns every field into a label: nested levels are joined with `_`,
and dots become `_` (`attributes` → `remige.job.name` becomes
`attributes_remige_job_name`).

```text
{app="shop"} | json | attributes_event_name="remige.job.done" and attributes_remige_job_duration_ms > 2000
```

The jobs that took more than 2 seconds. With `| line_format "{{.body}}"` you see only the
message. The whole story of a subscription:
`{app="shop"} | json | trace_id="4bf92f3577b34da6a3ce929d0e0e4736"`.

</div>
<div role="tabpanel" id="tg3-p1" aria-labelledby="tg3-t1" hidden>


The agent reads the JSON lines on its own, and every field is searchable right away:
`@attributes.event.name:remige.job.failed`. To have Datadog recognize message, level, date
and service, add these "remappers" to the logs pipeline, once:

| Remapper | Field |
|---|---|
| Message remapper | `body` |
| Status remapper | `severity_text` |
| Date remapper | `timestamp` |
| Service remapper | `resource.service.name` |

</div>
<div role="tabpanel" id="tg3-p2" aria-labelledby="tg3-t2" hidden>


The `filelog` receiver reads the files (or the containers' terminal) with a `json_parser`.
The field names are already OpenTelemetry's: you only need to say which field is what.

| In Remige's line | In the OpenTelemetry record |
|---|---|
| `timestamp` | the timestamp (ISO 8601 format, with the time zone) |
| `severity_number`, `severity_text` | the severity (the numbers are already the standard's) |
| `body` | the body |
| `attributes` | the attributes |
| `resource` | the resource |
| `trace_id`, `span_id` | the trace id and the span id |

The details are in the documentation of the
[filelog receiver](https://github.com/open-telemetry/opentelemetry-collector-contrib/tree/main/receiver/filelogreceiver).

</div>
</div>

Remige doesn't send the logs straight to the tools (the OTLP protocol): it writes them, and the
collector carries them. It's the recommended setup: if the tool doesn't answer, the collector
retries, and the application doesn't slow down.

### A format of your own

If `text` doesn't suit you, write your own with the
[`logging` fields](https://docs.python.org/3/library/logging.html#logrecord-attributes):

```ini title=".env"
LOG_FORMAT=%(levelname)s [%(name)s] %(message)s
```

```text
ERROR [remige] Command newsletter:send failed: timeout
```

A format that isn't `text`, `json` or a `logging` format with at least one `%(...)s` field
stops startup. So a typo doesn't fill the log with lines that are all the same:

```text
Invalid LOG_FORMAT 'jsn'. Allowed: text, json, or a logging format (e.g. %(levelname)s %(message)s).
```

`text` and `json` can also be written in
capitals.

## Who else writes to the log

- `LogTransport` (with `MAIL_DRIVER=log`) writes emails to the application log; `remige.mail`
  gets the emails sent, saved by `MAIL_DRIVER=file` or stopped by a listener, the failover
  servers that don't answer and the refused recipients ([Email](mail.md#in-the-log)).
- `remige.queue` gets the worker's story: start, every job, stop ([Queues](queues.md));
  `remige.schedule` the scheduler's: start, every task, stop
  ([Scheduling](scheduling.md#9-logs-and-errors)). Running at `DEBUG`, done at `INFO`, problems at `WARNING`
  or `ERROR`.
- `remige.health` gets the health-check port of `--health-port`.
- Errors when closing resources at the end of a scope go to the `remige` logger.

## Errors with the traceback

Inside an `except`, `log.exception(...)` adds the traceback:

```python
try:
    self.payments.charge(customer, amount)
except PaymentDeclined:
    self.log.exception("Payment declined for %s", customer)
    return False
```

Write the error where you **handle** it. If instead you raise it again with `raise`, don't write
it: whoever receives it writes it (the worker, the web server, `remige`), and you would see it
twice.

## Errors nobody handles

An exception travels up from a function to its caller, until someone stops it with an `except`.
If it reaches the top without anyone stopping it, Remige writes it to the log, in the `remige`
logger, with the traceback. So no error stays out of the log, and none ends up there twice:

| Where | Who writes the error |
|---|---|
| a queued job | the worker: `Job X: failed ...` ([Queues](queues.md)) |
| a scheduled task | the scheduler: `Task X: failed ...` ([Scheduling](scheduling.md#9-logs-and-errors)) |
| a web request | the web server (uvicorn), with the 500 response |
| your `except` | you, if you need to, with `log.exception(...)` |
| a `remige` command | `remige`: `ERROR` |
| a script or program of yours | Remige: `CRITICAL`, the program stops |
| a thread | Remige: `ERROR`, the rest of the program goes on |

### A `remige` command that fails

```text
$ remige newsletter:send
2026-12-15 08:00:03,412 ERROR    remige: Command newsletter:send failed: smtp (smtp.example.com:587): timeout
```

A Remige error (`MailError`, `ConfigError`, ...) has a
message that already says what to do: one line. Any other error (a bug, the database) also has
the traceback, to find the spot. `remige` exits with code `1` and closes the services, as
always.

If the terminal isn't among the [channels](#where-the-log-goes-the-channels), the line goes to
the file, and whoever ran the command sees on the terminal where to look. With `daily`, today's
file:

```text
$ remige newsletter:send
Command failed: the details are in the log (storage/logs/app-2026-12-15.log).
```

With your own `logging` the line goes there, and the terminal only says `Command failed: the
details are in the log.`: Remige doesn't know where you write.

If no channel writes the line (`LOG_CHANNELS=null`, or a channel from `CRITICAL`), the message
goes to the standard error, so that a failed command never stays without an explanation:

```text
$ remige newsletter:send
Command failed: smtp (smtp.example.com:587): timeout
```

The errors that come **before** the application exists stay a message on the standard error,
`Error: ...`: `remige` run outside a project, or a `.env` that doesn't work (e.g. a wrong
`LOG_LEVEL`). There the log isn't on yet.

### A script, a thread

In a program of yours (`python send.py`), an error nobody handles stops the program. Python
would print the bare traceback on the standard error; with an `Application` created, it ends up
in the log:

```text
$ python send.py
2026-12-15 12:40:02,118 CRITICAL remige: Unhandled error, the program stops: smtp (smtp.example.com:587): timeout
Traceback (most recent call last):
  File "send.py", line 12, in <module>
    mailer.send(email)
  ...
remige.modules.mail.errors.MailError: smtp (smtp.example.com:587): timeout
```

`CRITICAL` because the program stops. A thread that dies because of an error is `ERROR`
(`Unhandled error in thread "name": ...`): the rest of the program goes on.

It works with Python's hooks for unhandled errors, `sys.excepthook` and `threading.excepthook`,
which Remige sets when the `Application` is created:

- it sets them only if they are still Python's: a hook of yours, or of a tool like Sentry, stays
  as it is;
- Ctrl+C (`KeyboardInterrupt`) isn't an error: it stays as before;
- the traceback shows up once, in the log.

## In tests

pytest configures `logging` to capture the lines, so Remige steps aside and `caplog` sees them
all, the application's and Remige's:

```python
import pytest


def test_confirm_writes_to_the_log(app: Application, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("INFO"), app.scope():
        app.resolve(Orders).confirm(42)
    assert "Order 42 confirmed" in caplog.text
```
