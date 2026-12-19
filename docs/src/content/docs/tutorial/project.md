---
title: Creating the project
---

**At the end of this chapter** you have the newsletter project, with its database, an API that
answers, and its first tests passing. Nothing to install besides Python: the database is a
file.

## `remige new`

In the folder where you keep your projects:

<!-- test: create the project -->
```bash
remige new newsletter --sqlite --fastapi
cd newsletter
```

- `--sqlite` turns the database on, with SQLite: the newsletter has to remember its
  subscribers.
- `--fastapi` adds the API: `main.py`, a [FastAPI](https://fastapi.tiangolo.com/) application
  connected to Remige.

What each file is for is explained in [Creating a project](../getting-started/installation.md#creating-a-project-remige-new)
and in [Project structure](../getting-started/structure.md). For now, three of them matter:

| File | What it is |
|---|---|
| `bootstrap/app.py` | where the application is born, with the list of the modules it uses |
| `.env` | the settings of your computer: the database address, the secret key |
| `main.py` | the API |

## The database

The database is a file in the project folder: it is written in `.env`.

```text
DATABASE_URL=sqlite:///database.sqlite3
```

SQLite comes with Python: there is no server to install or start. The file appears the first
time you run `remige migrate`, and `.gitignore` keeps it out of git.

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Prefer PostgreSQL?</span>


Create the project with `--postgres` instead of `--sqlite`, and start a server that matches
the `.env` it writes. With Docker:

```bash
docker run -d --name newsletter-db -p 5432:5432 \
    -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=newsletter postgres:17
```

The rest of the tutorial doesn't change: the migrations and the code are the same, and
Remige writes the right SQL for each database.

</div>
</div>

## Installing and trying it

```bash
python -m venv .venv
source .venv/bin/activate        # on Windows: .venv\Scripts\activate
pip install -e ".[dev]"
remige migrate                   # creates database.sqlite3: no tables yet
pytest
```

`pytest` runs the tests that `remige new` wrote. Every test gets a new, empty database, in a
temporary folder (it is set in `tests/conftest.py`): the tests never touch your
`database.sqlite3`, which serves the application when it runs.

Now start the API:

```bash
uvicorn main:api --reload
```

and open <http://127.0.0.1:8000/>: it answers with the application name and `"status": "ok"`.
At <http://127.0.0.1:8000/docs> FastAPI shows the API, which for now has only that page.

## What you have

- The project, created by `remige new`: you haven't written a line yet.
- The database, a file in the project folder, and the application connected to it.
- `pytest` green, and the API answering.

Next: [the subscribers table](database.md), with a migration.
