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
from remige import Application, Config, DatabaseProvider, MailProvider

config = Config({"DATABASE_URL": "sqlite:///:memory:", "MAIL_DRIVER": "log"})
app = Application(providers=[DatabaseProvider, MailProvider], config=config)
```

`Config.load(env_file=".env.test")` reads a different file (or none, with `env_file=None`),
and then the environment.

## Settings are checked at startup

The provider of each enabled module creates its service when the application starts. A
`DATABASE_URL` without a driver, a missing `MAIL_HOST` with `MAIL_DRIVER=smtp` or a wrong
`LOG_LEVEL` stop `Application(...)` with a clear `ConfigError`, instead of failing a user's
first request:

```text
ConfigError: DATABASE_URL=postgresql://user@localhost/db richiede il pacchetto 'psycopg':
installalo con `pip install "remige[postgres]"`.
```

Database connections, on the other hand, are only opened when needed.

!!! tip "Checking the configuration before a deploy"

    You don't need a dedicated command: **every `remige` command checks `.env` as soon as it
    starts**, before doing anything else. In a deploy the first step, usually `remige migrate`,
    is already the check: with a wrong setting it stops with the message and exit code `1`, and
    the deploy doesn't go on.

    ```console
    $ remige migrate
    Errore: 'MAIL_PORT' deve essere un numero intero, non '25x'.
    $ echo $?
    1
    ```

    This checks how the settings are written, not whether the services answer. For that there
    is [`remige health`](../digging-deeper/health.md#3-the-remige-health-command): it connects
    to the database and the other services and, with `HEALTH_MAIL=true`, to the mail server
    too, with username and password. `remige health --ready` exits with `1` if a critical
    service doesn't answer.

    Three things to know:

    - **One error at a time**: Remige stops at the first one. You fix it and run again.
    - **The enabled modules and the chosen drivers are checked**: `MAIL_PORT` counts only with
      `MAIL_DRIVER=smtp`, `DB_POOL_MAX` only with `DatabaseProvider`.
    - **A misspelled name doesn't show**: `LOG_LEVLE=INFO` is ignored, and the default applies.
      If a setting seems to have no effect, compare its name with
      [All settings](#all-settings).

## The environment: `APP_ENV`

`APP_ENV` says where the application runs: `local` (the default), `testing`, `staging`,
`production`, or whatever you use. Remige looks at a single value: with
**`APP_ENV=production`** the commands that modify the database ask for confirmation (see
[Deployment](deployment.md#confirmations-in-production)). Read it in your own code too:

```python
if config.get_str("APP_ENV", "local") == "production":
    ...
```

## The time zone: the `TZ` variable

`TZ` is **not** a Remige setting: it is a **standard variable of Linux, macOS and other Unix
systems**, which says which time zone a process lives in. Every program reads it on its own:
the system, Python (`datetime.now()`, `time.localtime()`), the timestamps in the logs, and so
also the [scheduler](../digging-deeper/scheduling.md), whose times are the server's.

```bash
$ date
Fri Dec 11 17:30:00 UTC 2026
$ TZ=Europe/Rome date
Fri Dec 11 18:30:00 CET 2026
```

Without `TZ`, a program uses the system's time zone. On a computer that is usually yours; in
**containers** (Docker, Kubernetes, Cloud Run) it is almost always **UTC**, one or two hours
behind Italy. To change it, set `TZ` where the process starts:

=== "Dockerfile"

    ```dockerfile
    ENV TZ=Europe/Rome
    ```

=== "Kubernetes"

    ```yaml
    env:
      - name: TZ
        value: Europe/Rome
    ```

=== "systemd"

    ```ini
    [Service]
    Environment=TZ=Europe/Rome
    ```

=== "Terminal"

    ```bash
    TZ=Europe/Rome remige schedule:work
    ```

- The names are like `Europe/Rome`, `UTC`, `America/New_York`. Very small images may not have
  the list of time zones: `pip install tzdata` adds it for Python.
- `TZ` changes the time of the **whole** process. To change only the scheduler's times there
  is `SCHEDULE_TIMEZONE`, a Remige setting.
- It doesn't change the data already saved: the queue's times are Unix seconds, the same in
  every time zone. The database has its own time zone setting (on PostgreSQL, `timezone`).
- Many teams keep servers in UTC on purpose and only convert when showing times to people:
  it avoids surprises with daylight saving time. Both choices are fine, as long as you know
  which one you made.

## All settings

Each group applies only if its module is enabled, that is if its provider is in
`ENABLED_PROVIDERS` ([Enabling modules](../digging-deeper/modules.md#enabling-modules)): for
example, without `MailProvider` the `MAIL_*` settings are neither read nor checked.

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
| `STUBS_PATH` | `stubs` | your own templates for the `make:*` commands |

### Mail

| Setting | Default | What it does |
|---|---|---|
| `MAIL_DRIVER` | `log` | `log` writes emails to the log, `file` saves them as `.eml`, `smtp` sends them, `failover` tries several transports |
| `MAIL_FROM` | none | the default sender, e.g. `Shop <noreply@shop.com>` |
| `MAIL_REPLY_TO` | none | where replies go, if the email doesn't say |
| `MAIL_TO_OVERRIDE` | none | in staging: every email goes only to these addresses |
| `MAIL_QUEUE` | the default queue | the queue of emails sent with `queue()` |
| `MAIL_HOST` | required with `smtp` | the SMTP server |
| `MAIL_PORT` | `587` | the port (`465` with `MAIL_SSL=true`) |
| `MAIL_USERNAME` / `MAIL_PASSWORD` | none | the credentials (without them, no login) |
| `MAIL_STARTTLS` | `true` | encrypts the connection with STARTTLS |
| `MAIL_SSL` | `false` | direct SSL connection (usually port 465) |
| `MAIL_TIMEOUT` | `10` | seconds to wait for the SMTP server |
| `MAIL_KEEPALIVE` | `0` | seconds to reuse the SMTP connection after a send (e.g. `30` in the worker; see [Mail](../digging-deeper/mail.md#reusing-the-connection-mail_keepalive)) |
| `MAIL_INSECURE_LOGIN` | `false` | allows logging in without encryption (local servers only) |
| `MAIL_PATH` | `storage/mail` | the folder of `.eml` files with `MAIL_DRIVER=file` |
| `MAIL_FAILOVER` | required with `failover` | the transports in order, e.g. `smtp,backup,log` (see [Mail](../digging-deeper/mail.md#failover-a-backup-server)) |

### Storage

| Setting | Default | What it does |
|---|---|---|
| `STORAGE_DRIVER` | `local` | `local` (a folder on disk) or `memory` |
| `STORAGE_ROOT` | `storage` | the folder used by `local` |

### Cache

| Setting | Default | What it does |
|---|---|---|
| `CACHE_DRIVER` | `memory` | `memory` (in the process's memory) or `database` (in a table, shared by every process and pod) |
| `CACHE_TTL` | no expiry | the default lifetime, in seconds |
| `CACHE_TABLE` | `cache` | the `CACHE_DRIVER=database` table; set it before `remige cache:table` |

They apply only with `CacheProvider` among the providers. See
[Cache](../digging-deeper/cache.md#enabling-it).

### Log

| Setting | Default | What it does |
|---|---|---|
| `LOG_NAME` | `APP_NAME`, or `app` | the logger name |
| `LOG_LEVEL` | `DEBUG`; `INFO` with `APP_ENV=production` | the minimum level: `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` |
| `LOG_CHANNELS` | `console`; `file` if `LOG_FILE` is set | where the log goes: `console`, `file`, `daily`, `null`, each with its own level if needed (`daily:WARNING`) |
| `LOG_FILE` | none | the file of the `file` and `daily` channels |
| `LOG_RETENTION_DAYS` | `14` | how many days of files `daily` keeps, today included |
| `LOG_FORMAT` | `text` | `text` (date, level, name, message), `json` (for programs that collect the logs), or a `logging` format |

### Events

| Setting | Default | What it does |
|---|---|---|
| `EVENTS_PATH` | `app/events` | the folder of `make:event` |
| `LISTENERS_PATH` | `app/listeners` | the folder of `make:listener` |

### Queues

| Setting | Default | What it does |
|---|---|---|
| `QUEUE_DRIVER` | `sync` | `sync` (the job runs at once) or `database` (a table and `remige queue:work`) |
| `QUEUE_NAME` | `default` | the queue of jobs that don't name one, and the one `queue:work` serves |
| `QUEUE_TABLE` | `jobs` | the jobs table |
| `QUEUE_FAILED_TABLE` | `failed_jobs` | the failed jobs table |
| `QUEUE_RETRY_AFTER` | `90` | seconds after which a job taken by a worker that never finished it is available again |
| `JOBS_PATH` | `app/jobs` | the folder of `make:job` |

See [Queues and jobs](../digging-deeper/queues.md).

### Scheduler

| Setting | Default | What it does |
|---|---|---|
| `SCHEDULE_TIMEZONE` | the server's | the time zone of the tasks' times, e.g. `Europe/Rome` |
| `SCHEDULE_TABLE` | `scheduled_tasks` | the tasks table: state of the last run and locks of `without_overlapping` (needs the database) |

See [Task scheduling](../digging-deeper/scheduling.md).

### Security

| Setting | Default | What it does |
|---|---|---|
| `APP_KEY` | none | the key for signing and encrypting, at least 32 characters (`remige key:generate`); only `Signer` and `Encrypter` need it |
| `APP_PREVIOUS_KEYS` | none | the old keys, separated by commas: valid only for reading back |
| `HASH_SCRYPT_N` | `16384` | the scrypt cost for passwords (`1024` in tests) |

See [Passwords, signing and encryption](../digging-deeper/security.md).

### Health

| Setting | Default | What it does |
|---|---|---|
| `HEALTH_TIMEOUT` | `5` | maximum seconds for a health check |
| `HEALTH_TOKEN` | none | in production, whoever sends it (`Authorization: Bearer ...`) sees the details of `/readyz` and `/healthz` |
| `HEALTH_QUEUE_MAX_WAIT` | `300` | seconds beyond which a waiting job is late |
| `HEALTH_SCHEDULE_MAX_DELAY` | `180` | seconds of tolerance for the scheduler's tasks |
| `HEALTH_MAIL` | `false` | `true` to check the SMTP server too |

See [Application health](../digging-deeper/health.md).

### The CLI

| Environment variable | What it does |
|---|---|
| `REMIGE_APP` | where `remige` finds the application, e.g. `my_project.app:app` (see [Console](../basics/console.md)) |

## A complete `.env.example`

```ini title=".env.example"
APP_NAME="My app"
APP_ENV=local
# The key for signing and encrypting: remige key:generate creates it in .env (never in git)
APP_KEY=

# Database (PostgreSQL: pip install "remige[postgres]")
DATABASE_URL=sqlite:///database.sqlite3
# DATABASE_URL=postgresql://user:password@localhost:5432/name
# DB_POOL=true
# DB_POOL_MAX=10

# Mail: "log" or "file" in development, "smtp" in production
MAIL_DRIVER=log
MAIL_FROM="Shop <noreply@example.com>"
# MAIL_HOST=smtp.example.com
# MAIL_PORT=587
# MAIL_USERNAME=
# MAIL_PASSWORD=
# MAIL_TO_OVERRIDE=qa@example.com   # in staging

STORAGE_DRIVER=local
STORAGE_ROOT=storage

CACHE_DRIVER=memory
# CACHE_TTL=300

# LOG_LEVEL=INFO   # default: DEBUG, INFO with APP_ENV=production
# LOG_CHANNELS=console,daily:WARNING   # default: console (the terminal)
# LOG_FILE=storage/logs/app.log        # for file and daily
# LOG_RETENTION_DAYS=14                # daily: how many days to keep
# LOG_FORMAT=json                     # default: text

# Queue: "sync" in development, "database" + remige queue:work in production
QUEUE_DRIVER=sync
# QUEUE_RETRY_AFTER=90

# Scheduler: the server's time zone unless set
# SCHEDULE_TIMEZONE=Europe/Rome

# Health: in production, the token to see the details of /healthz
# HEALTH_TOKEN=
```
