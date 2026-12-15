# Class-based CLI

Remige includes a small CLI (`app.console`) for terminal commands. Each command is a
subclass of `Command` and runs **inside an isolated scope**: it asks for its dependencies in
the constructor, like any other service.

> **Every application can add its own commands.** If you install Remige you are not limited to
> the built-in commands (`migrate`, `db:seed`, ...): you can write as many as your project needs
> (data imports, reports, periodic cleanups, sending emails, ...) and run them with the same
> `remige` command, next to the built-in ones. It takes three steps:
>
> 1. write a subclass of `Command` ([below](#writing-a-command));
> 2. register it in the `boot()` of one of your application's providers ([Registering it](#registering-it));
> 3. run it with `remige name:command` ([Running it](#running-it-with-remige)).
>
> The built-in commands are written the same way: they have no privileges over yours.

!!! note "Remige's CLI speaks Italian"
    Remige's own messages, the help of the built-in commands and the names of their
    placeholders (`CARTELLA`, `TABELLA`, `NOME`, ...) are in Italian. The terminal output on
    this page is shown exactly as Remige prints it.

## Writing a command

```python
import argparse
from remige import Command

class ReportUsersCommand(Command):
    name = "report:users"
    help = "Show how many users signed up in the last few days"

    def __init__(self, users: UserRepository) -> None:
        self.users = users

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--days", type=int, default=7, help="how many days to consider")

    def handle(self, args: argparse.Namespace) -> int:
        print(f"New users: {self.users.registered_in_last(args.days)}")
        return 0
```

- `name`: the name used to invoke the command;
- `help`: the description shown by `--help`;
- `configure()`: arguments and options, with the standard `ArgumentParser`;
- `handle()`: the actual work. It can also be `async def`.

## Registering it

In the `boot()` of a provider, your application's one:

```python
# providers/app_provider.py
from remige import ServiceProvider

class AppProvider(ServiceProvider):
    def boot(self) -> None:
        self.app.console.add(ReportUsersCommand, ImportCsvCommand)
```

```python
# bootstrap/app.py
from providers.app_provider import AppProvider
from remige import Application

ENABLED_PROVIDERS = [
    AppProvider,  # adds your commands in boot()
]

app = Application(providers=ENABLED_PROVIDERS)
```

The modules' commands (`migrate`, `queue:work`...) exist only when their provider is in the list:
see [Built-in commands](#built-in-commands).

## Running it with `remige`

Commands are always run with `remige`. From the project
folder:

```text
$ remige --help                  # all commands: yours and those of the enabled modules (or just `remige`)
$ remige report:users --help     # arguments and options of a command
$ remige --version               # the Remige version (also -V)
$ remige report:users --days 30
New users: 42
```

`remige --help` shows usage, options and commands, grouped by prefix (`db:`, `make:`,
`migrate`, ..., and yours, e.g. `report:`). Here the application has the database module enabled:

```text
$ remige --help
uso: remige <comando> [argomenti] [opzioni]

Remige 0.1.0a6: i comandi dell'applicazione.

opzioni:
  -h, --help            mostra questo aiuto ed esce
  -V, --version         mostra la versione ed esce
  --app MODULO:VARIABILE
                        l'applicazione da usare (default: bootstrap/app.py,
                        app.py o main.py)

comandi:
 db
  db:export           Scrive schema e dati in SQL (un file, o uno per tabella),
                      per questo database o per un altro
  db:import           Esegue i file SQL della cartella degli import (o una
                      sottocartella, o un file) in una transazione
  db:seed             Riempie il database con i seeder (DatabaseSeeder o
                      --class)
 make
  make:migration      Crea il file di una nuova migrazione
  make:seeder         Crea il file di un nuovo seeder
 migrate
  migrate             Esegue le migrazioni in sospeso
  ...
 report
  report:users        Show how many users signed up in the last few days

Aiuto su un comando: remige <comando> --help
```

A command's help lists its arguments and options, with the `help=` text of
`add_argument` (give it a readable `metavar` too, e.g. `metavar="DAYS"`):

```text
$ remige report:users --help
uso: remige report:users [-h] [--days DAYS]

Show how many users signed up in the last few days

opzioni:
  -h, --help   mostra questo aiuto ed esce
  --days DAYS  how many days to consider
```

A mistyped command gets a suggestion:

```text
$ remige migrat
Comando 'migrat' sconosciuto.
Forse cercavi: migrate, migrate:reset, migrate:fresh
I comandi disponibili: remige --help
```

Commands without a prefix (e.g. `serve`) end up in the `generali` group; giving yours a prefix
(`report:users`, `report:sales`) keeps them together in the list.

`remige` finds `bootstrap/app.py` on its own. It looks for the `app` variable, in this order:

1. where given with `remige --app module:variable ...`;
2. in the `REMIGE_APP` environment variable (same format), e.g. `REMIGE_APP=my_project.app:app`;
3. in `bootstrap/app.py`, `app.py` or `main.py` in the current folder.

**If it doesn't find one, it doesn't make one up.** In a folder that isn't a project (or that has
none of those files) only `remige new`, `remige --help` and `remige --version` work: the help shows
just `new`. Every other command stops, without touching anything:

```text
$ remige migrate
Errore: Nessuna applicazione trovata in questa cartella (cercate: bootstrap/app.py, app.py, main.py, con una variabile `app`).
Crea un progetto con `remige new`, o indica la tua applicazione con `remige --app modulo:app`.
```

("No application found in this folder... Create a project with `remige new`, or point to your
application with `remige --app module:app`.") So a `remige migrate` run in the wrong folder never
touches a database by mistake, even if there is a `.env` with a `DATABASE_URL` there.

If `remige` is not on the `PATH` (e.g. a virtualenv that isn't activated), `python -m remige ...`
does the same thing.

If a command fails, `remige` writes it to the log and exits with code `1`:

```text
$ remige migrate
2026-12-15 10:12:40,551 ERROR    remige: Comando migrate fallito: La migrazione '2026_03_01_000000_add_phone_to_users_table' (up) è fallita: ...
```

("Command migrate failed".) A Remige error has a message that says what to do, without a
traceback; any other error also has the traceback. If the log goes to a file and not to the
terminal ([`LOG_CHANNELS`](../digging-deeper/logging.md#where-the-log-goes-the-channels)), the
terminal says where to look
(`Comando fallito: i dettagli sono nel log (storage/logs/app-2026-12-15.log).`). The errors that come
before the application exists, like the one above, stay `Errore: ...` on the standard error.
All the cases are in [Logging](../digging-deeper/logging.md#errors-nobody-handles).

**At the end of every command**, even after an error or a Ctrl+C, `remige` closes the
application's services with `app.shutdown()`: the database connection pool, the SMTP connection
kept open by [`MAIL_KEEPALIVE`](../digging-deeper/mail.md#reusing-the-connection-mail_keepalive),
and any `app_singleton` of yours with a `close()` method. For an `async` command the closing
happens with `await app.shutdown_async()`, in the command's own event loop: async pools are tied
to it. `app.console.run([...])`, which tests use, closes nothing instead: services stay ready for
the next command.

## Exit codes

`remige` exits with these codes, useful in scripts and deployments:

- `0` — command run, `--help`, `--version`, or no command (prints the help);
- `2` — unknown command or invalid arguments (the `argparse` convention);
- the value returned by `handle()` if it is an `int` (`None` counts as `0`).

## Built-in commands

The built-in commands come with the modules: each one exists only if its module's provider is
among the application's providers (see
[Enabling modules](../digging-deeper/modules.md#enabling-modules)). There are 33 in all. The
guides explain
the why; this is the complete reference: every argument, every option, the combinations that
are allowed and those that are rejected.

| Group | Commands | Guide |
|---|---|---|
| migrations | `make:migration`, `migrate`, `migrate:status`, `migrate:rollback`, `migrate:reset`, `migrate:refresh`, `migrate:fresh` | [Migrations](../database/migrations.md) |
| schema | `schema:dump`, `schema:import` | [Migrations §7-8](../database/migrations.md#7-the-schema-in-a-file-schemadump), [Import and export §5](../database/import-export.md#5-schemaimport-from-sql-to-migrations) |
| seeders | `make:seeder`, `db:seed` | [Seeders](../database/seeding.md) |
| import and export | `db:export`, `db:import` | [Import and export](../database/import-export.md) |
| cache | `cache:table`, `cache:clear`, `cache:prune` | [Cache](../digging-deeper/cache.md#commands) |
| events | `event:list`, `make:event`, `make:listener` | [Events](../digging-deeper/events.md#commands) |
| queues | `queue:work`, `queue:table`, `queue:failed`, `queue:retry`, `queue:forget`, `queue:flush`, `make:job` | [Queues and jobs](../digging-deeper/queues.md#commands) |
| scheduler | `schedule:run`, `schedule:work`, `schedule:list`, `schedule:table`, `schedule:prune` | [Task scheduling](../digging-deeper/scheduling.md#commands) |
| security | `key:generate` | [Passwords, signing and encryption](../digging-deeper/security.md#3-the-secret-key-app_key) |
| health | `health` | [Application health](../digging-deeper/health.md#3-the-remige-health-command) |

`remige --help` lists them all, together with yours. Your command names must not clash with
the built-in ones.

On top of these there is always `remige new`, which creates a new project and works even
outside a project: see [Creating a project](../getting-started/installation.md#creating-a-project-remige-new).

### Common rules

**Folders and files.** Each command has its own folders, taken from the settings:

| Setting | Default | Used by |
|---|---|---|
| `MIGRATIONS_PATH` | `database/migrations` | the `make:migration`, `migrate*`, `schema:*` commands (or `--path`) |
| `SEEDERS_PATH` | `database/seeders` | `make:seeder`, `db:seed` (or `--path`) |
| `EXPORTS_PATH` | `database/exports` | `db:export`, `--output` |
| `IMPORTS_PATH` | `database/imports` | `db:import`, `schema:import --file` |

A file passed to `db:export`, `db:import`, `--output` and `--file` is relative to its
folder, **unless** it is absolute or starts with `./` or `../`: then it is used as is (from the
current folder). `--path`, on the other hand, is always a normal path, relative to the current
folder.

```text
$ remige db:export backup.sql            # database/exports/backup.sql
$ remige db:export ./backup.sql          # ./backup.sql
$ remige db:export /tmp/backup.sql       # /tmp/backup.sql
$ remige db:import ../other/data.sql     # ../other/data.sql
```

**`--dialect`** is the database the SQL is (or must be) written for: `sqlite`,
`postgresql` (or `postgres`), or one [you added](../database/new-database.md). An unknown
name stops right away, before writing anything.

**Production and `--force`.** With `APP_ENV=production` the commands that change the database
ask for confirmation (`[s/N]`). Without a terminal (an automated deployment) they cannot ask:
they refuse, and you need `--force`. Outside production `--force` changes nothing.

| Asks for confirmation (has `--force`) | Never asks |
|---|---|
| `migrate`, `migrate:rollback`, `migrate:reset`, `migrate:refresh`, `migrate:fresh`, `db:seed`, `db:import` | `make:migration`, `make:seeder`, `migrate:status`, `schema:dump`, `schema:import`, `db:export`, and `--pretend` |

```text
$ APP_ENV=production remige migrate
Siamo in produzione (APP_ENV=production). Procedere? [s/N] n
Comando annullato.
$ APP_ENV=production remige migrate --force        # in the deployment
Eseguita: 2026_12_10_090000_create_users_table
```

The exit code is `0` if the command succeeded, `1` if it stopped (confirmation denied,
missing file, incompatible options), `2` if the arguments are invalid.

### `make:migration`

```text
remige make:migration NOME [--path CARTELLA]
```

| Argument / option | What it does |
|---|---|
| `NOME` | required: what the migration does, in `snake_case`. `create_<table>_table` creates a skeleton with `create()`, the others with `table()` |
| `--path CARTELLA` | writes to another folder instead of `MIGRATIONS_PATH` |

```text
$ remige make:migration create_posts_table
Creata: database/migrations/2026_12_11_093000_create_posts_table.py
$ remige make:migration add_slug_to_posts_table
Creata: database/migrations/2026_12_11_093512_add_slug_to_posts_table.py
$ remige make:migration create_audit_table --path database/audit
Creata: database/audit/2026_12_11_094001_create_audit_table.py
```

### `migrate`

```text
remige migrate [--step] [--seed] [--force] [--path CARTELLA]
remige migrate --pretend [--output FILE] [--dialect DATABASE] [--path CARTELLA]
```

| Option | What it does |
|---|---|
| (none) | runs the pending migrations, all in one batch. If the database is empty and there is a saved schema (`schema:dump`), it loads it first |
| `--step` | one batch per migration: `migrate:rollback` then undoes them one at a time |
| `--seed` | after the migrations, runs `DatabaseSeeder` |
| `--force` | in production, doesn't ask for confirmation |
| `--pretend` | shows the SQL of the pending migrations without running it (doesn't ask for confirmation) |
| `--output FILE` | with `--pretend`: writes the SQL to `EXPORTS_PATH/FILE`, ready to run, with the `migrations` table |
| `--dialect DATABASE` | with `--pretend`: the SQL for another database, **from scratch** (all migrations, not just the pending ones) |
| `--path CARTELLA` | the migrations of another folder |

Combinations:

| Command | Result |
|---|---|
| `remige migrate` | runs |
| `remige migrate --step` | runs, one batch per migration |
| `remige migrate --seed` | runs, then the seeders |
| `remige migrate --step --seed --force` | all together, in production without asking |
| `remige migrate --pretend` | SQL on screen, for this database |
| `remige migrate --pretend --dialect postgresql` | SQL on screen, for PostgreSQL, from scratch |
| `remige migrate --pretend --output install.sql` | SQL in `database/exports/install.sql` |
| `remige migrate --pretend --output install.sql --dialect postgresql` | SQL for PostgreSQL in a file, from scratch |
| `remige migrate --output x.sql` / `--dialect ...` without `--pretend` | rejected: `--output e --dialect vanno con --pretend.` |

`--step` and `--seed` have no effect with `--pretend`: `--pretend` runs nothing.

```text
$ remige migrate
Eseguita: 2026_12_10_090000_create_users_table
Eseguita: 2026_12_11_090000_add_email_to_users_table
$ remige migrate
Nessuna migrazione da eseguire.
$ remige migrate --pretend
2026_12_11_100000_create_posts_table
  CREATE TABLE "posts" ("id" INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL, ...)
$ remige migrate --pretend --output install-pg.sql --dialect postgresql
SQL scritto: database/exports/install-pg.sql
$ remige migrate --seed
Eseguita: 2026_12_11_100000_create_posts_table
Seeder eseguito: DatabaseSeeder
```

### `migrate:status`

```text
remige migrate:status [--path CARTELLA]
```

One line per migration: the batch it was run in, or `in sospeso` (pending).

```text
$ remige migrate:status
batch 1      2026_12_10_090000_create_users_table
batch 2      2026_12_11_090000_add_email_to_users_table
in sospeso   2026_12_11_100000_create_posts_table
$ remige migrate:status --path database/audit
Nessuna migrazione in database/audit.
```

### `migrate:rollback`

```text
remige migrate:rollback [--step N] [--force] [--path CARTELLA]
remige migrate:rollback --pretend [--output FILE] [--step N] [--path CARTELLA]
```

| Option | What it does |
|---|---|
| (none) | undoes the last batch (with `down()`, from the last to the first) |
| `--step N` | undoes the last `N` migrations, from any batch |
| `--pretend` | shows the SQL of `down()` without running it |
| `--output FILE` | with `--pretend`: writes it to `EXPORTS_PATH/FILE` |
| `--force` | in production, doesn't ask for confirmation |
| `--path CARTELLA` | the migrations of another folder |

`--output` without `--pretend` is rejected (`--output va con --pretend.`). Rollback has no
`--dialect`: the SQL of `down()` is always for the connected database.

```text
$ remige migrate:rollback
Annullata: 2026_12_11_100000_create_posts_table
$ remige migrate:rollback --step 2
Annullata: 2026_12_11_090000_add_email_to_users_table
Annullata: 2026_12_10_090000_create_users_table
$ remige migrate:rollback --pretend --step 1
2026_12_11_100000_create_posts_table
  DROP TABLE "posts"
$ remige migrate:rollback --pretend --output rollback.sql
SQL scritto: database/exports/rollback.sql
```

### `migrate:reset`

```text
remige migrate:reset [--force] [--path CARTELLA]
```

Undoes **all** the migrations that were run, with `down()`, from the last to the first.

```text
$ remige migrate:reset
Annullata: 2026_12_11_090000_add_email_to_users_table
Annullata: 2026_12_10_090000_create_users_table
$ APP_ENV=production remige migrate:reset --force
```

### `migrate:refresh`

```text
remige migrate:refresh [--step N] [--seed] [--force] [--path CARTELLA]
```

| Option | What it does |
|---|---|
| (none) | undoes all migrations and runs them again |
| `--step N` | undoes and reruns only the last `N` |
| `--seed` | runs `DatabaseSeeder` at the end |
| `--force`, `--path` | as above |

```text
$ remige migrate:refresh                  # everything from scratch, with down() and up()
$ remige migrate:refresh --step 1         # redo only the last one, while you write it
$ remige migrate:refresh --seed           # from scratch, with the test data
$ remige migrate:refresh --step 2 --seed --force
```

### `migrate:fresh`

```text
remige migrate:fresh [--seed] [--force] [--path CARTELLA]
```

Drops **all tables** (without `down()`: including those created by hand) and reruns the
migrations. It is the fastest way to start over in development; in production it needs
confirmation.

```text
$ remige migrate:fresh
Tabelle eliminate: 2
Eseguita: 2026_12_10_090000_create_users_table
$ remige migrate:fresh --seed
$ remige migrate:fresh --path database/audit
```

### `schema:dump`

```text
remige schema:dump [--prune] [--path CARTELLA]
```

| Option | What it does |
|---|---|
| (none) | saves the schema and the list of migrations run to `database/schema/<database>-schema.sql` |
| `--prune` | then deletes the migration files now contained in the schema |
| `--path CARTELLA` | the migrations folder to record (and to delete with `--prune`) |

On PostgreSQL it uses `pg_dump`, which must be installed. A `migrate` on an empty database
loads the schema first and then runs only the newer migrations.

```text
$ remige schema:dump
Schema salvato: database/schema/sqlite-schema.sql
$ remige schema:dump --prune
Schema salvato: database/schema/sqlite-schema.sql
Cancellata: 2026_12_10_090000_create_users_table
Cancellata: 2026_12_11_090000_add_email_to_users_table
```

### `schema:import`

```text
remige schema:import [--table TABELLA ...] [--name NOME] [--path CARTELLA]
remige schema:import --file FILE [--dialect DATABASE] [--table TABELLA ...] [--name NOME] [--path CARTELLA]
```

| Option | What it does |
|---|---|
| (none) | writes a migration with **all** the tables in the database, and records it as already run (the tables already exist) |
| `--table TABELLA` | only this table; repeatable: `--table users --table posts` |
| `--file FILE` | reads the tables from an SQL file in `IMPORTS_PATH` instead of the database; the migration is **not** recorded, `migrate` will run it |
| `--dialect DATABASE` | with `--file`: which database the file is written for (default: its header, or the connected database) |
| `--name NOME` | the migration name (default `import_schema`) |
| `--path CARTELLA` | where to write it |

`--dialect` without `--file` is rejected (`--dialect va con --file.`); a `--file` that doesn't
exist stops with `Il file '...' non esiste.`

```text
$ remige schema:import
Creata: database/migrations/2026_12_11_120000_import_schema.py (tabelle: posts, users)
Registrata come già eseguita: le tabelle ci sono già.
$ remige schema:import --table users --name create_users_table
Creata: database/migrations/2026_12_11_120100_create_users_table.py (tabelle: users)
Registrata come già eseguita: le tabelle ci sono già.
$ remige schema:import --file legacy.sql --dialect postgresql --name import_legacy
Creata: database/migrations/2026_12_11_120200_import_legacy.py (tabelle: customers, orders)
$ remige schema:import --file legacy.sql --table customers
Creata: database/migrations/2026_12_11_120300_import_schema.py (tabelle: customers)
```

### `make:seeder`

```text
remige make:seeder NOME [--from-table TABELLA ...] [--path CARTELLA]
```

| Argument / option | What it does |
|---|---|
| `NOME` | required: the class name, e.g. `UsersSeeder` (the file will be `users_seeder.py`) |
| `--from-table TABELLA` | the seeder already contains the rows of this table; repeat it for more tables, in foreign key order |
| `--path CARTELLA` | writes to another folder instead of `SEEDERS_PATH` |

```text
$ remige make:seeder UsersSeeder
Creato: database/seeders/users_seeder.py
$ remige make:seeder CountriesSeeder --from-table countries
Creato: database/seeders/countries_seeder.py
$ remige make:seeder CatalogSeeder --from-table categories --from-table products
Creato: database/seeders/catalog_seeder.py
$ remige make:seeder DemoSeeder --path tests/seeders
Creato: tests/seeders/demo_seeder.py
```

### `db:seed`

```text
remige db:seed [--class CLASSE] [--force] [--path CARTELLA]
```

| Option | What it does |
|---|---|
| (none) | runs `DatabaseSeeder`, in a transaction |
| `--class CLASSE` | runs another seeder, e.g. `--class UsersSeeder` |
| `--force` | in production, doesn't ask for confirmation |
| `--path CARTELLA` | looks for seeders in another folder |

```text
$ remige db:seed
Seeder eseguito: DatabaseSeeder
$ remige db:seed --class CountriesSeeder
Seeder eseguito: CountriesSeeder
$ remige db:seed --class DemoSeeder --path tests/seeders
$ APP_ENV=production remige db:seed --class CountriesSeeder --force
```

### `db:export`

```text
remige db:export [FILE | -] [--dialect DATABASE] [--table TABELLA ...] [--schema-only | --data-only]
remige db:export [CARTELLA] --per-table [--dialect DATABASE] [--table TABELLA ...] [--schema-only | --data-only]
```

| Argument / option | What it does |
|---|---|
| (no `FILE`) | writes `database/exports/export_<date>_<time>.sql` |
| `FILE` | writes `EXPORTS_PATH/FILE` (or the path as is, with `./`, `../` or absolute) |
| `-` | prints the SQL on screen, for a pipe |
| `--per-table` | one file per table in a folder (`FILE` is the folder; without it, `export_<date>_<time>/`): `001_teams.sql`, `002_users.sql`, ..., in foreign key order. The folder must not exist |
| `--dialect DATABASE` | the SQL for another database (default: this one) |
| `--table TABELLA` | only this table; repeatable |
| `--schema-only` | only `CREATE TABLE` and indexes, no rows |
| `--data-only` | only the rows, for a database that is already migrated |

Rejected combinations: `--schema-only` with `--data-only` (code `2`), `--per-table` with
`-` (`--per-table scrive una cartella: non va con - (lo schermo).`).

| Command | Result |
|---|---|
| `remige db:export` | everything, `database/exports/export_2026-12-11_093000.sql` |
| `remige db:export backup.sql` | everything, `database/exports/backup.sql` |
| `remige db:export ./backup.sql` | everything, `./backup.sql` |
| `remige db:export -` | everything, on screen |
| `remige db:export - --schema-only \| less` | the schema, to browse |
| `remige db:export prod.sql --dialect postgresql` | everything, written for PostgreSQL |
| `remige db:export countries.sql --table countries --data-only` | the rows of one table |
| `remige db:export --table users --table posts` | two tables, schema and rows |
| `remige db:export schema.sql --schema-only --dialect sqlite` | only the schema, for SQLite |
| `remige db:export --per-table` | `database/exports/export_<date>_<time>/001_....sql` |
| `remige db:export backup --per-table --data-only` | `database/exports/backup/001_....sql`, rows only |
| `remige db:export pg --per-table --dialect postgresql` | a folder for PostgreSQL (with `NNN_foreign_keys.sql` at the end) |

```text
$ remige db:export backup.sql
Esportato: database/exports/backup.sql
$ remige db:export backup --per-table
Esportato: database/exports/backup (3 file)
$ ls database/exports/backup
001_teams.sql  002_users.sql  003_posts.sql
```

### `db:import`

```text
remige db:import [FILE.sql | CARTELLA] [--dialect DATABASE] [--force]
```

| Argument / option | What it does |
|---|---|
| (no argument) | runs all the `.sql` files in `database/imports`, in alphabetical order (not the subfolders) |
| `CARTELLA` | all the `.sql` files in that folder of `IMPORTS_PATH`, in alphabetical order |
| `FILE.sql` | a single file; it must have the `.sql` extension |
| `--dialect DATABASE` | which database the files are written for (default: their header; without one, they run as they are) |
| `--force` | in production, doesn't ask for confirmation |

All the files go in **one** transaction: if one fails nothing is left behind, and the error
says which file and which statement. A file that doesn't exist, or doesn't end in `.sql`, stops
before touching the database.

| Command | Runs |
|---|---|
| `remige db:import` | `database/imports/*.sql` |
| `remige db:import catalog` | `database/imports/catalog/*.sql` |
| `remige db:import customers.sql` | `database/imports/customers.sql` |
| `remige db:import ./database/exports/backup` | the folder written by `db:export backup --per-table` (on an empty database: the full export creates the tables) |
| `remige db:import ./dump.sql --dialect postgresql` | `./dump.sql`, written for PostgreSQL |
| `remige db:import legacy.sql --force` | in production, without asking |
| `remige db:import notes.txt` | nothing: `'database/imports/notes.txt' non è un file .sql.` |

```text
$ remige db:import
Importato: database/imports (2 file, 14 istruzioni)
$ remige db:import customers.sql
Importato: database/imports/customers.sql (6 istruzioni)
```

### Global options

| Option | What it does |
|---|---|
| `-h`, `--help` | the help of `remige`, or of a command (`remige migrate --help`) |
| `-V`, `--version` | the Remige version |
| `--app MODULO:VARIABILE` | the application to use, before the command |

```text
$ remige --app my_project.app:app migrate:status
$ REMIGE_APP=my_project.app:app remige db:seed
```
