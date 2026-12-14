---
title: Creating the project
---

# Creating the project

**At the end of this chapter** you have the newsletter project, with its PostgreSQL database,
an API that answers, and its first tests passing.

## `remige new`

In the folder where you keep your projects:

<!-- test: crea il progetto -->
```bash
remige new newsletter --postgres --fastapi
cd newsletter
```

- `--postgres` turns the database on, with PostgreSQL: the newsletter has to remember its
  subscribers.
- `--fastapi` adds the API: `main.py`, a [FastAPI](https://fastapi.tiangolo.com/) application
  connected to Remige.

What each file is for is explained in [Creating a project](../getting-started/installation.md#creating-a-project-remige-new)
and in [Directory structure](../getting-started/structure.md). For now, three of them matter:

| File | What it is |
|---|---|
| `bootstrap/app.py` | where the application is born, with the list of the modules it uses |
| `.env` | the settings of your computer: the database address, the secret key |
| `main.py` | the API |

## The database

The project expects PostgreSQL on your computer, with a database called `newsletter`: it is
written in `.env`.

```text
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/newsletter
```

With Docker, one command starts a PostgreSQL server that matches it:

```bash
docker run -d --name newsletter-db -p 5432:5432 \
    -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=newsletter postgres:17
```

With a PostgreSQL server of your own, create the `newsletter` database and write its address
in `DATABASE_URL`.

## Installing and trying it

```bash
python -m venv .venv
source .venv/bin/activate        # on Windows: .venv\Scripts\activate
pip install -e ".[dev]"
remige migrate                   # creates the tables: there are none yet
pytest
```

`pytest` runs the tests that `remige new` wrote: they pass without PostgreSQL, because every
test gets a new, empty SQLite database, in a temporary folder (it is set in
`tests/conftest.py`). The real
database serves the application when it runs.

Now start the API:

```bash
uvicorn main:api --reload
```

and open <http://127.0.0.1:8000/>: it answers with the application name and `"stato": "ok"`.
At <http://127.0.0.1:8000/docs> FastAPI shows the API, which for now has only that page.

## What you have

- The project, created by `remige new`: you haven't written a line yet.
- PostgreSQL running, and the application connected to it.
- `pytest` green, and the API answering.

Next: [the subscribers table](database.md), with a migration.
