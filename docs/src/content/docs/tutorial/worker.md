---
title: Sending from a worker
---

**At the end of this chapter** the API answers at once, and the confirmation emails leave from
a separate process, the **worker**. Not a line of code changes: only the settings.

## Why

With the `sync` queue of chapter 5 the email leaves inside the request: whoever subscribes
waits for the mail server. A real server takes from a few hundred milliseconds to a few
seconds, and when it doesn't answer the request waits for the timeout and the email is lost.

With a real queue the request writes a row in a table and answers. The worker reads the table
and sends, one email at a time. If the server is down, it tries again later.

## The queue's tables

The queue lives in the database, in two tables. `remige queue:table` writes their migration:

```text
$ remige queue:table
Created: database/migrations/2026_12_14_100000_create_jobs_table.py
Next: remige migrate
```

The file is ready, there is nothing to add:

<!-- test: file database/migrations/2026_12_14_100000_create_jobs_table.py -->
```python title="database/migrations/2026_12_14_100000_create_jobs_table.py"
"""Migration: the queue tables (remige queue:table)."""

from remige.modules.database import Connection, Migration


class CreateJobsTable(Migration):
    def up(self, db: Connection) -> None:
        # the waiting jobs: QUEUE_DRIVER=database, run by `remige queue:work`
        with self.schema.create("jobs") as table:
            table.big_increments("id")
            table.string("queue").index()
            table.long_text("payload")
            table.integer("attempts").default(0)
            table.big_integer("reserved_at").nullable()
            table.big_integer("available_at")
            table.big_integer("created_at")

        # the jobs that failed after their last attempt: `remige queue:failed`, `queue:retry`
        with self.schema.create("failed_jobs") as table:
            table.big_increments("id")
            table.string("queue")
            table.long_text("payload")
            table.long_text("exception")
            table.big_integer("failed_at")

    def down(self, db: Connection) -> None:
        with self.schema.table("failed_jobs") as table:
            table.drop_if_exists()
        with self.schema.table("jobs") as table:
            table.drop_if_exists()
```

- `jobs` holds the jobs waiting: here, one per email. `payload` is the email, saved as JSON.
- `failed_jobs` holds the ones that failed every attempt, to look at them and retry.

```text
$ remige migrate
Migrated: 2026_12_14_100000_create_jobs_table
```

## The setting

One line in `.env`:

```text title=".env"
QUEUE_DRIVER=database
```

From now on `mailer.queue(...)`, the line of chapter 5, writes a row in `jobs` and returns.

## Two processes

The API and the worker are two separate commands. In a terminal, as always:

```bash
uvicorn main:api --reload
```

In a second terminal, the worker:

```bash
remige queue:work
```

Subscribe with the `curl` of chapter 4. The API answers at once, and the email appears in the
**worker's** terminal, no longer in the API's:

```text
2026-12-14 13:26:40,012 INFO     remige.queue: Worker started on the queues: default. Ctrl+C to stop it.
2026-12-14 13:26:48,293 DEBUG    remige.queue: Job SendMail "Confirm your subscription": running
2026-12-14 13:26:48,301 INFO     Newsletter: Email (not sent, MAIL_DRIVER=log)
  From:       Newsletter <newsletter@example.com>
  To:         ada@example.com
  Subject:    Confirm your subscription
  ...
2026-12-14 13:26:48,301 INFO     remige.queue: Job SendMail "Confirm your subscription": done in 8 ms
```

The `DEBUG` lines, one when the job starts and one when it's done, appear on your computer; in
production the log starts from `INFO`, and only the email and the problems remain.

Try stopping the worker with `Ctrl+C` and subscribing again: the API still answers, and the
email waits in `jobs`. When you start the worker again, it leaves.

## When something goes wrong

The worker never stops because of one email. If sending fails, the email is tried again up to
three times, after 1, 5 and 15 minutes. After the last attempt it goes into `failed_jobs`:

| Command | What it does |
|---|---|
| `remige queue:failed` | lists the failed emails, with the error |
| `remige queue:retry all` | puts them back in the queue, once the problem is solved |

An error that would repeat every time, such as an address that doesn't exist, isn't retried:
it goes straight into `failed_jobs`. See [Through the queue](../digging-deeper/mail.md#through-the-queue-queue).

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">One worker with SQLite</span>


SQLite writes one thing at a time: one worker is the right number. With PostgreSQL you can
start as many as you need, and each email goes to one of them only. See
[The worker](../digging-deeper/queues.md#5-the-worker-queuework).

</div>
</div>

## And the tests?

They don't change. `tests/conftest.py` keeps `QUEUE_DRIVER=sync`, so the tests need no worker.
Even with `sync`, the email goes through JSON and back as in the real queue: an email that
couldn't be queued would make the tests of chapter 5 fail, not the worker in production.

## What you have

| File | What it does |
|---|---|
| `database/migrations/..._create_jobs_table.py` | the `jobs` and `failed_jobs` tables |
| `.env` | `QUEUE_DRIVER=database` |

The API, the worker, and the same code as before. How to keep the worker running in
production is in the deployment chapter, and in
[Running the worker in production](../digging-deeper/queues.md#8-running-the-worker-in-production).

Next: [an event when someone confirms](events.md), and who reacts to it.
