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
pip install -e ".[dev]"     # with the development tools: pytest, ruff, mypy
```

## Verifying the installation

Installing Remige adds the `remige` command (its messages are in Italian):

```text
$ remige --version
Remige 0.1.0a4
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

Remige doesn't install a web framework: the ASGI middleware works with the one you already
use (FastAPI, Starlette, Litestar, ...). See [Web integration](../basics/web.md).

## What's next?

<div class="grid cards" markdown>

-   :material-rocket-launch-outline: **[Your first project](first-project.md)**

    A complete application in a single file, explained line by line.

-   :material-cog-outline: **[Configuration](configuration.md)**

    The `.env` file and every setting.

-   :material-folder-outline: **[Project structure](structure.md)**

    Where to put services, providers, migrations and commands.

</div>
