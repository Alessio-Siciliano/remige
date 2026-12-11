# Deployment

What changes when the application goes to production: settings, migrations, web server and
resources.

## Production settings

In production the settings come from the **environment variables** of the server (or the
container, or the hosting service), not from a `.env` file in the repository.

```ini
APP_ENV=production
DATABASE_URL=postgresql://app:secret-password@db.internal:5432/shop
DB_POOL=true
MAIL_DRIVER=smtp
MAIL_HOST=smtp.example.com
MAIL_USERNAME=noreply@example.com
MAIL_PASSWORD=...
MAIL_FROM=noreply@example.com
LOG_LEVEL=WARNING
LOG_FILE=/var/log/shop/app.log
STORAGE_ROOT=/srv/shop/storage
```

Make sure that:

- `APP_ENV=production`, so dangerous commands ask for confirmation (see below);
- `MAIL_DRIVER=smtp`: with `log` emails end up in the log and never leave;
- `STORAGE_ROOT` is a folder that survives deployments (a volume, not the code folder);
- PostgreSQL is installed with the extra: `pip install "remige[postgres]"`.

A missing or wrong setting stops startup with a `ConfigError`: the deployment fails right
away, not on the first request.

## Migrations during deployment

Run migrations on every deployment, **before** starting the new version of the code:

```bash
pip install -r requirements.txt
remige migrate --force          # pending migrations, no questions asked
# then restart the web server and the workers
```

Migrations that have already run are skipped: running `migrate` when there's nothing to do
changes nothing.

### Confirmations in production

With `APP_ENV=production` the commands that modify the database (`migrate`,
`migrate:rollback`, `migrate:reset`, `migrate:refresh`, `migrate:fresh`, `db:seed`,
`db:import`) ask for confirmation. The prompt is in Italian ("We're in production. Proceed?"):

```text
$ remige migrate
Siamo in produzione (APP_ENV=production). Procedere? [s/N]
```

In a deployment script there's nobody to answer: without a terminal the command refuses and
asks for `--force`. That way a `migrate:fresh` run on the server by mistake doesn't drop your
tables.

### Reviewing the SQL first

If the SQL has to be approved (by a DBA, or in an environment without direct access),
`--pretend --output` writes it to a file, ready to run:

```bash
remige migrate --pretend --output deploy-2026-12-11.sql
```

See [Import and export](../database/import-export.md#4-migrate-pretend-output-migrations-as-sql).

## The web server

Remige is not a server: you use it with an ASGI server (uvicorn, hypercorn, granian) and the
framework of your choice, through `RemigeMiddleware` ([Web integration](../basics/web.md)).

```bash
uvicorn main:api --host 0.0.0.0 --port 8000 --workers 4
```

Each worker is a process with its own `Application`, its own singletons and, with
`DB_POOL=true`, its own pool. When the server shuts down, `RemigeMiddleware` closes
everything (`app.shutdown_async()`).

### How many database connections?

With pooling, each process holds at most `DB_POOL_MAX` connections:

| Workers | `DB_POOL_MAX` | Maximum connections |
|---|---|---|
| 4 | 10 | 40 |
| 8 | 10 | 80 |
| 8 | 20 | 160 ⚠️ |

Compare the total with PostgreSQL's `max_connections` (100 by default), leaving room for
`remige` commands, queue workers and admin tools.

## A Docker example

```dockerfile title="Dockerfile"
FROM python:3.13-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt   # includes remige[postgres]
COPY . .

ENV APP_ENV=production
CMD ["sh", "-c", "remige migrate --force && uvicorn main:api --host 0.0.0.0 --port 8000 --workers 4"]
```

!!! tip "Multiple replicas"

    With several container replicas, run migrations **once** (in a deployment job, or a
    dedicated container) rather than at the startup of every replica.

## Checklist

- [ ] `APP_ENV=production`
- [ ] settings from environment variables, no `.env` in the repository
- [ ] `remige migrate --force` on every deployment, before the restart
- [ ] `MAIL_DRIVER=smtp`, with STARTTLS or SSL
- [ ] `STORAGE_ROOT` and `LOG_FILE` on a disk that survives deployments
- [ ] `DB_POOL=true` with PostgreSQL, and `workers × DB_POOL_MAX` below `max_connections`
- [ ] `database/exports/` and `storage/` kept out of git
