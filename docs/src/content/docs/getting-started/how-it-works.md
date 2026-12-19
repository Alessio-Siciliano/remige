---
title: "How Remige is used"
---

In [Your first project](first-project.md) you wrote a service, a command and a provider, and
ran `remige catalog:add`. This page explains the idea behind it: who starts your code, how,
and when you need a file of your own to start it.

## The idea: Remige runs your code

You don't start Remige: **Remige starts your code**. You write the pieces (services, commands,
jobs, scheduled tasks, web endpoints), and Remige runs each one the right way:

1. it loads the application from `bootstrap/app.py`: the `.env`, the modules, the database;
2. it opens a **scope**, the "request": the database connection and the services of that piece
   of work ([Scopes and isolation](../architecture/scopes.md));
3. it gives the work a `trace_id`, so its log lines can be found together
   ([Log](../digging-deeper/logging.md#following-a-piece-of-work-trace_id-and-span_id));
4. it runs your code;
5. it shows an error as one clear line, and writes it to the log;
6. it closes everything at the end: the scope, then the services of the application.

The logic always lives in **services**, like `Catalog`. Commands, endpoints and jobs are only
the doors that call them.

## What you want, where you write it, how it starts

| You want to... | You write... | It starts with... |
|---|---|---|
| an action from the terminal (import, list, fix) | a **command** ([Commands](../basics/console.md)) | `remige catalog:add Pencil --price 120` |
| answer web requests | an **endpoint**, with FastAPI and `RemigeMiddleware` ([Web integration](../basics/web.md)) | `uvicorn main:api` |
| do something slow later (an email, a report) | a **job** ([Queues](../digging-deeper/queues.md#1-writing-a-job)) | `remige queue:work` |
| do something every hour, every Monday | a **scheduled task** ([Task scheduling](../digging-deeper/scheduling.md#1-writing-the-tasks)) | `remige schedule:work` |
| react to something that happened ("order paid") | an **event** and its listeners ([Events](../digging-deeper/events.md#1-writing-an-event)) | on its own, when the event is dispatched |

## Without a `main.py`: only `remige`

A project made with `remige new` has no `main.py`, and for most applications it doesn't need
one: the "main" is `remige` itself.

```text
shop/
├── bootstrap/app.py           # the application: remige finds it on its own
├── app/                       # services.py, commands.py, jobs...
├── providers/app_provider.py  # registers your commands, events, scheduled tasks
└── .env
```

Every `remige ...` does the same: it looks for the application (in `bootstrap/app.py`, then
`app.py`, then `main.py`, in an `app` variable; or where `--app` or `REMIGE_APP` says), runs
the command inside a scope, and closes everything at the end
([Running it with `remige`](../basics/console.md#running-it-with-remige)).

So, with no extra files, you can have commands, the queue worker, the scheduler, events,
migrations and seeders. An application for the terminal, a worker, a program that does
scheduled work: all of them are only `remige ...`.

## A web API: `main.py` and uvicorn

The one thing that needs a file of its own is a web API. A web server like uvicorn starts a
**web application** (an ASGI application, e.g. FastAPI), and the `app` of `bootstrap/app.py` is
not one: it's the Remige application, the container of your services. `main.py` creates the
web application and connects it to Remige. `remige new shop --fastapi` writes it for you:

```python title="main.py"
"""The web entry point, with FastAPI: uvicorn main:api --reload"""

from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI

from bootstrap.app import app
from remige import Application, Config, resolve
from remige.asgi import RemigeMiddleware

# The bridge between FastAPI and Remige: "for this parameter, ask the container for Config".
# You ask for the application's services the same way.
Settings = Annotated[Config, Depends(lambda: resolve(Config))]

router = APIRouter()  # the API endpoints


@router.get("/")
def index(config: Settings) -> dict[str, str]:
    return {"app": config.get_str("APP_NAME", "Shop"), "status": "ok"}


def create_api(application: Application) -> FastAPI:
    """The API, with a Remige scope per request: the tests create it with their own application."""
    api = FastAPI(title="Shop")
    api.add_middleware(RemigeMiddleware, application=application)
    api.include_router(router)
    return api


api = create_api(app)
```

`uvicorn main:api` means "import `main.py` and take its `api` variable". Then:

<!-- test: translated -->
```text
uvicorn main:api
 │
 ├─ at startup: imports main.py, once
 │     ├─ from bootstrap.app import app  → the Remige application is born (.env, modules)
 │     └─ api = create_api(app)          → the web application, with RemigeMiddleware
 │
 ├─ stays on, listening on http://127.0.0.1:8000
 │
 ├─ for EVERY request (e.g. GET /):
 │     RemigeMiddleware → opens a scope and a trace_id
 │       └─ FastAPI     → calls your endpoint, which uses your services
 │     RemigeMiddleware → closes the scope (the database connection, ...)
 │
 └─ at shutdown (Ctrl+C, the container stopping):
       RemigeMiddleware → closes the services of the application
```

`RemigeMiddleware` does, for every request, what Remige does for a command: the scope, the
trace, the closing. Your code is only the endpoint. More in
[What the middleware does](../basics/web.md#what-the-middleware-does).

## Who runs the commands

**In development**, you do: in the terminal, `remige migrate`, `remige catalog:add ...`,
`uvicorn main:api --reload`.

**In production**, almost never a person. The commands are of three kinds:

| Kind | Examples | Who runs it | When |
|---|---|---|---|
| always on | `uvicorn main:api`, `remige queue:work`, `remige schedule:work` | the platform: Docker, Kubernetes, systemd. It starts them and restarts them if they stop | always |
| release | `remige migrate --force` | the deploy pipeline, or a Kubernetes Job, before the new version starts | at every release |
| one-off | `remige db:import`, `remige mail:test`, your own commands | a person, on the server or in the container | when needed |

What has to happen at fixed times ("every night", "every Monday") isn't run by anyone, and
needs no `cron`: you write it as a scheduled task, and `remige schedule:work`, always on, runs
it at the right time.

With Docker Compose, for example, the same image of your project starts three times, with three
commands:

```yaml title="docker-compose.yml (in short)"
services:
  web:
    command: uvicorn main:api --host 0.0.0.0     # the API: always on
  worker:
    command: remige queue:work                   # the queued jobs: always on
  scheduler:
    command: remige schedule:work                # the scheduled tasks: always on
```

`docker compose up` turns all three on, and from then on nobody runs anything by hand. The
whole path, with Docker Compose and Kubernetes, is in the tutorial's last chapter,
[Going to production](../tutorial/deploy.md#trying-it-with-docker-compose), and in
[Deployment](deployment.md).

## A script by hand

You can also start your code with `python`, from a file of your own. It makes sense for a
quick try, or for a program that fits none of the rows above. But then the six steps of
[the idea](#the-idea-remige-runs-your-code) are yours to do:

```python title="script.py"
import sys

from remige import ConfigError


def main() -> int:
    try:
        from bootstrap.app import app  # the application: .env, modules, database
    except ConfigError as error:  # a wrong .env: one clear line, as remige does
        print(f"Error: {error}", file=sys.stderr)
        return 1

    from app.services import Catalog

    try:
        with app.scope():  # the "request": opens the database connection
            catalog = app.resolve(Catalog)  # the container builds Catalog with its Connection
            for product in catalog.all():
                print(product["name"], product["price"])
    finally:
        app.shutdown()  # always: closes the database pool and the services
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

```text
$ python script.py
Eraser 80
Pencil 120
```

Run it from the project folder: that's where Python finds `app` and `bootstrap`, and where
Remige reads `.env`. Compared with a command:

| | a command, `remige ...` | `python script.py` |
|---|---|---|
| scope, closing | Remige | `with app.scope()`, `app.shutdown()` |
| an error in `.env` | one line, `Error: ...` | a traceback, unless you catch `ConfigError` |
| `trace_id` in the log | yes | no: a script isn't a unit of work |
| arguments and `--help` | `configure()` in the command | yours to write |

So, when the code is meant to stay, write a command: it's the same code, without the
boilerplate.
