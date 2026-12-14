# Installation

## Requirements

- **Python 3.12** or newer (Remige is tested up to 3.15).
- Nothing else: without extras, Remige uses only the standard library.

## Installing Remige

=== "pip"

    ```bash
    pip install remige
    ```

=== "uv"

    ```bash
    uv add remige
    ```

=== "Poetry"

    ```bash
    poetry add remige
    ```

!!! note "Alpha releases"

    Remige is in alpha (`0.1.0aN`): the API may still change from one release to the next.
    What's new in each release is in the [Changelog](../prologue/changelog.md).

### With PostgreSQL

SQLite ships with Python. PostgreSQL needs the psycopg 3 driver, installed with the
`postgres` extra (which also includes connection pooling):

```bash
pip install "remige[postgres]"
```

For other databases (MySQL, SQL Server, ...) you register the database's driver: see
[Connections and queries](../database/getting-started.md#other-databases).

### From source

To try the latest version, or to contribute:

```bash
git clone https://github.com/Alessio-Siciliano/remige.git
cd remige
uv sync                     # Remige and the development tools: pytest, ruff, mypy
```

## Verifying the installation

Installing Remige adds the `remige` command (its messages are in Italian):

```text
$ remige --version
Remige 0.1.0a6
$ remige --help
uso: remige <comando> [argomenti] [opzioni]
...
```

If `remige` is not on your `PATH` (for example in a virtualenv that isn't activated),
`python -m remige` does the same thing.

## What it installs, and what it doesn't

| Package | What it adds |
|---|---|
| `remige` | container, scopes, providers, CLI, built-in modules (SQLite database, mail, storage, zip, cache, logging), ASGI middleware |
| `remige[postgres]` | `psycopg[binary,pool]`: PostgreSQL, sync and async, with pooling |
| `remige[crypto]` | `cryptography`: data encryption with [`Encrypter`](../digging-deeper/security.md#5-encrypted-data-encrypter) |

Remige doesn't install a web framework: the ASGI middleware works with the one you already
use (FastAPI, Starlette, Litestar, ...). See [Web integration](../basics/web.md).

## Creating a project: `remige new`

With Remige installed, `remige new` creates a new project that is ready to go: the folders,
the settings, the dependencies and a first test that passes. The messages are in Italian:
"Creato il progetto in" means "Created the project in", and "Ora" means "Now".

!!! info "Before `remige new`: the `remige` command on your computer"

    The `remige` command appears when you install Remige. But `remige new` is what creates the
    project, so the first time Remige has to be installed **outside** any project, as a
    command-line tool. You only do this once, with pipx or with uv:

    ```bash
    # with pipx (on Debian/Ubuntu: sudo apt install pipx; on Fedora: sudo dnf install pipx)
    pipx ensurepath              # once only, then close and reopen the terminal
    pipx install remige

    # or with uv
    uv tool install remige
    ```

    From then on `remige new` works in any folder. With uv you can also skip installing and
    run it on the fly: `uvx remige new shop`.

    **Why isn't `pip install remige` enough?** On recent Linux systems (Ubuntu, Debian,
    Fedora, ...) `pip install` outside a virtual environment stops with the
    `externally-managed-environment` error, so as not to touch the system's Python. pipx and
    uv give each tool its own isolated environment, and give you just the command.

    This copy is only for creating projects. Inside the project, `pip install -e ".[dev]"`
    installs Remige again, in its virtual environment: with the environment active,
    `remige migrate` and the other commands use that copy, with the version written in
    `pyproject.toml`. That way every project has its own version of Remige.
```text
$ remige new shop
Creato il progetto in shop/: 13 file.

Ora:
  cd shop
  python -m venv .venv
  source .venv/bin/activate        # su Windows: .venv\Scripts\activate
  pip install -e ".[dev]"
  pytest
```

Then run the steps it prints, one at a time: you enter the folder, create a virtual environment
(`.venv`) and activate it, install the project with the development tools and run the tests. If
`pytest` passes, everything is in place.

!!! tip "With uv"

    Instead of `venv` and `pip`: `uv sync --extra dev`, then `uv run pytest` (and `uv run remige
    ...` for every command).

The project starts **light**: no Remige module is enabled, not even the database. In
`bootstrap/app.py` there is the `ENABLED_PROVIDERS` list, with only `AppProvider` (yours); every
module you need (database, mail, cache, queue, scheduler...) is turned on by adding its provider
there, as its guide explains. The first one almost everybody adds is the database: step 2 of
[Your first project](first-project.md#2-turning-the-database-on) does it, or `--sqlite` and
`--postgres` do it straight away. All the modules and how to enable them:
[Enabling modules](../digging-deeper/modules.md#enabling-modules).

| Command | What it creates |
|---|---|
| `remige new shop` | the `shop/` folder, with no modules enabled |
| `remige new .` | the project in the folder you are in, if it is empty (a folder with only `.git` is fine) |
| `remige new projects/shop` | the `shop/` folder inside `projects/` |
| `remige new shop --sqlite` | also the database module enabled (`DatabaseProvider` in `ENABLED_PROVIDERS`), with SQLite: `.env` points to `database.sqlite3`, a file in the project folder (kept out of git), so there is no server to install; a test that runs the migrations, and `remige migrate` among the printed steps |
| `remige new shop --postgres` | also the database module enabled (`DatabaseProvider` in `ENABLED_PROVIDERS`), `.env` already set up for PostgreSQL, the `remige[postgres]` dependency and a test that runs the migrations; the printed steps include `remige migrate` too |
| `remige new shop --fastapi` | also `main.py`, a web API with FastAPI and `RemigeMiddleware`, and its test |

The options can be combined: `remige new shop --sqlite --fastapi`. `--sqlite` and `--postgres`
exclude each other: the database is one. Switching later only takes a different `DATABASE_URL`
in `.env` (and `remige[postgres]` for PostgreSQL): the migrations are the same.

### The files it creates

```text
shop/
├── app/                     # your code: services, commands, events, jobs
├── bootstrap/
│   └── app.py               # where the application is created, with ENABLED_PROVIDERS: remige finds it on its own
├── providers/
│   └── app_provider.py      # your services and commands, with examples
├── tests/
│   ├── conftest.py          # a new application for every test, with the test settings
│   └── test_app.py          # a first test, which passes
├── .env                     # this machine's settings, kept out of git
├── .env.example             # the same keys with fake values, to commit to git
├── .gitignore               # keeps .env, .venv, the SQLite database and storage/ out of git
├── pyproject.toml           # the name, Python 3.12+, the remige dependency and pytest for development
└── README.md                # how to start it and the everyday commands
```

Every Python folder also has its `__init__.py`. The other folders (`database/migrations/`,
`app/events/`, `storage/`, ...) are created on their own when needed:
[Project structure](structure.md) explains them one by one. The comments inside the generated
files are in Italian, like the rest of Remige's messages.

### With FastAPI

Remige isn't tied to a web framework, so the API is only added if you ask for it:

```text
$ remige new shop --fastapi
Creato il progetto in shop/: 15 file.
...
  pytest
  uvicorn main:api --reload
```

`main.py` connects FastAPI to Remige with `RemigeMiddleware` (one scope per request) and has
an example endpoint: open `http://127.0.0.1:8000/` and it answers
`{"app": "Shop", "stato": "ok"}`. How to use your own services in the endpoints is explained in
[Web integration](../basics/web.md).

The API is built by a function, `create_api(application)`, so the tests can build it with their
own application: `tests/test_web.py` calls the endpoint through the `client` fixture, as
explained in [Testing → A web API, with FastAPI](../testing/index.md#a-web-api-with-fastapi).

The health checks for Kubernetes and monitoring (`/health/livez`, `/health/readyz`,
`/health/healthz`) are **not** there: they're optional. To add them you need `HealthProvider` in
`ENABLED_PROVIDERS` and two lines in `main.py`: see
[Application health](../digging-deeper/health.md#4-in-your-web-app-health_app).

### The rules

- **It never overwrites anything.** If the folder exists and already contains something, it
  stops and says so ("non è vuota" means "is not empty"), without touching anything:

    ```text
    $ remige new shop
    Errore: La cartella 'shop' non è vuota (notes.txt): non sovrascrivo niente. Scegli un altro nome, o svuotala.
    ```

- **The name** becomes the folder name, the package name in `pyproject.toml` and `APP_NAME`
  (`my-shop` becomes `My shop`). Letters, digits, `-` and `_` are allowed, starting with a
  letter.
- **It works anywhere**, even outside a project: it is the only command that doesn't look for
  `bootstrap/app.py`. To have it everywhere, install it with pipx or uv (see the box above).
- **It doesn't touch git.** If you want it, run `git init` yourself: the `.gitignore` is
  already there.

## What's next?

<div class="grid cards" markdown>

-   :material-rocket-launch-outline: **[Your first project](first-project.md)**

    A complete application in a single file, explained line by line; then a real project,
    with `remige new`.

-   :material-cog-outline: **[Configuration](configuration.md)**

    The `.env` file and every setting.

-   :material-folder-outline: **[Project structure](structure.md)**

    Where to put services, providers, migrations and commands.

</div>
