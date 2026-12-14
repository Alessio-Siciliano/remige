---
title: What we build
---

# Tutorial: a newsletter, from the first line to production

The guides of this site explain one module at a time. This tutorial puts them together: step
by step you build **one real application**, a newsletter, and at the end you put it in
production. Each chapter adds one piece and ends with something you can run.

## What the newsletter does

- Whoever wants to subscribe calls an **API** with their email address.
- Remige sends them an **email with a confirmation link**, signed so that nobody can forge it.
  The email leaves from a **queue**: the API answers at once, without waiting for the mail
  server.
- When the link is opened, the subscription is confirmed and an **event** sends a welcome
  email and updates the subscriber count, kept in a **cache**.
- Every Monday a **scheduled task** sends the team a summary of the week.
- A **command** imports a list of subscribers from a CSV file.
- **Logs** and **health checks** say how the application is doing once it runs on a server.

## One application, four processes

A Remige application is not only a website. The newsletter is one code base that runs as four
kinds of process, each started with its own command:

| Process | Command | What it does |
|---|---|---|
| Web | `uvicorn main:api` | answers the API |
| Worker | `remige queue:work` | sends the emails waiting in the queue |
| Scheduler | `remige schedule:work` | starts the weekly summary on time |
| Commands | `remige subscribers:import ...` | one-off jobs, run by hand or by a script |

All four use the same services, the same database and the same settings: that is the point of
the [service container](../architecture/container.md).

## The chapters

1. **What we build**: this page.
2. [**Creating the project**](project.md): `remige new`, the database, the first test.
3. [**The subscribers table**](database.md): a migration, and a test that writes to it.
4. [**Subscribing**](subscribe.md): the service, the API endpoint, and their tests.
5. [**Confirming the address**](confirm.md): an email with a signed link, and the endpoint
   that confirms.
6. [**Sending from a worker**](worker.md): the queue in the database, and the process that
   sends the emails.
7. [**Reacting to a confirmation**](events.md): an event, and two listeners that react to it.
8. [**A weekly summary**](schedule.md): a task that starts by itself every Monday, and the
   scheduler that starts it.
9. [**Counting the subscribers**](cache.md): a number kept in the cache, and forgotten when
   it changes.
10. [**Importing subscribers**](import.md): a `remige` command that reads a CSV file from the
    storage.
11. [**Logs and health checks**](health.md): a trace in the log, `remige health`, and the
    probes that Kubernetes asks.
12. [**Going to production**](deploy.md): a container image, PostgreSQL, Docker Compose,
    Kubernetes, and the tests at every push.

## Before you start

- **Python 3.12** or later, and **Remige installed as a command**: see
  [Installation](../getting-started/installation.md).
- Nothing else: the database is SQLite, which comes with Python. If you prefer PostgreSQL,
  chapter 2 explains how to use it instead.
- Some Python. You don't need to know Remige: every chapter links to the guide of the module it
  uses, for when you want the details.

## How to read the code

- Every code block has the **path of its file** as title: you always know where it goes.
- When a file grows, the chapter shows **only the new lines**, highlighted. The whole file is
  in a closed box under it, to copy at once.
- The code is **tested**: the site's tests rebuild the newsletter from these pages, in English
  and in Italian, and run its tests. If a chapter stopped working, the tests would say so.
