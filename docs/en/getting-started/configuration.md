# Configuration

## The `.env` file

A Remige application's settings live in **environment variables** and, for convenience, in a
**`.env`** file in the folder the application starts from:

```ini title=".env"
APP_NAME="My shop"
APP_ENV=local
DATABASE_URL=sqlite:///database.sqlite3
MAIL_DRIVER=log
```

- One line per setting, `KEY=value`. The `export` prefix, `#` comments (including at the end
  of a line, after a space) and values in single or double quotes are all allowed.
- **Real environment variables take precedence** over the file: in production you set them on
  the server or in the container, and `.env` is for development.
- A malformed line stops startup (Remige's messages are in Italian; "riga 3: atteso" means
  "line 3: expected"): `.env, riga 3: atteso CHIAVE=valore, trovato '...'`.

!!! warning "Keep `.env` out of git"

    It holds passwords and keys. Commit a `.env.example` with the keys and dummy values
    instead, and add `.env` to `.gitignore`.

## Reading settings

Every `Application` has a `Config`, which you ask for in the constructor like any other
service:

```python
from remige import Config


class Welcome:
    def __init__(self, config: Config) -> None:
        self.app_name = config.get_str("APP_NAME", "My app")
        self.trial_days = config.get_int("TRIAL_DAYS", 30)
        self.debug = config.get_bool("DEBUG", False)
```

| Method | Returns |
|---|---|
| `get(key, default=None)` | the text, or `default` |
| `require(key)` | the text; `ConfigError` if missing |
| `get_str(key, default)` | the text |
| `get_int(key, default)` / `get_float(key, default)` | the number; `ConfigError` if it isn't a number |
| `get_bool(key, default)` | `True` for `1`, `true`, `yes`, `on`, `si`, `sì`; `False` for `0`, `false`, `no`, `off` or empty; otherwise `ConfigError` |
| `get_path(key, default)` | a `Path` |
| `key in config` | whether the setting is present |

Your own settings don't need to be declared anywhere: add them to `.env` and read them.

## A `Config` written by hand

`Application()` reads `.env` and the environment on its own. To pass it specific settings (in
a test, in a script) you write the `Config` by hand: then `.env` is not read.

```python
from remige import DEFAULT_PROVIDERS, Application, Config

config = Config({"DATABASE_URL": "sqlite:///:memory:", "MAIL_DRIVER": "log"})
app = Application(providers=DEFAULT_PROVIDERS, config=config)
```

`Config.load(env_file=".env.test")` reads a different file (or none, with `env_file=None`),
and then the environment.

## Settings are checked at startup

Each built-in module's provider creates its service when the application starts. A
`DATABASE_URL` without a driver, a missing `MAIL_HOST` with `MAIL_DRIVER=smtp` or a wrong
`LOG_LEVEL` stop `Application(...)` with a clear `ConfigError`, instead of failing a user's
first request:

```text
ConfigError: DATABASE_URL=postgresql://user@localhost/db richiede il pacchetto 'psycopg':
installalo con `pip install "remige[postgres]"`.
```

Database connections, on the other hand, are only opened when needed.

## The environment: `APP_ENV`

`APP_ENV` says where the application runs: `local` (the default), `testing`, `staging`,
`production`, or whatever you use. Remige looks at a single value: with
**`APP_ENV=production`** the commands that modify the database ask for confirmation (see
[Deployment](deployment.md#confirmations-in-production)). Read it in your own code too:

```python
if config.get_str("APP_ENV", "local") == "production":
    ...
```

## All settings

### Application

| Setting | Default | What it does |
|---|---|---|
| `APP_NAME` | none | the application name (also the logger name, if `LOG_NAME` is not set) |
| `APP_ENV` | `local` | the environment; `production` turns on command confirmations |

### Database

| Setting | Default | What it does |
|---|---|---|
| `DATABASE_URL` | `sqlite:///database.sqlite3` | the database: `sqlite:///file.db`, `sqlite:///:memory:`, `sqlite:////absolute/path.db`, `postgresql://user:password@host:5432/name` |
| `DB_POOL` | `false` | connection pooling (PostgreSQL) |
| `DB_POOL_MIN` | `1` | connections always kept open |
| `DB_POOL_MAX` | `10` | maximum connections, per process |
| `DB_POOL_TIMEOUT` | the pool's own (30 s) | seconds to wait for a free connection |
| `MIGRATIONS_PATH` | `database/migrations` | the migrations folder |
| `MIGRATIONS_TABLE` | `migrations` | the table that records the migrations that have run |
| `SEEDERS_PATH` | `database/seeders` | the seeders folder |
| `SCHEMA_PATH` | `database/schema` | where `schema:dump` saves the schema |
| `IMPORTS_PATH` | `database/imports` | the SQL files to load (`db:import`, `schema:import --file`, `run_sql_file`) |
| `EXPORTS_PATH` | `database/exports` | the SQL files written (`db:export`, `--output`) |
| `STUBS_PATH` | `stubs` | your own templates for `make:migration` and `make:seeder` |

### Mail

| Setting | Default | What it does |
|---|---|---|
| `MAIL_DRIVER` | `log` | `log` writes emails to the log, `smtp` sends them |
| `MAIL_HOST` | required with `smtp` | the SMTP server |
| `MAIL_PORT` | `587` | the port |
| `MAIL_USERNAME` / `MAIL_PASSWORD` | none | the credentials (without them, no login) |
| `MAIL_STARTTLS` | `true` | encrypts the connection with STARTTLS |
| `MAIL_SSL` | `false` | direct SSL connection (usually port 465) |
| `MAIL_FROM` | none | the default sender |
| `MAIL_INSECURE_LOGIN` | `false` | allows logging in without encryption (local servers only) |

### Storage

| Setting | Default | What it does |
|---|---|---|
| `STORAGE_DRIVER` | `local` | `local` (a folder on disk) or `memory` |
| `STORAGE_ROOT` | `storage` | the folder used by `local` |

### Cache

| Setting | Default | What it does |
|---|---|---|
| `CACHE_DRIVER` | `memory` | the in-process memory cache |
| `CACHE_TTL` | no expiry | the default lifetime, in seconds |

### Log

| Setting | Default | What it does |
|---|---|---|
| `LOG_NAME` | `APP_NAME`, or `app` | the logger name |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` |
| `LOG_FILE` | none | the file; without it, logs go to standard error |
| `LOG_FORMAT` | `%(asctime)s %(levelname)-8s %(name)s: %(message)s` | the `logging` format |

### The CLI

| Environment variable | What it does |
|---|---|
| `REMIGE_APP` | where `remige` finds the application, e.g. `my_project.app:app` (see [Console](../basics/console.md)) |

## A complete `.env.example`

```ini title=".env.example"
APP_NAME="My app"
APP_ENV=local

# Database (PostgreSQL: pip install "remige[postgres]")
DATABASE_URL=sqlite:///database.sqlite3
# DATABASE_URL=postgresql://user:password@localhost:5432/name
# DB_POOL=true
# DB_POOL_MAX=10

# Mail: "log" in development, "smtp" in production
MAIL_DRIVER=log
# MAIL_HOST=smtp.example.com
# MAIL_USERNAME=
# MAIL_PASSWORD=
# MAIL_FROM=noreply@example.com

STORAGE_DRIVER=local
STORAGE_ROOT=storage

CACHE_DRIVER=memory
# CACHE_TTL=300

LOG_LEVEL=INFO
# LOG_FILE=storage/logs/app.log
```
