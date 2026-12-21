---
title: "Task scheduling"
---

Some work has to happen **at fixed times**: a backup every night at 2, a report every Monday
at 8, clearing expired sessions every 15 minutes. The classic way is the server's *crontab*,
with one line per task. It works, but the list lives on the server: it is not in the
repository, nobody reviews it, and it gets lost when the server changes.

With the scheduler the list is **in your code**, in a provider:

```python
def schedule(self, schedule: Schedule) -> None:
    schedule.command("db:export backup.sql").daily_at("02:00")
    schedule.call(CleanExpiredSessions).every_fifteen_minutes()
    schedule.job(SendWeeklyReport()).weekly_on("monday", "08:00")
```

and on the server there is a **single** entry, which never changes: "every minute, run
`remige schedule:run`". Remige looks at the list and starts whatever is due in that minute.

## Enabling it

The module is **off** until you add `ScheduleProvider` to the application's providers. In a project
created with `remige new` the list is `ENABLED_PROVIDERS`, in `bootstrap/app.py`:

```python title="bootstrap/app.py"
from providers.app_provider import AppProvider
from remige import Application, DatabaseProvider, ScheduleProvider

ENABLED_PROVIDERS = [
    DatabaseProvider,
    ScheduleProvider,
    AppProvider,
]

app = Application(providers=ENABLED_PROVIDERS)
```

With `ScheduleProvider` the providers' `schedule()` method is read, and `remige` gets
`schedule:run`, `schedule:work`, `schedule:list`, `schedule:table` and `schedule:prune`.
Without it, a provider with the `schedule()` method stops `Application(...)` at startup with a
message saying to add `ScheduleProvider` (otherwise the tasks would never run, silently).

`DatabaseProvider` isn't required, but it's needed for `without_overlapping()` and for the
scheduler to remember its runs (the `schedule:table` table); `schedule.job(...)` also needs
`QueueProvider`.

## Functions

| Function | Async | What it does |
|---|---|---|
| `Schedule(environment="local", timezone=None)` | — | the list of tasks. Remige creates it and passes it to the providers' `schedule()`; in tests ask for it with `app.resolve(Schedule)` |
| `command(line)` | — | adds a `remige` command with its arguments, as you'd type it: `command("db:export backup.sql")` |
| `call(target)` | — | adds a class with `handle()` (created by the container) or a function; it can be `async` |
| `job(job, *, queue=None)` | — | adds a [job](queues.md): at the scheduled time it goes on the queue (`queue`: which one) and a worker runs it |
| `due(now)` | — | the tasks that start in the minute of `now`, in the order they're written |
| `Task.cron(expression)` | — | when, as a cron expression: `cron("*/10 8-18 * * 1-5")` |
| `Task.every_minute()` | — | every minute (also without any frequency) |
| `Task.every_two_minutes()`, `every_five_minutes()`, `every_ten_minutes()`, `every_fifteen_minutes()`, `every_thirty_minutes()` | — | every 2, 5, 10, 15, 30 minutes |
| `Task.hourly()` | — | at the start of every hour |
| `Task.hourly_at(minute)` | — | every hour, at that minute |
| `Task.every_two_hours()`, `every_six_hours()` | — | every 2 or 6 hours, on the hour |
| `Task.daily()` | — | every day at midnight |
| `Task.daily_at(at)` | — | every day at that time: `daily_at("02:30")` |
| `Task.at(at)` | — | the time, for the days chosen with the other methods: `mondays().at("08:00")` |
| `Task.twice_daily(first=1, second=13)` | — | twice a day, at the start of those hours |
| `Task.weekly()` | — | every Sunday at midnight |
| `Task.weekly_on(day, at="00:00")` | — | every week, on that day and at that time |
| `Task.monthly()` | — | the 1st of the month at midnight |
| `Task.monthly_on(day=1, at="00:00")` | — | every month, on that day and at that time |
| `Task.yearly()` | — | January 1 at midnight |
| `Task.days(*days)` | — | only those days of the week, by name (`"monday"`, `"mon"`) or number (0 and 7: Sunday) |
| `Task.weekdays()`, `weekends()` | — | Monday to Friday; Saturday and Sunday |
| `Task.mondays()`, `tuesdays()`, ... `sundays()` | — | only that day of the week |
| `Task.between(start, end)` | — | only between these times, both included; with `start` after `end` the window crosses midnight |
| `Task.when(condition)` | — | only if `condition()` returns `True` (called only when it's time) |
| `Task.environments(*names)` | — | only in these environments (`APP_ENV`) |
| `Task.timezone(zone)` | — | the time zone of this task's times: `timezone("Europe/Rome")` |
| `Task.name(title)` | — | the name shown in the log and in `schedule:list` |
| `Task.without_overlapping(expires_after=5)` | — | never two runs at the same time, not even on different servers; the lock is renewed every minute while the task runs, and expires after `expires_after` minutes without a renewal (a crashed server). Needs the database |
| `Task.title` | — | the name shown: the one given with `name()`, or the task's description |
| `Task.run(app)` | — | runs the task now (a `call` in a scope of its own); an error is an exception |

The frequency and condition methods return the task, so they're written one after the other:
`schedule.call(SyncOrders).weekdays().at("09:00").environments("production")`.

## The words, in plain terms

| Word | What it is |
|---|---|
| **task** | one thing to do at a certain time: a `remige` command, a class, a function or a [job](queues.md) |
| **schedule** | the list of tasks, each with its time. You write it in a provider's `schedule()` method |
| **frequency** | when a task runs: `daily_at("02:00")`, `every_fifteen_minutes()`, `weekly_on("monday", "08:00")`... |
| **cron expression** | the same thing written in the classic cron format, five fields: `0 2 * * *` = "at 02:00 every day" |
| **`schedule:run`** | the command that checks the clock **once**, starts the tasks due in this minute, and exits |
| **`schedule:work`** | the command that **stays on** and does the check at the start of every minute, by itself |

## A complete example

Three tasks and a few moments of a Monday and a Tuesday: for each moment, which tasks are due.
Normally `schedule:run` asks this question every minute; here we ask it ourselves, to see the
answer straight away. Copy the code into `app.py` and run it with `python app.py`.

<!-- test: run and compare -->
```python title="app.py"
from datetime import datetime

from remige import Application, ScheduleProvider, ServiceProvider
from remige.modules.schedule import Schedule


class CleanExpiredSessions:  # (1)
    def handle(self) -> None:
        print("    expired sessions deleted")


def send_weekly_report() -> None:  # (2)
    print("    weekly report sent")


def back_up() -> None:
    print("    backup done")


class AppProvider(ServiceProvider):
    def schedule(self, schedule: Schedule) -> None:  # (3)
        schedule.call(CleanExpiredSessions).every_fifteen_minutes()
        schedule.call(send_weekly_report).weekly_on("monday", "08:00")
        schedule.call(back_up).daily_at("02:00").name("nightly backup")  # (4)


app = Application(providers=[ScheduleProvider, AppProvider])
schedule = app.resolve(Schedule)

moments = {
    "Monday 02:00": datetime(2026, 12, 14, 2, 0),
    "Monday 08:00": datetime(2026, 12, 14, 8, 0),
    "Monday 08:15": datetime(2026, 12, 14, 8, 15),
    "Monday 08:16": datetime(2026, 12, 14, 8, 16),
    "Tuesday 08:00": datetime(2026, 12, 15, 8, 0),
}
for label, moment in moments.items():
    due = schedule.due(moment)  # (5)
    print(f"{label}: {[task.title for task in due] or 'nothing to do'}")
    for task in due:
        task.run(app)  # (6)
```

1.  A task can be a class with a `handle()` method: the container creates it, so it can ask
    for its dependencies in the constructor, like any service.
2.  ... or a plain function.
3.  The list of tasks: a `schedule()` method on any of your providers. Remige calls it at
    startup and passes it the `Schedule` to fill.
4.  `name()` is the name shown in the output and in `schedule:list`; without it, the name of
    the class or function.
5.  The tasks due in that minute. In production this is what `remige schedule:run` asks every
    minute, with the real time.
6.  Runs the task, in a scope of its own.

```text
Monday 02:00: ['CleanExpiredSessions', 'nightly backup']
    expired sessions deleted
    backup done
Monday 08:00: ['CleanExpiredSessions', 'send_weekly_report']
    expired sessions deleted
    weekly report sent
Monday 08:15: ['CleanExpiredSessions']
    expired sessions deleted
Monday 08:16: nothing to do
Tuesday 08:00: ['CleanExpiredSessions']
    expired sessions deleted
```

## 1. Writing the tasks

The tasks go in a `schedule(self, schedule)` method, on any of your providers. Several
providers can each have their own: the tasks add up. `ScheduleProvider` must be among the
providers ([Enabling it](#enabling-it)): if a provider has `schedule()` and it's missing,
`Application(...)` stops right away instead of silently ignoring the tasks.

```python title="providers/app_provider.py"
from app.jobs.send_weekly_report import SendWeeklyReport
from app.tasks import CleanExpiredSessions, ping_monitoring
from remige import ServiceProvider
from remige.modules.schedule import Schedule


class AppProvider(ServiceProvider):
    def schedule(self, schedule: Schedule) -> None:
        # 1. a remige command, with its arguments, exactly as you'd type it
        schedule.command("db:export backup.sql").daily_at("02:00")

        # 2. a class with handle(), or a function
        schedule.call(CleanExpiredSessions).every_fifteen_minutes()
        schedule.call(ping_monitoring).every_five_minutes()

        # 3. a job: it doesn't run here, it goes in the queue and a worker runs it
        schedule.job(SendWeeklyReport(recipients="team")).weekly_on("monday", "08:00")
```

| Method | What runs | Good for |
|---|---|---|
| `command("name args")` | a `remige` command, yours or a built-in one | things you also run by hand: backups, exports, cleanups |
| `call(Class)` | `Class(...).handle()`, created by the container | short work written in Python |
| `call(function)` | `function()` | very small things |
| `job(Job(...), queue=None)` | puts the [job](queues.md) in the queue | **long** work: the worker runs it, with its attempts |

A class or a function can ask for dependencies as parameters, with their type, like a job:

```python title="app/tasks/clean_expired_sessions.py"
class CleanExpiredSessions:
    def __init__(self, db: Connection) -> None:
        self.db = db

    def handle(self) -> None:
        self.db.table("sessions").where("expires_at", "<", int(time.time())).delete()
        self.db.commit()


def ping_monitoring(client: MonitoringClient) -> None:
    client.ping("my-project")
```

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Long work: use a job</span>


The tasks of a minute run **one after another**. A task that takes 20 minutes holds up
the ones after it. If the work is long, schedule a **job**: the scheduler only puts it in
the queue (a millisecond) and a worker does the rest, with retries if it fails.

</div>
</div>

## 2. When: frequencies

Without a frequency, a task runs **every minute**.

| Method | When |
|---|---|
| `every_minute()` | every minute |
| `every_two_minutes()`, `every_five_minutes()`, `every_ten_minutes()`, `every_fifteen_minutes()`, `every_thirty_minutes()` | every 2, 5, 10, 15, 30 minutes (at :00, :15, :30, :45 for 15) |
| `hourly()` | at the start of every hour |
| `hourly_at(15)` | every hour at :15 |
| `every_two_hours()`, `every_six_hours()` | at 00:00, 02:00, 04:00... / at 00:00, 06:00, 12:00, 18:00 |
| `daily()` | every day at midnight |
| `daily_at("02:30")` | every day at 02:30 |
| `twice_daily(1, 13)` | every day at 01:00 and 13:00 |
| `weekly()` | every Sunday at midnight |
| `weekly_on("monday", "08:00")` | every Monday at 08:00 |
| `monthly()` | the 1st of every month at midnight |
| `monthly_on(15, "03:00")` | the 15th of every month at 03:00 |
| `yearly()` | the 1st of January at midnight |
| `cron("*/10 8-18 * * 1-5")` | any cron expression (see below) |

To choose the **days of the week**, combine them with a time:

```python
schedule.call(SendReminders).weekdays().at("09:00")              # Monday to Friday at 9
schedule.call(Housekeeping).weekends().hourly()                  # every hour on Saturday and Sunday
schedule.call(Meeting).days("monday", "thursday").at("10:30")
schedule.call(Invoices).mondays().at("07:00")                    # also tuesdays() ... sundays()
```

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">A day without a time means every minute of that day</span>


`mondays()` alone means "on Mondays", **every minute**. Always add a time (`at("08:00")`)
or a frequency (`hourly()`), or use `weekly_on("monday", "08:00")`.

</div>
</div>

### Cron expressions

When the methods aren't enough, `cron()` takes the classic five fields:

<!-- test: translated -->
```text
┌──────── minute        (0-59)
│ ┌────── hour          (0-23)
│ │ ┌──── day of month  (1-31)
│ │ │ ┌── month         (1-12, or jan-dec)
│ │ │ │ ┌ day of week   (0-7, or sun-sat; 0 and 7 are both Sunday)
* * * * *
```

| In a field | Means | Example | When |
|---|---|---|---|
| `*` | every value | `* * * * *` | every minute |
| a number | that value | `30 2 * * *` | at 02:30 every day |
| `a-b` | from a to b | `0 9-18 * * *` | every hour from 9 to 18 |
| `a,b` | a and b | `0 8,20 * * *` | at 08:00 and at 20:00 |
| `*/n` | every n | `*/10 * * * *` | every 10 minutes |
| `a-b/n` | every n, from a to b | `0 8-18/2 * * mon-fri` | every 2 hours from 8 to 18, on weekdays |

Also accepted: `@hourly`, `@daily`, `@weekly`, `@monthly`, `@yearly`. A wrong expression stops
the application at startup with a message that names the wrong field, never at 2 in the
morning.

## 3. Only sometimes: conditions

```python
schedule.call(SyncOrders).every_five_minutes().between("08:00", "20:00")  # only in that time window
schedule.call(NightlyCleanup).hourly().between("22:00", "06:00")          # across midnight too
schedule.command("db:export backup.sql").daily_at("02:00").environments("production")
schedule.call(SendNewsletter).daily_at("10:00").when(lambda: newsletter_enabled())
```

| Method | The task runs only if |
|---|---|
| `between("08:00", "20:00")` | the time is in that window (both ends included) |
| `environments("production", ...)` | `APP_ENV` is one of these: in development the backup doesn't run |
| `when(function)` | `function()` returns `True`; it is called only when the time has come |

## 4. Time zone

The times are those **of the server** the scheduler runs on: `daily_at("02:00")` means 02:00
on the server's clock.

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">Servers in the cloud are often in UTC</span>


Containers (Docker, Kubernetes, Cloud Run) usually have their clock set to **UTC**, which
is one or two hours behind Italy. There, `daily_at("02:00")` runs at 03:00 or 04:00 Italian
time. Three ways to choose the time zone, from the broadest to the narrowest:

1. **`TZ`, the system's variable.** `TZ` is not a Remige setting: it is the **standard
   variable of Linux and Unix systems** that every program reads (Python, the logs,
   `date`...) to know which time zone it is in. `TZ=Europe/Rome` in the container's
   environment (`ENV TZ=Europe/Rome` in the Dockerfile, or in the Kubernetes deployment)
   puts the whole process on Italian time, the scheduler included
   ([more about `TZ`](../getting-started/configuration.md#the-time-zone-the-tz-variable)).
2. **`SCHEDULE_TIMEZONE=Europe/Rome`**, a Remige setting: only the scheduler's times use
   that zone, the rest of the process is unchanged.
3. **`.timezone("Europe/Rome")`** on a single task.

</div>
</div>

```python
schedule.call(SendReport).daily_at("08:00").timezone("Europe/Rome")    # 8 in Italy
schedule.call(SyncWithTokyo).daily_at("09:00").timezone("Asia/Tokyo")  # 9 in Tokyo
```

Time zones are written like `Europe/Rome`, `UTC`, `America/New_York`. If the system has no
time zone database (some very small images), `pip install tzdata` adds it.

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">Daylight saving time</span>


In zones with daylight saving time, the hour between 02:00 and 03:00 is skipped in spring
and happens twice in autumn: a task at `02:30` doesn't run on the first day and runs twice
on the second. For daily tasks pick a time outside that hour (`01:30`, `03:30`), or use
UTC.

</div>
</div>

## 5. Never twice at once: `without_overlapping`

`without_overlapping()` means: **never two runs of this task at the same time, anywhere**.
Not on the same server, not on different servers, not across consecutive minutes. It covers
two situations:

1. **The task lasts longer than its interval.** A task every 5 minutes that once takes 7: at
   the next round the previous one is still going, and two copies would run together (two
   syncs at once can duplicate orders).
2. **Several copies of the application.** With 3 servers (or 3 Kubernetes pods), each with
   its own scheduler, every task would start 3 times.

An example with both. "Sync orders" runs every 5 minutes, on 3 servers, and sometimes takes 7
minutes:

<!-- test: translated -->
```text
10:00  servers 1, 2 and 3 all want to start it
       → server 1 takes it first; 2 and 3 find it taken and skip it
10:05  server 1 is still working (it will finish at 10:07)
       → nobody starts it: the previous run hasn't finished
10:10  the 10:00 sync is over → it starts again, on one server only
```

```python
schedule.call(SyncOrders).every_five_minutes().without_overlapping()
```

How it works: before starting, the task takes a **lock**: it writes in its row of the
[tasks table](#8-what-it-remembers-the-tasks-table) "this is mine, until 10:07". Whoever finds the lock taken skips the task. When the task ends, the lock
stays taken **until the end of that minute**: so a server that arrives late doesn't run again
a task that another server has just finished, even after that minute is over. Each run has a
lock code of its own: a run that lasted too long never releases the lock of the next one.

While the task runs, Remige **renews** the lock every minute ("still mine, until 10:12"): a
task that lasts three hours keeps it for three hours. If the server crashes, nobody renews it
any more, and the lock expires by itself after `expires_after` minutes (default 5).

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">Why the lock stays closed until the next minute</span>


The simplest solution would be to release the lock as soon as the task ends. But with a
**very fast** task there would be a gap. Servers never start at exactly the same instant:
one is a few hundred milliseconds behind, because it is busier or its clock is slightly off.

<!-- test: translated -->
```text
without the rule (lock released at the end of the task):
10:00:00.000  server 1 takes the lock and runs the task
10:00:00.050  server 1 finishes and releases the lock
10:00:00.200  server 2 arrives late, finds the lock free → runs the task AGAIN  ✗

with the rule (lock kept until the end of the minute):
10:00:00.000  server 1 takes the lock and runs the task
10:00:00.050  server 1 finishes: the lock stays closed until 10:01:00
10:00:00.200  server 2 arrives late, finds the lock taken → skips it  ✓
10:01:00.000  the lock is free: the 10:01 run can start, on one server only
10:01:11.000  server 3, slowed down by a long task before it, only now reaches the
              10:00 run → skips it: that minute is already done  ✓
```

So, when the task ends, Remige doesn't delete the lock: it sets it to expire at the end of
the minute the task belongs to (`10:01:00`). A server compares that with the minute of the
run it wants to start, not with its clock: the 10:01 run finds it free, a 10:00 run that
arrives at 10:01:11 finds it taken. If the task ends **after** its minute (a long task),
there is nothing to wait for: the next minute can start straight away.

</div>
</div>

| Server 1 has started the task, then... | Result |
|---|---|
| server 2 tries in the same minute, while it is running | skipped |
| server 3 tries at the next minute (the task is still running) | skipped |
| server 1 itself tries again while it is running (e.g. cron **and** `schedule:work`) | skipped |
| the task ended, someone tries again in the **same** minute | skipped: it has already been done in this minute |
| the task ended, the next minute comes | it runs, on one server only |

The lock is recognised by **what** the task does and **when** (`db:export backup.sql` at
`0 2 * * *`): with the same code, it is the same on every server. Three consequences:

- during a deployment that **changes** a task's time, the old and the new version are two
  different tasks for a few minutes. Deploy the change outside the task's time, or stop the
  old scheduler first;
- after a crash, the task stays blocked for `expires_after` minutes (default 5): the time
  without a renewal after which Remige considers the run dead. It has nothing to do with how
  long the task lasts, so you don't need to raise it for long tasks. Raise it only if the
  database can be unreachable for longer than that: a run that can't renew its lock for
  `expires_after` minutes loses it, and another server may start the task (it logs a
  `WARNING`, see [section 9](#9-logs-and-errors)).
- the times are those of each server's clock: the servers need the time in sync (NTP, already
  on in almost every machine and Kubernetes cluster). A clock minutes off would make its
  server see the minutes at the wrong time.

**It needs a database.** The lock must be in a place shared by all the servers: the database.
Remige has everything ready; once the database is connected, you only need to create the
table, once:

```text
$ remige schedule:table
Created: database/migrations/2026_12_11_175352_create_scheduled_tasks_table.py
Next: remige migrate
$ remige migrate
Migrated: 2026_12_11_175352_create_scheduled_tasks_table
```

- Tasks **without** `without_overlapping()` don't need a database.
- If you use it without the database module, the application stops at startup and says
  what to do: add `DatabaseProvider`, then `schedule:table` and `migrate`.
- If the table is missing, the task fails with the same instructions, and the others carry
  on.

The same table also remembers how the last run of each task went: see
[section 8](#8-what-it-remembers-the-tasks-table).

## 6. Running the scheduler: `schedule:run` or `schedule:work`

This is the part that most often confuses people, so let's go step by step.

**Remige doesn't wake up by itself.** The list of tasks is just a list: something must look at
the clock **every minute** and ask "what is due now?". `remige schedule:run` is that question:
it starts, checks the time, runs the tasks of this minute, and **exits**.

```text
$ remige schedule:run          # run at 08:00
2026-12-14 08:00:00,004 DEBUG    remige.schedule: Task CleanExpiredSessions: running
2026-12-14 08:00:00,016 INFO     remige.schedule: Task CleanExpiredSessions: done in 12 ms
2026-12-14 08:00:00,016 DEBUG    remige.schedule: Task send_weekly_report: running
2026-12-14 08:00:00,356 INFO     remige.schedule: Task send_weekly_report: done in 340 ms
$ remige schedule:run          # run again at 08:01
2026-12-14 08:01:00,003 DEBUG    remige.schedule: No tasks to run at 08:01.
```

So someone has to **run `schedule:run` every minute**. Who does it depends on where the
application lives:

<div class="tabset">
<div class="tablist" role="tablist">
<button role="tab" id="tg1-t0" aria-selected="true" aria-controls="tg1-p0">A server with cron (VM, VPS)</button>
<button role="tab" id="tg1-t1" aria-selected="false" aria-controls="tg1-p1" tabindex="-1">Kubernetes (GKE)</button>
<button role="tab" id="tg1-t2" aria-selected="false" aria-controls="tg1-p2" tabindex="-1">Docker Compose, or anywhere without cron</button>
<button role="tab" id="tg1-t3" aria-selected="false" aria-controls="tg1-p3" tabindex="-1">Development</button>
</div>
<div role="tabpanel" id="tg1-p0" aria-labelledby="tg1-t0">


Linux servers have **cron**, the system program that runs commands at set times. One line
in the crontab is enough (`crontab -e` to edit it):

```text
* * * * *  cd /srv/my-project && .venv/bin/remige schedule:run >> storage/logs/schedule.log 2>&1
```

The five `*` mean "every minute": cron starts `schedule:run`, which runs what is due and
exits. This line never changes: new tasks go in the code.

</div>
<div role="tabpanel" id="tg1-p1" aria-labelledby="tg1-t1" hidden>


A **CronJob** is Kubernetes' cron: every minute it starts a container that runs
`schedule:run` and stops.

```yaml title="scheduler.yaml"
apiVersion: batch/v1
kind: CronJob
metadata:
  name: scheduler
spec:
  schedule: "* * * * *"
  concurrencyPolicy: Allow
  jobTemplate:
    spec:
      template:
        spec:
          restartPolicy: Never
          containers:
            - name: scheduler
              image: registry.example.com/my-project:1.4.0
              command: ["remige", "schedule:run"]
              envFrom:
                - secretRef: {name: my-project-env}
```

`schedule:run` exits with code 1 if a task fails, so Kubernetes marks that run as failed.

</div>
<div role="tabpanel" id="tg1-p2" aria-labelledby="tg1-t2" hidden>


A container usually runs a single program (the web server, for example) and has **no
cron**. This is what `schedule:work` is for: a process that **stays on and acts as cron**.
It sleeps until the start of the next minute, does exactly what `schedule:run` would do,
goes back to sleep, and so on.

```yaml title="compose.yaml"
services:
  web:
    build: .
    command: uvicorn main:api --host 0.0.0.0 --port 8000
  worker:
    build: .
    command: remige queue:work
  scheduler:
    build: .                          # the same image
    command: remige schedule:work     # takes the place of cron
    restart: unless-stopped
```

</div>
<div role="tabpanel" id="tg1-p3" aria-labelledby="tg1-t3" hidden>


Open a terminal and leave `schedule:work` running: you'll see the tasks start, minute by
minute, without touching the crontab.

```text
$ remige schedule:work
2026-12-14 10:14:12,530 INFO     remige.schedule: Scheduler started: checking the tasks at the start of every minute. Ctrl+C to stop it.
2026-12-14 10:15:00,002 DEBUG    remige.schedule: Task CleanExpiredSessions: running
2026-12-14 10:15:00,011 INFO     remige.schedule: Task CleanExpiredSessions: done in 9 ms
^C
2026-12-14 10:15:21,804 INFO     remige.schedule: Stop requested: waiting for the running tasks.
2026-12-14 10:15:21,805 INFO     remige.schedule: Scheduler stopped.
```

</div>
</div>

What `schedule:work` does, minute by minute:

<!-- test: translated -->
```text
10:14:37  starts, waits for the next minute
10:15:00  runs the tasks of 10:15 (in the background)  → back to waiting
10:16:00  runs the tasks of 10:16                      → back to waiting
   ...
Ctrl+C    stops starting new minutes, waits for the tasks in progress to finish, exits
```

- Each minute runs in the background (a thread of its own): a task that takes 3 minutes
  doesn't make it skip the minutes after. To stop that same task starting again while it is
  still running, use `without_overlapping()`.
- `Ctrl+C` or `SIGTERM` (what Docker and Kubernetes send to stop a container) don't cut
  tasks off halfway: it waits for them to finish.
- Like the queue worker, restart it after every deployment: it loads your code at startup.

| Where | What runs the scheduler | Command |
|---|---|---|
| a server with cron | one line in the crontab, every minute | `schedule:run` |
| Kubernetes / GKE | a CronJob, every minute | `schedule:run` |
| Docker Compose, a PaaS without cron | a service that stays on | `schedule:work` |
| your computer, while developing | a terminal | `schedule:work` |

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">One or the other, never both</span>


If cron runs `schedule:run` **and** `schedule:work` is also on, every task runs twice. The
same happens with 3 replicas of a container that each run `schedule:work`: every task runs
3 times. Either run the scheduler in **one** place only, or use `without_overlapping()` on
the tasks.

</div>
</div>

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Cloud Run</span>


Cloud Run has no cron and stops idle containers. If you already use **Cloud Scheduler**
with one job per task, you can keep doing so (each job can run its own command, e.g.
`remige db:export backup.sql`). Otherwise a Cloud Scheduler job can run a Cloud Run job
with `remige schedule:run` every minute, so the list stays in the code.

</div>
</div>

## 7. Seeing the list: `schedule:list`

```text
$ remige schedule:list
Schedule      Next              Task
0 2 * * *     2026-12-15 02:00  nightly backup   (only production)
*/15 * * * *  2026-12-14 10:30  CleanExpiredSessions
0 8 * * 1     2026-12-21 08:00  SendWeeklyReport   (Europe/Rome)
*/5 * * * *   2026-12-14 10:20  SyncOrders   (between 08:00 and 20:00, without_overlapping)
```

For each task: when (as a cron expression), the next run and the options. Handy for checking
that `weekdays().at("09:00")` means what you think.

With a database, at the end of the list `schedule:list` also warns about two things: if the
[tasks table](#8-what-it-remembers-the-tasks-table) is missing, and if there are rows of tasks
you removed from the code:

```text
2 rows of tasks that no longer exist: remige schedule:prune
```

## 8. What it remembers: the tasks table

With a database, the scheduler keeps a table, `scheduled_tasks`, with **one row per task**.
It is not a history: each row only says how the **last** run went, and it is rewritten at
every run. It is used for two things:

1. the **locks** of `without_overlapping()` ([section 5](#5-never-twice-at-once-without_overlapping));
2. knowing whether the scheduler **is really running**: that's what
   [`remige health`](health.md#scheduler) looks at.

| Column | What it holds | Example |
|---|---|---|
| `task_key` | which task it is: a code derived from what it does and when | `9f2c41d0a7b3e5f81c6d2a40` |
| `title` | the name, as in `schedule:list` | `nightly backup` |
| `expression` | when, as a cron expression | `0 2 * * *` |
| `created_at` | when the scheduler saw it for the first time | 14/12 at 10:15 |
| `last_due_at` | the last time it was due, and the scheduler came by | 15/12 at 02:00 |
| `last_run_at` | the last time it actually started | 15/12 at 02:00 |
| `last_status` | how it went: `running`, `done` or `failed` | `done` |
| `last_duration_ms` | how long it took, in milliseconds | `48210` |
| `last_error` | the error message, if it failed | `disk full` |
| `locked_by`, `locked_until` | the lock: who is running it (machine, process, a code for each run), and until when | `web-7f9c:12:a1b2c3d4:5e6f7a8b` |

Times are stored as Unix seconds (integers), as in the queue: they work the same on every
database.

**`last_due_at` and `last_run_at` are not the same thing.** `last_due_at` says the scheduler
came by at the right time; `last_run_at` says the task started. They usually match, but a task
with `between()` or `when()` can be "visited" without starting, because the condition said no.
To tell whether the scheduler is running, `last_due_at` is what counts.

**Every server writes the same row.** With 3 copies of the application, the task has a single
row: all of them record that they came by, and only the one that takes the lock runs it.

### Without a database, or without the table

| Situation | The tasks | The state |
|---|---|---|
| no database | run normally; `without_overlapping()` stops the startup | nothing is remembered, and `remige health` doesn't check the scheduler |
| the database is there, the table is not | the ones without `without_overlapping()` run; the ones with it fail and say how to create the table | not saved; `remige health` and `schedule:list` report it (not the log at every run) |
| database and table | run | saved at every run |

### Tasks removed from the code: `schedule:prune`

When you remove a task from the code (or change its time, which makes it another task for the
scheduler), its row stays in the table. It does no harm, but `schedule:list` points it out. To
delete them:

```text
$ remige schedule:prune
Rows of tasks that no longer exist:
  0 2 * * *      old backup
  0 9 * * 1      send_newsletter
Deleted: 2.
```

- It only deletes rows of tasks that are **not** in the current code, and never one with a
  closed lock (a task still running, maybe on the old version during a deployment).
- With `APP_ENV=production` it asks for confirmation; in an automated deployment, without a
  terminal, it needs `--force`.
- Remige doesn't delete them by itself: during a deployment the old and the new version run
  together for a few minutes, and deleting "the other version's" rows by itself would mean
  removing the locks of someone who is working.

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">If you come from 0.1.0a11 or earlier</span>


Up to 0.1.0a11 the `last_status` column held Italian values: `in corso`, `fatta`,
`fallita`. Now they are `running`, `done` and `failed`. Nothing to migrate: every run
rewrites the row of its task, so each row gets the new value the next time its task runs.
Until then, rows written by the older version keep the old value, and
[`remige health`](health.md#scheduler) doesn't see an old `fallita` as a failure. To
update them all at once, run this SQL on the database (it works on SQLite and PostgreSQL):

```sql
UPDATE scheduled_tasks SET last_status = CASE last_status
    WHEN 'in corso' THEN 'running'
    WHEN 'fatta' THEN 'done'
    WHEN 'fallita' THEN 'failed'
    ELSE last_status END;
```

With a different `SCHEDULE_TABLE`, use that name instead of `scheduled_tasks`.

</div>
</div>

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">If you come from 0.1.0a4</span>


Up to 0.1.0a4 the locks were in another table, `schedule_locks`. Now everything is in
`scheduled_tasks`. Create the new table and, when you like, remove the old one:

```text
$ remige schedule:table
$ remige make:migration drop_schedule_locks_table
$ remige migrate
```

In the `drop_schedule_locks_table` migration, `up()` removes the old table:

```python
def up(self, db: Connection) -> None:
    with self.schema.table("schedule_locks") as table:
        table.drop_if_exists()
```

If you had `SCHEDULE_TABLE=schedule_locks` in `.env`, remove it (or set it to
`scheduled_tasks`): with the old table's name the scheduler doesn't find the new columns
and says so, with the instructions.

</div>
</div>

## 9. Logs and errors

`schedule:run` and `schedule:work` write to the [log](logging.md), in the `remige.schedule`
logger, one line `Task <name>: <status>` for every step:

| Line | Level | Means |
|---|---|---|
| `Task X: running` | `DEBUG` | it has started |
| `Task X: done in 12 ms` | `INFO` | it has finished, in that time |
| `Task X: failed (40 ms): message` | `ERROR` | it raised an exception; the traceback follows |
| `Task X: skipped: already running, or already done this minute` | `DEBUG` | `without_overlapping`: the task is running here or on another server, or another server has just done it |
| `Task X: lock not renewed, trying again in 60 s: message` | `WARNING` | `without_overlapping`: the database didn't answer while renewing the lock; the task goes on |
| `Task X: lost its lock (not renewed for 5 minutes): another server may start it` | `WARNING` | the lock went unrenewed for `expires_after` minutes and another server took it: the task goes on here, but it may run twice |
| `No tasks to run at 08:01.` | `DEBUG` | `schedule:run` had nothing to do in this minute |
| `Scheduler started…`, `Stop requested…`, `Scheduler stopped.` | `INFO` | `schedule:work` starts, receives Ctrl+C or `SIGTERM`, exits |

In production the level is `INFO` ([Logging](logging.md#settings)): you see the start, the
tasks done, the problems and the stop. The `DEBUG` lines (one "no task" a
minute with cron) appear in development, or with `LOG_LEVEL=DEBUG`.

A missing table explains itself: in that case the `ERROR` line has no traceback.

With [`LOG_FORMAT=json`](logging.md#the-format-text-or-json) every line also carries its
fields: `event.name` (`remige.task.done`, `remige.task.failed`, `remige.task.skipped`, ...), the
task's name, when it runs (`remige.task.schedule`, e.g. `0 8 * * 1`) and the duration in
milliseconds. An alert on `event.name = "remige.task.failed"` warns you when a task fails. All
the fields are in the [log's table](logging.md#remiges-fields).

Every run of a task has its own
[`trace_id`](logging.md#following-a-piece-of-work-trace_id-and-span_id), and the jobs it queues
inherit it: "Monday's report and the 100 emails it sent" are one story in the log.

A failed task doesn't stop the others. `schedule:run` exits with code 1 if at least one task
failed, 0 otherwise. A task that was skipped because the server was down (nobody ran
`schedule:run` at 02:00) is **not** recovered later: like cron, the scheduler only looks at
the current minute.

## 10. In tests

The `Schedule` can be asked for in tests too: "on Monday at 8, what runs?" is checked without
waiting until Monday.

```python
from datetime import datetime

from remige.modules.schedule import Schedule


def test_the_report_goes_out_on_monday_morning(app: Application) -> None:
    schedule = app.resolve(Schedule)
    monday_8 = datetime(2026, 12, 14, 8, 0)

    titles = [task.title for task in schedule.due(monday_8)]
    assert "SendWeeklyReport" in titles
    assert "SendWeeklyReport" not in [task.title for task in schedule.due(monday_8.replace(hour=9))]


def test_the_backup_only_runs_in_production() -> None:
    app = Application(providers=[ScheduleProvider, AppProvider], config=Config({"APP_ENV": "local"}))
    assert app.resolve(Schedule).due(datetime(2026, 12, 14, 2, 0)) == []
```

To test **what** a task does, call its class or function directly, with fake dependencies,
as with any other class.

## Settings

| Setting | Default | What it does |
|---|---|---|
| `SCHEDULE_TIMEZONE` | the server's | the time zone of the tasks' times, e.g. `Europe/Rome` |
| `SCHEDULE_TABLE` | `scheduled_tasks` | the tasks table: state of the last run and locks of `without_overlapping` |

## Commands

| Command | What it does |
|---|---|
| `remige schedule:run` | runs the tasks of this minute and exits (to be called every minute) |
| `remige schedule:work [--health-port PORT]` | stays on and runs the tasks at the start of every minute (instead of cron); with `--health-port` it answers [Kubernetes probes](health.md#6-the-worker-and-the-scheduler---health-port) |
| `remige schedule:list` | lists the tasks, with their time and next run |
| `remige schedule:table [--path FOLDER]` | creates the migration for the tasks table |
| `remige schedule:prune [--force]` | deletes the rows of tasks that are no longer in the code |
