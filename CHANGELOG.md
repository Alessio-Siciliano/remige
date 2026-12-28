# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and the project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Documentation
- *Under the hood → Scopes and isolation* has a complete example, a restaurant, that shows the
  three lifetimes side by side: the oven and the cash register are `singleton`, the bill of a
  customer is `scoped` (shared by the waiter and the cook, closed when the customer leaves), and
  every napkin is `transient`. The home page explains in four steps what `resolve()` builds and
  what needs registering ([#213](https://github.com/Alessio-Siciliano/remige/issues/213)).
- The docs site builds with `domutils` 4.1.2, through `css-select` 7 for `svgo`: this clears six
  advisories on `domutils` 3.2.2 (two high, four medium), used only to build the site. The
  `remige` package was not affected
  ([#216](https://github.com/Alessio-Siciliano/remige/issues/216)).

## [0.1.0b1] - 2026-12-22

The first beta. The public API is the one meant for the 1.0: only the names in the `__all__` of
`remige`, `remige.asgi` and `remige.modules.<module>`, a snapshot of it checked in CI, and a warning
for misspelled settings ([#17](https://github.com/Alessio-Siciliano/remige/issues/17)). A release
can still change it, always listed under ⚠️ Breaking changes
([#20](https://github.com/Alessio-Siciliano/remige/issues/20)). Before the beta, a security review
([#18](https://github.com/Alessio-Siciliano/remige/issues/18)): the database queue and cache are
signed with `APP_KEY`, imports run in one transaction, archives are extracted safely, and names from
outside never become code. New: HTML email templates
([#14](https://github.com/Alessio-Siciliano/remige/issues/14)) and zip and tar archives
([#101](https://github.com/Alessio-Siciliano/remige/issues/101)). Also: the supported Python
versions ([#21](https://github.com/Alessio-Siciliano/remige/issues/21)), a performance baseline in
CI ([#22](https://github.com/Alessio-Siciliano/remige/issues/22)), faster autowiring
([#161](https://github.com/Alessio-Siciliano/remige/issues/161)), and a docs site without known
vulnerabilities ([#165](https://github.com/Alessio-Siciliano/remige/issues/165)). Exports move to
`storage/exports` ([#208](https://github.com/Alessio-Siciliano/remige/issues/208)).

### Security
- **Breaking:** the jobs of `QUEUE_DRIVER=database` are signed with `APP_KEY`, and the worker
  checks the signature before reading anything. Before, whoever could write into the `jobs`
  table could make the worker import any module and run any class with fields of their choice;
  now a job that isn't signed, or was changed, goes among the failed jobs and nothing of it is
  imported. Even with a valid signature, the class must be a `Job`, and a queued listener runs
  only if it is still a listener of that event in `listen`. `QUEUE_DRIVER=database` needs
  `APP_KEY` (the application stops at startup without it), the same in every process; keys
  rotated with `remige key:generate --rotate` keep the queued jobs. **Before upgrading, empty
  the queue** (`remige queue:work --stop-when-empty`): jobs queued by an older version aren't
  signed and would fail. *Modules → Queues and jobs → The jobs are signed*
  ([#168](https://github.com/Alessio-Siciliano/remige/issues/168)).
- **Breaking:** the values of `CACHE_DRIVER=database` are signed with `APP_KEY` too: a value
  not signed by the application, or changed, counts as missing. Integers are saved as they are,
  so `increment` still adds in a single statement. `CACHE_DRIVER=database` needs `APP_KEY`;
  the values saved by an older version count as missing after the upgrade (`remige cache:clear`
  removes them). *Modules → Cache → The values are signed*
  ([#168](https://github.com/Alessio-Siciliano/remige/issues/168)).
- **Breaking:** `APP_KEY` and the keys in `APP_PREVIOUS_KEYS` need at least 10 different
  characters, besides 32 in all: `"a" * 32` stops the startup. The keys of
  `remige key:generate` always have them. `repr(Keys)` no longer shows the keys
  (`Keys(1 previous)`), so they don't end up in logs and error reports
  ([#172](https://github.com/Alessio-Siciliano/remige/issues/172)).
- Passwords: the default cost of scrypt goes from `p=1` to `p=5` (`n=16384, r=8, p=5`, one of
  OWASP's settings): about 190 ms per hash instead of 50, still 16 MiB. `needs_rehash()` is
  `True` for the hashes stored before, so they are updated at the next login. A stored hash may
  ask for at most 256 MiB (a forged one could ask for 8 GiB), so **`HASH_SCRYPT_N` goes up to
  `262144`** (was `1048576`). `Hasher` checks `r` and `p` too. A password with half of a
  surrogate pair (`"\ud800"`, from JSON) is a wrong password instead of a `UnicodeEncodeError`
  ([#172](https://github.com/Alessio-Siciliano/remige/issues/172)).
- `Signer.unsign()` raises `BadSignature` for a token with characters it never writes: an
  accent in the signature raised `TypeError` (a 500 that `except BadSignature` missed). A
  `purpose` with the NUL character raises `ValueError`. Base64 is read strictly everywhere
  (tokens, encrypted texts, password hashes): padding, `+`, `/`, spaces and unused bits make the
  text invalid, so every value has one text only
  ([#172](https://github.com/Alessio-Siciliano/remige/issues/172)).
- `.env` is readable only by its owner: `remige new` and `remige key:generate` create it with
  permissions `0600` (it was `0644`, readable by every user of the machine); an existing `.env`
  keeps its permissions. `key:generate` writes it whole or not at all (a temporary file, then
  `os.replace`): an interrupted write no longer truncates it and loses the key. `--rotate` reads
  the old key as the application does: `APP_KEY="..."` went into `APP_PREVIOUS_KEYS` with its
  quotes, so what was signed or encrypted with it became unreadable
  ([#173](https://github.com/Alessio-Siciliano/remige/issues/173)).
- No personal data in the tracebacks of `MailError` and of the database errors: `smtplib`'s and
  the driver's exceptions are no longer chained (`raise ... from None`), so the log, the
  `failed_jobs` table and error trackers no longer print `SMTPRecipientsRefused:
  {'ada@example.com': ...}` or PostgreSQL's `DETAIL: Key (email)=(ada@example.com)`. Remige's
  messages already had everything else. `IntegrityError.__cause__` is now `None`. New
  `DataError`: a value PostgreSQL refuses for the column's type (SQLSTATE class 22, e.g.
  `invalid input syntax for type integer: "ada@example.com"`) keeps the database's message with
  the values replaced by `"…"`, and its `sqlstate`
  ([#174](https://github.com/Alessio-Siciliano/remige/issues/174)).
- `extract_archive()` checks the limits one entry at a time, while reading: a 6 MB `.tar.gz`
  with a million empty entries took 50 s and 1.2 GB of memory before `max_files` was checked,
  and now stops at once. `max_files` counts folders too. Each file claims its name atomically,
  so two extractions into the same folder never overwrite each other; a link already in the
  destination is never followed (a file could land outside it); a file in the way of a folder,
  a full disk or another failed move raise `ArchiveError` and take away what was already moved
  (before: a raw `OSError` and a half-done extraction). Names Windows refuses (`CON`,
  `nul.txt`, `a.txt:stream`, `<>:"|?*`, a trailing dot or space) are refused when extracting
  and when creating; duplicates ignore case and the Unicode form of accents, but `Straße` and
  `STRASSE` are two files. `create_archive()` of a folder refuses links (a link could put a
  file from outside into the archive) and two names for the same entry (`a/b.txt` and
  `a\b.txt`) ([#175](https://github.com/Alessio-Siciliano/remige/issues/175)).
- `db:import`, `schema:import --file` and SQL seeders skip `BEGIN`/`COMMIT` in every form
  (`BEGIN IMMEDIATE`, `COMMIT WORK`, `END TRANSACTION`, ...) and refuse `ROLLBACK`,
  `SAVEPOINT`, `RELEASE` and the other transaction statements before running anything: before,
  a `COMMIT WORK` ended Remige's transaction, so a failure later left half the file in the
  database, and on PostgreSQL `schema:import --file` could leave its temporary schema behind.
  `schema:import --file` on SQLite refuses `ATTACH`, `DETACH` and `VACUUM INTO`: the file could
  write other database files. `db:export FILE` no longer replaces a file that already exists
  (new `--overwrite`); the file is written to a new temporary file, readable only by you, and
  renamed at the end, so a planted `FILE.tmp` link is never followed. `--per-table` no longer
  deletes a folder named `FOLDER.tmp`. A text with NUL is exported as `CAST(X'...' AS TEXT)` on
  SQLite (before, the text was cut at the NUL) and refused for PostgreSQL; a PostgreSQL text
  with a backslash is written `E'...'`, so it reads the same with `standard_conforming_strings`
  off ([#176](https://github.com/Alessio-Siciliano/remige/issues/176)).
- The queue worker can no longer touch a job another worker took: a job that ran longer than
  `QUEUE_RETRY_AFTER` was taken again by a second worker, and when the first one finished it
  deleted, released or failed the row by id, so the second run went on with no row (or a
  `failed()` call for a job that was still running). Every reservation now counts as a token
  (the row's id and attempt): the late worker leaves the row alone, doesn't call `failed()`
  and logs a warning (`remige.job.taken_over`). `DatabaseQueue.delete()`/`release()`/`fail()`
  take the `Reserved` job and return `False` when the reservation was taken over. The docs say
  that jobs run at least once ([#177](https://github.com/Alessio-Siciliano/remige/issues/177)).
- New `escape_like(text)`: a user's `%` and `_` in a `like` search are plain characters
  (searching `50%` no longer finds `500 off`). Every `like`/`ilike` of the query builder now
  says `ESCAPE ?` with `\` as a parameter, PostgreSQL's default: on PostgreSQL nothing changes,
  on SQLite a `\` in a pattern now escapes the next character, as on PostgreSQL. New
  `write_csv(..., escape_formulas=True)`: a text starting with `=`, `+`, `-`, `@`, a tab or a
  carriage return gets a `'` in front, so Excel doesn't run it as a formula (CSV injection).
  The docs show how to order by a column the user picks (an allow-list), how to pick the
  fields of an `insert`/`update` from outside data, and that the queue workers need clocks in
  sync ([#178](https://github.com/Alessio-Siciliano/remige/issues/178)).

### ⚠️ Breaking changes
- **The public API is what the modules promise**
  ([#17](https://github.com/Alessio-Siciliano/remige/issues/17),
  [#194](https://github.com/Alessio-Siciliano/remige/issues/194)): only the names in the `__all__`
  of `remige`, `remige.asgi` and `remige.modules.<module>`, documented in the guide. The others
  are internal and can no longer be imported from those modules (the code still uses them, and
  every command stays). The names below were never in the guide; if your code imports one of
  them, the line to change is shown.
  - `remige`: `ScopeType`, `VALID_SCOPES`, `get_active_scope`, `get_active_app`.
  - `remige.modules.health`: `DatabaseCheck`, `StorageCheck`, `CacheCheck`, `QueueCheck`,
    `SchedulerCheck`, `MailCheck` (registered automatically), `HealthEndpoints`,
    `HealthServer`, `start_health_server`, `health_from_app` (use `health_app()` from
    `remige.asgi` or `--health-port`), `HealthCommand`, `HEALTH_COMMANDS`, `OK`, `WARN`, `FAIL`
    (compare `status` with `"ok"`, `"warn"`, `"fail"`).
  - `remige.modules.security`: `generate_key` (`secrets.token_urlsafe(32)`, or
    `remige key:generate`), `KeyGenerateCommand`.
  - `remige.modules.cache`: `cache_from_config`, `CacheClearCommand`, `CachePruneCommand`,
    `CacheTableCommand`, `CACHE_COMMANDS`.
  - `remige.modules.events`: `Listener`, `CallQueuedListener` (still the job of a queued
    listener: the ones already in the queue run), `EventListCommand`, `MakeEventCommand`,
    `MakeListenerCommand`, `EVENT_COMMANDS`.
  - `remige.modules.archive`: `DEFAULT_MAX_FILES`, `DEFAULT_MAX_SIZE` (the same defaults of
    `extract_archive`).
  - `remige.modules.database`: the built-in drivers and pools (`connect_sqlite`,
    `connect_sqlite_async`, `connect_postgres`, `connect_postgres_async`, `pool_postgres`,
    `pool_postgres_async`, `Pool`, `AsyncPool`: chosen by `DATABASE_URL` and `DB_POOL`; a new
    database uses `Database.register_driver`), the driver types (`DBAPIConnection`,
    `AsyncDBAPIConnection`, `AsyncCursor`, `Driver`, `AsyncDriver`, `PoolDriver`,
    `AsyncPoolDriver`, `Params`), `BaseQuery` (use `Query` or `AsyncQuery`),
    `MigrationRepository`, `MigrationCreator`, `MigrationGenerator`, `SeederGenerator`,
    `SqlRecorder` (`migrate --pretend` stays), `DEFAULT_SEEDER`, and the command classes with
    their lists (`MigrateCommand`, `SeedCommand`, `DbExportCommand`, ..., `DATABASE_COMMANDS`,
    `MIGRATION_COMMANDS`, `SEEDER_COMMANDS`, `DATA_COMMANDS`). The names the guide imported
    from a subpackage now come from the module, the only promised path:
    `from remige.modules.database import SqlFiles, split_statements, foreign_keys_suspended,
    ColumnInfo, IndexInfo, ForeignKeyInfo, CheckInfo` instead of `remige.modules.database.data`
    and `remige.modules.database.schema`.
  - `remige.modules.mail`: `mailer_from_config`, `transport_from_config` (the provider builds
    the `Mailer` from the `MAIL_*` settings), `smtp_transports` (used by the health check),
    `MailTestCommand` (`remige mail:test` stays).
  - `remige.modules.queue`: `SyncQueue`, `DatabaseQueue`, `queue_from_config` (chosen by
    `QUEUE_DRIVER`: ask for `Queue`), `Worker`, `WorkerOptions`, `Reserved`, `FailedJob` (run
    by `remige queue:work`), the command classes and `QUEUE_COMMANDS`.
  - `remige.modules.schedule`: `Scheduler`, `ScheduleWorker`, `ScheduleStore`, `TaskResult`,
    `TaskState`, `ScheduleTableError` (run by `remige schedule:run` and `schedule:work`),
    `CallTask`, `CommandTask`, `JobTask` (returned by `schedule.call()`, `command()`, `job()`:
    they are a `Task`), the command classes and `SCHEDULE_COMMANDS`.
  - `Job`: the methods the queue and the worker call get a leading `_` (`max_tries`,
    `retry_delay`, `queue_name`, `handler`, `is_async`, `failed_is_async`, `description`,
    `call`). Besides the API, a job's field with one of those names (`description: str`) no
    longer hides a method the worker needs. Yours stay: `handle`, `failed`, `should_retry`,
    `tries`, `backoff`, `queue`.
  - `Task`: the members the scheduler reads get a leading `_` (`description`,
    `overlap_minutes`, `expression`, `key`, `needs_locks`, `is_due`, `is_scheduled`, `runs_in`,
    `conditions_met`, `last_scheduled`, `next_run`, `options`); `zone` is gone (nothing used
    it). `Schedule.environment`, `Schedule.timezone` and `Schedule.tasks` get a leading `_`
    too. To know what starts and when, use `schedule.due(now)` and `task.title`; the methods
    that write the schedule and `task.run(app)` stay.
  - `remige.modules.log`: everything (`configure_logging`, `describe_error`, ...); the log is
    used through the `LOG_*` settings and Python's `logging`.
  - `remige.asgi`: the ASGI type aliases (`ASGIApp`, `Message`, ...); `RemigeMiddleware` and
    `health_app` stay.
- **`LogProvider` is gone** ([#194](https://github.com/Alessio-Siciliano/remige/issues/194)): it was
  an empty class, kept so that the projects of the
  first alphas that listed it kept working. Remove it from your providers (`ENABLED_PROVIDERS`
  in `bootstrap/app.py`): the log is always on.
- **The exports go to `storage/exports`**
  ([#208](https://github.com/Alessio-Siciliano/remige/issues/208)): without `EXPORTS_PATH`, `remige
  db:export`
  and `remige migrate --pretend --output` write to the `exports` folder inside `STORAGE_ROOT`
  (`storage/exports` by default) instead of `database/exports`. Exports are data, often real
  data: they go with the other files the application writes, in the same folder (and volume)
  that is already out of git. The files to import stay in `database/imports`,
  with the code. To keep the old folder: `EXPORTS_PATH=database/exports`; otherwise move the
  files already exported (`mv database/exports storage/exports`).

### Changed
- Autowiring is about 14 times faster: a class that isn't registered keeps its binding after the
  first `resolve`, so its constructor's signature is read once instead of at every `resolve`. A
  later `register()` or `override()` still wins, and `is_registered()` stays `False`. *Under the
  hood → Service container* says so: register a class for its scope, never for speed
  ([#161](https://github.com/Alessio-Siciliano/remige/issues/161)).
- `without_overlapping()` renews the lock every minute while the task runs, so a long task
  keeps it however long it lasts. `expires_after` now means *minutes without a renewal* (a
  crashed server) and its default goes from 1440 to 5: after a crash the task is free again in
  5 minutes instead of a day. A run that can't renew its lock logs a `WARNING`
  (`remige.task.lock_not_renewed`, `remige.task.lock_lost`). An `expires_after` raised for long
  tasks can go back to the default; raise it only if the database can be unreachable for
  longer ([#184](https://github.com/Alessio-Siciliano/remige/issues/184)).

### Fixed
- `without_overlapping()` no longer runs a task twice in the same minute: a server that
  reached the minute late (more than 59 s in, slowed down by a task before it) found the lock
  expired and ran it again. The lock is now compared with the minute of the run, not with the
  clock. Each run takes the lock with a code of its own, so a run longer than `expires_after`
  no longer releases the lock of the next run of the same process. No change to the table
  ([#171](https://github.com/Alessio-Siciliano/remige/issues/171)).
- Cache locks: every `acquire()` has a new code, so a `Lock` taken again after it expired no
  longer releases the lock someone else took in between, and a `Lock` that already holds it
  refuses another `acquire()`. `lock(seconds=...)` must be a number above 0 and `wait` 0 or
  more (`0`, negative, `nan` and `inf` raise `ValueError`). `set`, `add`, `increment` and
  `delete` refuse the `remige:lock:` keys (a `delete` released someone else's lock); reading
  them still works. `increment` keeps counters within 64 bits and raises `OverflowError` with
  every driver: SQLite turned the number into a REAL, PostgreSQL stopped with its own error.
  *Modules → Cache* and *Task scheduling* explain that the servers need the time in sync (NTP)
  ([#171](https://github.com/Alessio-Siciliano/remige/issues/171)).
- Names that come from a database, an SQL file or the command line can no longer become code.
  `schema:import` (also `--file`, someone else's dump) and `make:seeder --from-table` write table
  names as escaped Python strings, in the code and in the docstring: a name that closed the string
  ran its own code on `migrate`, `migrate:rollback` or `db:seed`. The `-- name` comments of
  `db:export` keep a name on one line: a new line ended the comment and the rest ran on import.
  `quote()` refuses a name holding NUL. Names are checked whole: `make:event $'Foo\n'` created
  `foo\n.py`, and the same in migrations, seeders, `remige new`, `MIGRATIONS_TABLE`, the mail
  checks (an address with a new line before the `@` was accepted) and password hashes. Keywords
  (`None`, `True`) aren't class names, `make:listener --event` must be a class name, names are
  at most 100 characters, and an unknown `{{ placeholder }}` in a custom stub or a `--path`
  that can't be a folder give an error instead of a traceback
  ([#170](https://github.com/Alessio-Siciliano/remige/issues/170)).
- The queue worker survives the jobs that used to stop it. A job that ends the process
  (`sys.exit()`, also while its module is imported) or is cancelled (`asyncio.CancelledError`)
  fails like any other error, with its attempts; only `KeyboardInterrupt` stops the worker. A
  payload nested too deep for Python fails as unreadable. An error in `should_retry()` is
  logged and means no more attempts. An attempt that never finished (the worker was killed or
  ran out of memory) counts: when no attempts are left the job goes among the failed jobs
  without running again, and `failed()` is called, instead of crashing the workers for ever.
  *Modules → Queues and jobs → The worker*
  ([#169](https://github.com/Alessio-Siciliano/remige/issues/169)).
- SQLite no longer reads a double-quoted name that doesn't exist as a text. Before, an unknown
  column in `where("nosuchcol", "nosuchcol")` compared the text `'nosuchcol'` with itself, so
  it matched every row, and `update()` or `delete()` changed the whole table. Now it raises
  `no such column`, as PostgreSQL does. Raw SQL that wrote texts between double quotes on
  SQLite (`WHERE name = "ada"`) must use single quotes (`'ada'`). *Database → Connections and
  queries → Quotes: 'values' and "columns"* explains the rule from scratch
  ([#167](https://github.com/Alessio-Siciliano/remige/issues/167)).

### Added
- A misspelled setting name is a warning at startup, with the right one:
  `WARNING remige: LOG_LEVLE is not a Remige setting: did you mean LOG_LEVEL?`. Before, it was
  ignored without a word and the default applied. Only names with one of Remige's prefixes
  (`APP_`, `LOG_`, `MAIL_`, ...) that look like one of its settings are flagged, so the
  application's own settings (`APP_SUPPORT_EMAIL`) are left alone; the settings of a
  `MAIL_FAILOVER` server (`MAIL_BACKUP_HOST`) are known. The log line has
  `event.name=remige.config.unknown_setting` and the name, never the value
  ([#197](https://github.com/Alessio-Siciliano/remige/issues/197)).
- `remige.modules.archive`: `create_archive(archive, files)` creates a `.zip`, `.tar`, `.tar.gz`,
  `.tar.bz2` or `.tar.xz` (the extension picks the format) from `{name inside: file}` or a folder,
  written atomically. `extract_archive(archive, destination)` extracts archives that come from
  outside safely: only inside `destination`, only files and folders (no links or devices), within
  `max_size` (bytes actually written, against zip bombs) and `max_files`, never overwriting, and
  leaving nothing behind when it fails. Zip passwords use AES-256 with the optional extra
  `pip install "remige[zip-password]"` (`pyzipper`); old ZipCrypto zips can still be read. Every
  problem raises `ArchiveError`. *Modules → Archives*
  ([#101](https://github.com/Alessio-Siciliano/remige/issues/101)).
- `MailTemplates`: the HTML (and text) of an email from Jinja2 template files in `MAIL_TEMPLATES`
  (default `resources/mail`), with the optional extra `pip install "remige[mail-templates]"`.
  `render("invoice", invoice=invoice)` reads `invoice.html` and, if present, `invoice.txt`, and
  returns them for `Message(..., **rendered)`. Unlike Jinja2's defaults, values are always escaped
  in the HTML and a missing variable is an error; a missing template, a syntax error or a missing
  variable raise `InvalidMessage` with the file (and the line, for a syntax error). A line with
  only a tag leaves no empty line, so `.txt` templates read as written. `MailProvider` creates it only when a
  service asks for it, so the module works without Jinja2. *Modules → Mail → Templates*
  ([#14](https://github.com/Alessio-Siciliano/remige/issues/14)).
- Performance measures (`.github/scripts/benchmark.py`): importing Remige, `remige --help`,
  starting an application with every module, resolving from the container and opening a scope.
  Every pull request that touches `src/` compares them with `main`, in turns on the same machine,
  and fails when a measure is more than 25% slower
  ([#22](https://github.com/Alessio-Siciliano/remige/issues/22)).
- A monthly workflow (`.github/workflows/python-versions.yml`) compares the supported Python
  versions with Python's release and end-of-life dates and opens an issue when one must be added or
  dropped; a test checks that the CI matrix, `pyproject.toml`, the tools' settings, the project
  template and the docs name the same versions
  ([#21](https://github.com/Alessio-Siciliano/remige/issues/21)).

### Documentation
- Two new pages under *Project*, linked from the version menu, the footer, the installation
  page and the README: *Versions and compatibility* (what alpha, beta and 1.x promise, what the
  public API covers, deprecations that live until the next major release and how pytest shows
  them) and *Upgrading Remige* (step by step, which versions to accept, going back)
  ([#20](https://github.com/Alessio-Siciliano/remige/issues/20)).
- *Getting started → Installation* and CONTRIBUTING.md now state which Python versions Remige
  supports: a new Python version is added in the first release after it comes out, and one at its
  end of life is dropped in the next minor release, never in a patch
  ([#21](https://github.com/Alessio-Siciliano/remige/issues/21)).
- The site moves to Astro 7 and Starlight 0.43, with Astro's new Markdown processor (Sätteri),
  and builds on Node.js 26 in the CI. This clears the 22 known vulnerabilities that OpenSSF
  Scorecard found in the site's build dependencies (none were in the `remige` package). The menu
  icons after *Database* (Modules, Mail, ...) and the "Edit this page" ones were missing because of
  a broken SVG tag: they show again. The CHANGELOG and CONTRIBUTING pages render their tables
  ([#165](https://github.com/Alessio-Siciliano/remige/issues/165)).
- *Modules → Logging* has a complete, runnable example with the built-in logger: a service
  that asks for `logging.Logger`, the lines it writes, and how `LOG_LEVEL` chooses which ones
  show. Before, the only complete examples configured `logging` by hand
  ([#202](https://github.com/Alessio-Siciliano/remige/issues/202)).
- *Versions and compatibility* shows the text of a deprecation warning (what to use instead,
  and the version that removes the old name) and how to make Remige's deprecations errors in
  your tests, with `filterwarnings` in `pyproject.toml`. From the 1.0 an old name keeps
  working through a small internal helper, explained in CONTRIBUTING.md
  ([#195](https://github.com/Alessio-Siciliano/remige/issues/195)).
- CONTRIBUTING.md explains the API snapshot: `tests/public_api.txt` lists every public name
  with its signature and the `remige` commands with their options, and a test compares it with
  the code, so the CI catches a change to the API nobody meant to make
  ([#196](https://github.com/Alessio-Siciliano/remige/issues/196)).

## [0.1.0a15] - 2026-12-20

Documentation walkthrough overhaul and URL reorganization
([#132](https://github.com/Alessio-Siciliano/remige/issues/132),
[#137](https://github.com/Alessio-Siciliano/remige/issues/137)). Every page and folder now
matches the menu sections 1:1, the Remige version in the guide is injected at build time from
`remige.__version__` ([#118](https://github.com/Alessio-Siciliano/remige/issues/118)), every
top-level class block carries its project file path
([#123](https://github.com/Alessio-Siciliano/remige/issues/123)), and
beginner-friendly explanations cover *Your first project* step 6
([#120](https://github.com/Alessio-Siciliano/remige/issues/120)), the four *Under the hood*
architecture pages ([#121](https://github.com/Alessio-Siciliano/remige/issues/121)), *Configuration
→ Reading settings* ([#123](https://github.com/Alessio-Siciliano/remige/issues/123)), *Mail*
([#124](https://github.com/Alessio-Siciliano/remige/issues/124)), *Cache*
([#126](https://github.com/Alessio-Siciliano/remige/issues/126)), *Storage*
([#128](https://github.com/Alessio-Siciliano/remige/issues/128)), and *Web integration*
([#130](https://github.com/Alessio-Siciliano/remige/issues/130)).

### Documentation
- *Getting started → Your first project* (step 6, *The provider and the application*) now explains
  what a `ServiceProvider` is, the two startup phases (`register()` then `boot()`), and why
  `Catalog` needs no registration thanks to autowiring, with a diagram of the resolution chain and
  links to the architecture pages ([#120](https://github.com/Alessio-Siciliano/remige/issues/120),
  [#132](https://github.com/Alessio-Siciliano/remige/issues/132)).
- The four *Under the hood* architecture pages (*Lifecycle*, *Service container*, *Service
  providers*, *Scopes and isolation*) now open with beginner-friendly explanations from zero: the
  problem without a container or scopes, plain definitions of every term, before/after examples,
  and diagrams of dependency resolution and provider startup order
  ([#121](https://github.com/Alessio-Siciliano/remige/issues/121)).
- *Modules → Cache* now explains `Cache` vs `MemoryCache` and `DatabaseCache`, resolves `Cache`
  from the application in *A complete example* with `Product` in `app/models.py`, shows the
  `CacheValueError` when a dataclass is defined in `__main__` with `CACHE_DRIVER=database`, and
  shows how to convert `expires_at` (milliseconds) in SQL
  ([#126](https://github.com/Alessio-Siciliano/remige/issues/126)).
- *Modules → Mail* now has an *Organizing your emails* section showing how to group emails by
  topic (`AccountEmails` in `app/mail.py`, or one file per topic in `app/mail/`), with notes on
  importing `Mailer` and `Message` from `remige.modules.mail` and provider ordering
  ([#124](https://github.com/Alessio-Siciliano/remige/issues/124)).
- *Modules → Web integration* now explains the parts of `uvicorn main:api --reload` (`uvicorn`,
  `main:api`, `--reload`, `127.0.0.1:8000`) and compares it with the production command
  (`--host 0.0.0.0 --port 8000 --workers 4`), linked from *Installation* and *Deployment*
  ([#130](https://github.com/Alessio-Siciliano/remige/issues/130)).
- *Storage → Using it* now prints the return values of `files()` and `path()` with their output block
  (tested) and explains how to use them, and *Safe paths* shows the full `UnsafePathError` message
  ([#128](https://github.com/Alessio-Siciliano/remige/issues/128)).
- *Configuration → Reading settings* now shows a complete, runnable story (`.env`, `app/welcome.py`,
  `script.py`, output, missing/invalid key examples, and how to use the resolved attributes), and
  every Python code block with a top-level class across the guide carries its project file path in
  `title="..."`, enforced by `tests/test_docs.py`
  ([#123](https://github.com/Alessio-Siciliano/remige/issues/123)).
- The current Remige version in the documentation (`remige --version`, `remige` help header, the
  tutorial's `pyproject.toml`, and the site header/hero terminal) now comes from
  `remige.__version__` via `{{ remige_version }}` at build time, with a test preventing hardcoded
  version strings in the pages ([#118](https://github.com/Alessio-Siciliano/remige/issues/118)).
- Documentation folders and URLs now match the menu sections
  ([#137](https://github.com/Alessio-Siciliano/remige/issues/137)): `getting-started/` (including
  `testing`), `database/`, `modules/` (replacing `basics/` and `digging-deeper/`),
  `under-the-hood/` (replacing `architecture/` and the database extension pages), `tutorial/`, and
  `project/` (replacing `prologue/`). Module activation error URLs and scaffold comments point to
  the new paths.

## [0.1.0a14] - 2026-12-20

A new documentation site and a complete `.env.example`. The site moves from MkDocs Material to
Starlight (Astro) with the Aurora design, full-text Pagefind search in the `Ctrl K` command
palette, an animated dark terminal in the homepage hero, and top-level macro-sections with
contextual sidebars. The `.env.example` created by `remige new` now includes every Remige
setting with its default, and the configuration guide generates that same file from the
template at build time. New *How Remige is used* guide, expanded queue worker example, and
every menu label now matches its page title.

### Documentation
- The documentation site now uses **Starlight (Astro)** with the **Aurora** design
  ([#139](https://github.com/Alessio-Siciliano/remige/issues/139),
  [#140](https://github.com/Alessio-Siciliano/remige/issues/140)) and
  the new 4-section menu (*Getting started*, *Tutorial*, *Modules*, *Under the hood*,
  [#136](https://github.com/Alessio-Siciliano/remige/issues/136)): a
  single-row header with version menu, `Ctrl K` / `⌘K` command palette, `EN`/`IT` switcher and
  light/dark theme toggle, a section switcher with page icons in the sidebar, code blocks with file
  name and `Copy` header bar, and an animated dark terminal in the homepage hero.
- The `.env.example` of `remige new` lists **every setting**, grouped by module with its default
  (the ones not needed at the start are commented out), and *Configuration → A complete
  `.env.example`* shows that same file, generated from Remige's template at build time instead of
  being copied by hand ([#125](https://github.com/Alessio-Siciliano/remige/issues/125)). A test
  checks that the settings read by the code, the ones in the
  guide's tables and the ones in the template are the same.
- Every menu label is now the title of its page, in English and Italian
  ([#135](https://github.com/Alessio-Siciliano/remige/issues/135)): *Console* and
  *Class-based CLI* become *Commands*, *Built-in modules* becomes *Included modules*, and so on;
  *Storage and zip archives* loses the zip archives, removed in 0.1.0a12. A test keeps menu and
  titles equal.
- *Queues and jobs → A complete example* explains its output, what changes with the database
  queue and a worker, and why the worker can't import classes from `__main__`
  ([#129](https://github.com/Alessio-Siciliano/remige/issues/129)).
- New page *Getting started → How Remige is used*
  ([#127](https://github.com/Alessio-Siciliano/remige/issues/127)): Remige runs your code (scope,
  trace,
  errors, closing); what you want, where you write it and how it starts; why most projects need
  no `main.py`; what `uvicorn main:api` runs; who runs the commands in development and in
  production; a script by hand, and what it must do itself.

## [0.1.0a13] - 2026-12-17

A release mostly about the guide. Every module page has a table of its functions, with the
async variant beside the sync one and the signatures checked against the code: only what your
code calls, while the names only Remige uses are listed in
[#17](https://github.com/Alessio-Siciliano/remige/issues/17). The logging guide has an
example for every channel, the storage guide warns against a log file on a shared folder, and
the transactions page explains what waits for the commit. The documentation site now follows
PyPI: it never describes code that can't be installed yet. One small break:
`SqlFiles.sql_files` is gone.

### ⚠️ Breaking changes
- **`SqlFiles.sql_files(folder)` is gone**
  ([#17](https://github.com/Alessio-Siciliano/remige/issues/17)): it only listed the `.sql` files of
  a folder,
  for `db:import` and the seeders, which still do the same. `write_folder` already returns the
  paths it wrote; for another folder, `sorted(folder.glob("*.sql"))`.

### Changed
- The documentation site follows PyPI
  ([#13](https://github.com/Alessio-Siciliano/remige/issues/13)): a version tag publishes it after
  PyPI, and a push
  to `main` publishes it only if `src/` and `pyproject.toml` are still those of the last tag.
  A docs fix goes online at once; a page about code not released yet waits for the release.
- `parse_addresses` is in `remige.modules.mail.__all__`: the guide already used it to build a
  `Mailer` by hand.

### Documentation
- The pages for cache, events, health and security each have a table of their functions, with
  the async variant in its own column
  ([#111](https://github.com/Alessio-Siciliano/remige/issues/111)). The parameter names in the
  tables match the code:
  `FakeEvents` takes `event_class` and `times`, and `Hasher.verify` and `needs_rehash` take
  `hashed`.
- The pages for mail, queues, scheduling and logging have the same table
  ([#111](https://github.com/Alessio-Siciliano/remige/issues/111)). It lists only
  what your code calls, and the signatures match the code: in `Mailer.queue`, `delay` and `queue`
  are keyword-only, as is `queue` in `FakeQueue.assert_pushed` and `Schedule.job`.
- The storage guide warns against pointing `LOG_FILE` to the folder shared by several instances
  ([#111](https://github.com/Alessio-Siciliano/remige/issues/111)).
- The logging guide has an example for every channel: `console`, `file` (with a `logrotate`
  configuration, which needs `copytruncate`) and `null`, besides `daily`.
- The database pages have the same table: the connection, the query builder, the schema
  builder, migrations, seeders and import/export from code
  ([#111](https://github.com/Alessio-Siciliano/remige/issues/111)). Fixed signatures:
  `references(table, column="id", name=None)`, `drop_index`/`drop_unique(index)`,
  `drop_foreign(key)`, `Migrator.generate(name="import_schema", ...)`.
- The transactions page uses the real `Connection` and `AsyncConnection` instead of a generic
  `DbConnection`, says that `DatabaseProvider` already registers them as `scoped`, and explains
  that queued jobs and `after_commit` listeners wait for the commit and are dropped on rollback.

## [0.1.0a12] - 2026-12-17

Remige speaks English: messages, logs, commands, `--help`, docstrings, comments and names,
including the files created by `remige new` and `make:*`. The guide stays in Italian and in
English, with the same code in both languages. It breaks existing code in several places: tokens
signed and data encrypted with previous versions can no longer be read, `si`/`sì` no longer
count as true, and any code that compares message text or searches log lines needs updating. The
`archive` module has been removed. Storage is now a single class on the `STORAGE_ROOT` folder,
with `put`, `files`, `path` (for everything else you use Python), `read_csv` and `write_csv`.
The guide explains how to share storage across several instances, and the logo has new text.
These release notes, and those of every earlier version, are now in English too.

### ⚠️ Breaking changes
- **Tokens signed and data encrypted with previous versions can no longer be read.** `Signer`
  and `Encrypter` derive their keys from `APP_KEY` with the labels `remige:signing` and
  `remige:encryption` instead of `remige:firma` and `remige:cifratura`: the same keys produce
  different derived keys. `APP_PREVIOUS_KEYS` does not help, because the label applies to all
  keys. If you had stored signed links or encrypted values, you must generate them again.
- Remige's messages move to English, one piece at a time
  ([#12](https://github.com/Alessio-Siciliano/remige/issues/12)). First piece, the core
  ([#85](https://github.com/Alessio-Siciliano/remige/issues/85)): the `remige` command and its
  `--help`, configuration, container and scope errors, inactive modules.
  Examples: `Error: 'MAIL_PORT' must be an integer, not '25x'.` instead of
  `Errore: 'MAIL_PORT' deve essere un numero intero, non '25x'.`; `Unknown command 'x'.` instead
  of `Comando 'x' sconosciuto.`; `..., but the queue module is not active.` instead of
  `..., ma il modulo coda non è attivo.`. Command argument errors are the standard Python ones
  (`usage:`, `error: the following arguments are required: ...`). Update any code that
  compares the text of these messages. Links in messages point to the English guide.
- `si` and `sì` no longer count as true: `Config.get_bool` accepts `1`, `true`, `yes`, `on`
  (and `0`, `false`, `no`, `off` or empty for false), so `HEALTH_MAIL=sì` in the `.env` now stops
  startup with `'HEALTH_MAIL' must be true or false (true/false, 1/0), not 'sì'.`. Likewise,
  the confirmation for commands in production asks `[y/N]` and accepts only `y` or `yes`.
- The database module speaks English
  ([#87](https://github.com/Alessio-Siciliano/remige/issues/87)): integrity errors, query
  builder, schema, migrations, seeders, import/export and the `db:*`, `migrate*`, `schema:*`,
  `make:migration`, `make:seeder` commands, with their `--help`. Examples: `Duplicate value in
  users.email.` instead of `Valore già presente in users.email.`; `Migrated: ...`, `Created: ...`,
  `Seeded: ...` and `Nothing to migrate.` instead of `Eseguita: ...`, `Creata: ...`,
  `Seeder eseguito: ...` and `Nessuna migrazione da eseguire.`; `migrate:status` prints `pending`
  instead of `in sospeso`. The argument of `make:migration` and `make:seeder` is called `name`.
  `make:migration` no longer recognizes the Italian names `crea_tabella_<tabella>`: use
  `create_<table>_table`.
- The mail module speaks English
  ([#88](https://github.com/Alessio-Siciliano/remige/issues/88)): errors from `Message`,
  addresses and transports, `MailError`, the `FakeMailer` assertions, log lines and
  `mail:test`. Examples: `Email "Welcome": sent with smtp (smtp.example.com:587) in 120 ms, 1 recipient` instead of
  `Email "Welcome": inviata con smtp (smtp.example.com:587) in 120 ms, 1 destinatario`; with `MAIL_DRIVER=log`
  `Email (not sent, MAIL_DRIVER=log)` with `From:`, `To:`, `Subject:` instead of
  `Email (non inviata, MAIL_DRIVER=log)` with `Da:`, `A:`, `Oggetto:`. In server responses,
  recipient addresses become `<recipient>` instead of `<destinatario>`.
  The argument of `mail:test` is called `address` instead of `indirizzo`.
- The queue and the scheduler speak English
  ([#89](https://github.com/Alessio-Siciliano/remige/issues/89)): worker and scheduler log
  lines, the `queue:*`, `schedule:*` and `make:job` commands (the argument is called `name`),
  cron expression errors. Examples: `Job SendInvoice: done in 120 ms` instead of
  `Job SendInvoice: fatto in 120 ms`; `Task backup: failed (12 ms): ...` instead of
  `Attività backup: fallita (12 ms): ...`; the columns of `schedule:list` are
  `Schedule  Next  Task`. Update any code that searches for these lines in the log, for example
  an alert.
- `TaskResult.status` is `"done"`, `"failed"` or `"skipped"` instead of `"fatto"`, `"fallito"`
  or `"saltato"`. In the `scheduled_tasks` table the `last_status` column stores `running`,
  `done` and `failed` instead of `in corso`, `fatta` and `fallita`. Rows written by earlier
  versions get the new value the next time the task runs; until then the health check does not
  report a task that failed before the upgrade. To update them right away:

  ```sql
  UPDATE scheduled_tasks SET last_status = CASE last_status
      WHEN 'in corso' THEN 'running'
      WHEN 'fatta' THEN 'done'
      WHEN 'fallita' THEN 'failed'
      ELSE last_status END;
  ```
- Cache, log, events, health and security speak English
  ([#90](https://github.com/Alessio-Siciliano/remige/issues/90)): errors in the `CACHE_*` and
  `LOG_*` settings, the `cache:*`, `event:list`, `make:event`, `make:listener`, `health`,
  `key:generate` commands, `Signer` and `Encrypter` errors, the `FakeEvents` assertions.
  Examples: `Invalid LOG_LEVEL 'X'. Allowed: ...` instead of
  `LOG_LEVEL 'X' non valido. Ammessi: ...`; `Token expired.` instead of `Token scaduto.`;
  `remige health` prints `Status: all ok` instead of `Stato: tutto ok`. In the JSON responses of
  `/healthz`, `/readyz` and `remige health --json` the check names and statuses (`ok`, `warn`,
  `fail`) do not change, but the `detail` text is in English (`/readyz` during shutdown says
  `shutting down` instead of `in chiusura`). Errors from the `cache:*`, `schedule:*`,
  `key:generate` and `health --only` commands start with `Error:`. `cache:prune` prints
  `Deleted 318 expired keys.` instead of `Chiavi scadute cancellate: 318.`.
- Removed the `remige.modules.archive` module with `ZipArchiver`
  ([#16](https://github.com/Alessio-Siciliano/remige/issues/16)): nothing in Remige used it.
  To create or extract zip files, use `zipfile` from the standard library, reading and writing
  the files with `Storage`. Archives in more formats, also with a password, are tracked in
  [#101](https://github.com/Alessio-Siciliano/remige/issues/101).
- Storage speaks English: `Path not allowed: '../x' is outside the storage folder.` instead
  of `Percorso non consentito: '../x'. Usa percorsi relativi, senza '..'.`. With this, all of
  Remige's code is in English ([#12](https://github.com/Alessio-Siciliano/remige/issues/12)).
- Storage is a single class that works on the `STORAGE_ROOT` folder
  ([#103](https://github.com/Alessio-Siciliano/remige/issues/103), step 1): removed
  `STORAGE_DRIVER`, `LocalStorage` and `MemoryStorage`. `Storage` is no longer abstract: you
  create it with `Storage(folder)`. In tests, instead of `STORAGE_DRIVER=memory`, set
  `STORAGE_ROOT` to a temporary folder (`str(tmp_path / "storage")`), as the
  `tests/conftest.py` from `remige new` now does. A `STORAGE_DRIVER` left in the `.env` is
  ignored: existing projects must change their `conftest.py`, otherwise the tests write into the
  project's `storage/` folder.
- Removed `normalize_path` and `storage_from_config`, which were only used inside the module:
  the module exposes `Storage` and `StorageProvider`. A path with `..` that stays inside the
  folder (`reports/../summary.csv`) is now accepted; paths that leave it are rejected as
  before.
- `Storage` keeps only the functions that do more than one line of Python: `put`, `files` and
  `path` ([#103](https://github.com/Alessio-Siciliano/remige/issues/103), step 2). Removed `get`,
  `get_text`, `exists` and `delete`: to read, open, move, copy or delete a file, ask for its
  path and use Python, for example `storage.path("imports/old.csv").read_text()`
  instead of `storage.get_text("imports/old.csv")`, `storage.path(...).unlink(missing_ok=True)`
  instead of `storage.delete(...)`. The guide has a table with the code for each operation.

### Added
- `Storage.read_csv` and `Storage.write_csv`
  ([#103](https://github.com/Alessio-Siciliano/remige/issues/103), step 3): read and write a
  CSV in one line, with rows as dictionaries. `read_csv` reads UTF-8 with or without Excel's
  BOM, accepts `delimiter` and `encoding`, and for a non-UTF-8 file suggests trying
  `encoding="cp1252"`. `write_csv` takes the header from the first row (or from `fieldnames`),
  creates the folders and writes nothing if a row has an extra column. The tutorial (import and
  health chapters) uses `read_csv`
  ([#105](https://github.com/Alessio-Siciliano/remige/issues/105)).

### Changed
- `remige new` and the `make:*` commands write files in English: comments, docstrings, test
  names and links to the English guide
  ([#86](https://github.com/Alessio-Siciliano/remige/issues/86)).
  `remige new` prints `Created the project in shop/: 13 files.` instead of
  `Creato il progetto in shop/: 13 file.`, and the argument is called `name` instead of `nome`
  (`remige new [--sqlite | --postgres] [--fastapi] name`). In the new project, the API home
  responds with the key `status` instead of `stato`. Existing projects do not change.
- The guide shows the same code and the same output, in English, in the Italian pages and in
  the English ones; in the Italian pages only the comments are translated. The diagrams of the
  architecture and of a scope's lifecycle have one version per language
  ([#91](https://github.com/Alessio-Siciliano/remige/issues/91)).
- The storage guide has a new section, "Multiple instances": when web and worker run
  separately, or the application runs in several copies, `STORAGE_ROOT` must point to a folder
  shared by all of them (a Docker volume, a `ReadWriteMany` `PersistentVolumeClaim`, an NFS
  volume). Removed from the guide and from the `Attachment.from_storage` docstring the sentences
  about a cloud bucket: Remige has no driver for buckets.
- The storage guide explains how to read and write JSON with `put`, `path` and Python's `json`
  module, in one line, without dedicated functions
  ([#103](https://github.com/Alessio-Siciliano/remige/issues/103), step 4).
- The logo says "A modular, lightweight Python framework" instead of "Decorator-based...":
  Remige does not use decorators for dependency injection
  ([#83](https://github.com/Alessio-Siciliano/remige/issues/83)).
- The CHANGELOG (every version), CONTRIBUTING and SECURITY are in English, like the code. The
  only Italian left is the documentation site, in `docs/it/`.

## [0.1.0a11] - 2026-12-16

A small cleanup release after the log work. The `HEALTH_*` and `APP_PREVIOUS_KEYS` settings are
checked at startup, so a wrong `.env` shows up before the deploy; with failover, the server name
no longer appears twice in errors. The guide explains how to check the configuration before the
deploy and how to read log files with `tail`, `grep`, `jq` and PowerShell. Two flaky tests were
fixed.

### Changed
- The `HEALTH_*` settings (`HEALTH_TIMEOUT`, `HEALTH_QUEUE_MAX_WAIT`,
  `HEALTH_SCHEDULE_MAX_DELAY`, `HEALTH_MAIL`) are checked at startup, like those of the other
  modules: a wrong value stops the application right away, instead of turning up at the first
  health check. This applies even if the check that uses them is not there: if you had a wrong
  but unused value, you must fix it.
- `APP_PREVIOUS_KEYS` without `APP_KEY` stops startup with a message that explains it, instead
  of saying "Manca APP_KEY" at the first signing or encryption.

### Fixed
- With `MAIL_DRIVER=failover` the server name appears only once, both in the `MailError` when
  no server succeeds (`Nessun trasporto ha inviato l'email. smtp (...): connessione
  rifiutata...; riserva (...): ...`) and in the `WARNING` log line for each server that fails.
  Before, it appeared twice (`smtp (...): smtp (...): ...`).

## [0.1.0a10] - 2026-12-15

The log, rebuilt in small steps: always on, with channels (`LOG_CHANNELS`, including one file per
day that cleans itself up), the JSON format with OpenTelemetry field names (`LOG_FORMAT=json`),
Remige's fields on every line (`event.name`, `remige.*`) and `trace_id` and `span_id` to follow
a piece of work from start to finish. Worker, scheduler, mail and `remige` commands write to the
log instead of using `print`, and email addresses no longer end up there. There are several
breaking changes: read them before upgrading.

### ⚠️ Breaking changes
- Without `LOG_LEVEL` the log level follows `APP_ENV`: `DEBUG` in development (`APP_ENV=local`,
  the default, or any value other than `production`), `INFO` with `APP_ENV=production`. Before,
  it was always `INFO`: in development you now also see the `debug` lines. To go back,
  set `LOG_LEVEL=INFO` in `.env`, which always wins.
- The log writes to standard output instead of standard error, when there is no `LOG_FILE`.
  Update any code that read the log from standard error, or separated the two streams.
- The application logger passes lines on to the root logger (before, `propagate=False`): if you
  configure Python's `logging` yourself, lines reach your configuration instead of Remige's
  output. In tests, `caplog` sees them without replacing the logger.
- A wrong `LOG_LEVEL` stops startup even without `LogProvider`.
- `remige queue:work` writes its lines to the log (logger `remige.queue`) instead of using
  `print`: they have a date and level, and follow `LOG_LEVEL`. A running job is `DEBUG`, so in
  production (`INFO`) it no longer shows; a finished job is `INFO`: what remains is startup,
  finished jobs, shutdown and problems (`LOG_LEVEL=DEBUG` to see everything).
  `Worker(output=...)` no longer exists: read the lines from the log, in tests with `caplog`.
- In the same way, `remige schedule:run` and `remige schedule:work` write to the log (logger
  `remige.schedule`), one line `Attività <nome>: <stato>`: running and skipped at `DEBUG`, done
  at `INFO`, failed at `ERROR` with the traceback. "Nessuna attività da eseguire alle 08:01" is
  `DEBUG`: with cron in production it no longer fills the log every minute.
  `Scheduler(output=...)` no longer exists.
- Email log lines have the format `Email "<oggetto>": <stato>`, like jobs and scheduled tasks:
  the text changes for the lines of the saved file (`MAIL_DRIVER=file`), of the email stopped by
  a listener and of the failover server that does not respond. Recipients refused by the server
  move from `WARNING` to `ERROR`: the email does not go out to them, and no exception says so.
  Update any code that looks for those phrases or that level in the log (for example an alert).
- A failing `remige` command writes `ERROR remige: Comando X fallito: ...` to the log instead of
  printing `Errore: ...` to standard error: with date and level, and in `LOG_FILE` if set. A
  Remige error stays without a traceback; any other error, which used to come out as a bare
  Python traceback, is now in the log with the traceback, and `remige` exits with code 1,
  closing the services. With `LOG_FILE` (or your own `logging`) the terminal says where to look:
  `Comando fallito: i dettagli sono nel log (storage/logs/app.log).`. Update any code that looked
  for `Errore:` in a command's output. Errors before the application exists (`remige` outside a
  project, a wrong `.env`) stay `Errore: ...`.
- The log line for refused recipients says how many, not who: `Email "Fattura": 1 destinatario
  rifiutato dal server (gli indirizzi sono in MailSent.refused)`. Before, it listed the
  addresses, which are personal data. The addresses remain in the `MailSent` event (`refused`).
  Update any code that looked for `destinatari rifiutati dal server:` in the log.
- The `MailError` message no longer contains the recipients' addresses: it ends up in the log,
  and they are personal data. When the server refuses all of them, the message says how many
  (`il destinatario è stato rifiutato`, `tutti e 2 i destinatari rifiutati`) with the server's
  response once per kind, and the addresses are in the new `MailError.refused`. In every server
  response quoted in the message, the addresses you were sending the email to become
  `<destinatario>`. Update any code that read the addresses from the error text.

### Added
- Every Remige log line has its own fields, which with `LOG_FORMAT=json` end up in
  `attributes`: `event.name`, a fixed name for each event (`remige.job.done`,
  `remige.task.failed`, `remige.mail.sent`, `remige.command.failed`, ...), and the `remige.*`
  fields of the job (name, number, queue, attempt, duration in ms), of the scheduled task (name,
  when it starts, duration), of the email (subject, transport, duration, how many recipients)
  and of the command. Build alerts and charts on these fields instead of on the text, which can
  change. Nothing changes in the text format.
- Log channels, with `LOG_CHANNELS`: where the log goes, even to several places at once.
  `console` (the terminal), `file` (always `LOG_FILE`), `daily` (one file per day,
  `app-2026-12-15.log`, which deletes on its own those older than `LOG_RETENTION_DAYS` days,
  default 14) and `null` (nowhere). Each channel can have its own minimum level after a colon:
  `LOG_CHANNELS=console,daily:WARNING` sends everything to the terminal and only problems to the
  file. `daily` never renames files, so several processes (web server, worker, scheduler) can
  write to it together. Without `LOG_CHANNELS` nothing changes: the terminal, or `LOG_FILE` if
  set. A wrong channel stops startup with a `ConfigError`.
- `LOG_FORMAT=json`: each log line becomes a JSON line with the OpenTelemetry fields
  (`timestamp` with the time zone, `severity_text`, `severity_number`, `body`, `attributes`,
  `resource`), for tools that collect logs (Grafana Loki, Datadog, Elastic, the cloud's log).
  The traceback is in the same line (`exception.stacktrace`); `resource` gives `service.name`
  (`APP_NAME`) and `deployment.environment.name` (`APP_ENV`). Fields passed with `extra`
  (`log.info("Ordine confermato", extra={"order_id": 42})`) go into `attributes`. The default
  stays `text`, the usual line.
- `trace_id` and `span_id` (W3C Trace Context) in every JSON log line: they tie together the
  lines of the same piece of work. Every web request, job attempt, scheduled task and `remige`
  command has its own `span_id`; a job inherits the `trace_id` of whoever queued it (saved in the
  payload, with no migrations), so request and job are a single story even in different
  processes. A request with the `traceparent` header continues that story. In a format of your
  own they show with `%(trace_id)s` and `%(span_id)s`; the `text` format does not change.
- `current_trace_id()` (from `remige`): the `trace_id` of the current piece of work, to show to
  the user (e.g. "error code") and find the log lines again; `None` outside a unit of work.

### Changed
- `LOG_FORMAT` accepts `text` (the default), `json` or a `logging` format with at least one
  `%(...)s` field. Any other value (e.g. `jsn`) stops startup with a `ConfigError`: before, every
  log line became that text.
- The `LOG_FILE` folder is created automatically if missing (before, startup failed with a
  `FileNotFoundError`); if it cannot be created, startup stops with a `ConfigError` that says
  which folder.
- A failing `remige` command says where to look based on the channels: today's file with
  `daily`, nothing if the line is already on the terminal. If no channel writes it
  (`LOG_CHANNELS=null`), the message goes to standard error: `Comando fallito: ...`.
- The worker writes a single line for each event, with the right level: `WARNING` for a failed
  job that will be retried (`Job SendMail "Fattura": fallito (tentativo 1 di 3, 12 ms),
  riprovo tra 60 s: ...`), `ERROR` with the traceback for one that failed on the last attempt
  or is unreadable. Before, a failed job gave two lines, one printed and one in the log. The
  health check notice (`--health-port`) and the `Ctrl+C` shutdown notice are log lines too.
- The scheduler also writes a single line for a failed scheduled task, instead of one printed
  (`FALLITA`) and one in the log.
- An email sent with SMTP leaves an `INFO` line in the log: `Email "Fattura": inviata con smtp
  (smtp.example.com:587) in 120 ms, 1 destinatario`. Before, a successful send left no trace.
  The line says how many recipients, not who: addresses are personal data.
- The log is always on: `logging.Logger` can be requested in the constructor without enabling
  anything, and `LogProvider` is no longer needed. Projects that list it keep working.
- An error that nobody handles ends up in the log: `CRITICAL` if it stops the program (a
  script, a program of yours), `ERROR` if it stops a thread. Before, it was the bare Python
  traceback on standard error, outside the log. Remige sets `sys.excepthook` and
  `threading.excepthook` when the `Application` is created, only if they are still Python's: a
  hook of yours (or Sentry's) stays as it is, and Ctrl+C stays as before.

### Fixed
- An empty `LOG_` setting in `.env` counts as not written: `LOG_LEVEL=` uses the default level
  instead of stopping startup, `LOG_FORMAT=` the usual format instead of lines without date or
  level. `LOG_FILE=` and `LOG_CHANNELS=` leave the log on the terminal.
- Remige's lines always show, even without `LogProvider`: with `MAIL_DRIVER=log` (the default)
  the email no longer disappears in a freshly created project or with `uvicorn main:api`, and
  worker and scheduler notices come out with date, level and name instead of bare. When it is
  created, the `Application` connects the application logger and Remige's loggers (`remige`,
  `remige.mail`, `remige.queue`, `remige.schedule`) to standard output (or to `LOG_FILE`). If
  Python's `logging` is already configured (`logging.basicConfig()`, a `dictConfig`, pytest),
  before or after creating the `Application`, the lines go there, only once
  ([#40](https://github.com/Alessio-Siciliano/remige/issues/40)).

## [0.1.0a9] - 2026-12-14

The bugs found while writing the tutorial: SQLite reading and then writing while another
connection writes, rebuild errors on the real table, `increment` behaving the same with every
cache driver. Watch out for the breaking change on `increment` with `CACHE_DRIVER=database`.

### ⚠️ Breaking changes
- With `CACHE_DRIVER=database`, `increment` and `decrement` on a key that does not hold an
  integer raise `TypeError`, like the in-memory cache, instead of `CacheError` on PostgreSQL
  (see below). Update any code that caught `CacheError` for this case.

### Fixed
- On SQLite, a connection that reads and then writes while another has written (or is
  writing) no longer fails right away with `database is locked`: the transaction, which has
  only read, restarts and the write waits its turn, as on PostgreSQL. It happened to a request
  that checks something and then writes while the worker or the scheduler are writing: with
  eight connections reading and writing together, before 38 writes out of 400 succeeded, now
  all of them do. This also applies to `AsyncConnection`
  ([#46](https://github.com/Alessio-Siciliano/remige/issues/46)).
- `increment` and `decrement` on a key that does not hold an integer (a string, even `"41"`, a
  float, `True`) behave the same with every driver: `TypeError`
  ("increment(): la chiave 'nome' non contiene un intero."), and the value stays as it is.
  Before, on SQLite there was no error and the value was overwritten with a number, losing it;
  on PostgreSQL the error was a `CacheError` asking whether the table exists. The check is in
  the same SQL statement as the sum: `increment` stays atomic
  ([#51](https://github.com/Alessio-Siciliano/remige/issues/51)).
- Database cache errors (missing table, database not responding) no longer add
  "(increment funziona solo su chiavi che contengono un intero.)", which was unrelated.
- On SQLite, a change that rebuilds the table and finds rows that break a constraint (a new
  `NOT NULL` column without a default, a primary key on repeated values, a `CHECK`) gives the
  error on the real table, `users`, instead of the temporary one `__remige_tmp_users`; this
  also holds for `CHECK`s, which before had no table. It is the same error as on PostgreSQL,
  and the driver's exception stays in `__cause__`
  ([#32](https://github.com/Alessio-Siciliano/remige/issues/32)).
- A migration stopped by a constraint also gives the typical cause and what to do, on every
  database: for a required column a `default(...)` or `nullable()`, for a unique constraint or a
  `CHECK` the rows to fix first.

## [0.1.0a8] - 2026-12-14

The full tutorial on the site, the same integrity errors with every database,
`remige new --sqlite`, and SQLite in WAL mode. Watch out for the breaking change on integrity
exceptions.

### ⚠️ Breaking changes
- A row that breaks a constraint no longer raises the driver's exception
  (`sqlite3.IntegrityError`, `psycopg.errors.UniqueViolation`, ...) but Remige's (see below).
  Update any code that caught the driver's exception: the original one stays in `__cause__`.
  Other driver errors do not change.

### Added
- `remige new --sqlite`: the database enabled with a SQLite file, with no server to install.
  `.env` points to `database.sqlite3`, in the project folder and outside git; no
  `remige[postgres]` dependency. Excludes `--postgres`
  ([#36](https://github.com/Alessio-Siciliano/remige/issues/36)).
- The same integrity errors with every database: `UniqueViolation`, `ForeignKeyViolation`,
  `NotNullViolation` and their parent `IntegrityError`, with the table, the columns and the
  constraint when the database reports them, and a message that never contains the values. They
  apply to `execute`, `insert`, `update`, the query builder and `commit()` (deferred
  constraints), also with the async connection
  ([#30](https://github.com/Alessio-Siciliano/remige/issues/30)).
- A tutorial on the site: a newsletter built step by step, from the first line to production.
  Twelve chapters: what we are building, creating the project, the subscribers table,
  subscribing (service, endpoint and tests), confirming the address (email with a signed link),
  sending from a worker (the queue in the database), reacting to a confirmation (an event and
  two listeners), a weekly summary (a scheduled task), counting subscribers (the cache),
  importing subscribers (a command and storage), logs and health checks, in production (a
  container image, PostgreSQL, Docker Compose, Kubernetes and tests in GitHub Actions). It uses
  SQLite, so no server is needed; if you prefer PostgreSQL, chapter 2 shows how. The code lives
  only in the pages: a test reassembles the project in each language and runs its tests
  ([#11](https://github.com/Alessio-Siciliano/remige/issues/11)).

### Changed
- The tools for developing Remige are no longer extras published on PyPI: `remige[dev]` and
  `remige[docs]` no longer exist, they are now the repository's `dev` and `docs` groups
  (`uv sync`, `uv sync --group docs`). The extras for Remige users remain `postgres` and
  `crypto`.
- Projects created by `remige new` can test endpoints that use the database
  ([#33](https://github.com/Alessio-Siciliano/remige/issues/33)):
  - with `--fastapi`, `main.py` builds the API in `create_api(application)` (the endpoints
    live on an `APIRouter`), and `tests/conftest.py` has the `client` fixture: the `TestClient`
    of the API built with the test's application, with migrations already run;
  - the test database is a SQLite file in the test's temporary folder instead of
    `sqlite:///:memory:`, so API requests and commands, which each open their own
    connection, see the same tables as the test.

  Projects already created do not change.

### Fixed
- Writing a date (`date` or `datetime`) on SQLite no longer gives a `DeprecationWarning` on
  Python 3.12 and later: Remige's SQLite driver has its own adapters, which write the same text
  as the now deprecated `sqlite3` ones. Databases already written are read as before
  ([#35](https://github.com/Alessio-Siciliano/remige/issues/35)).
- With SQLite, reading from the database and then queuing a job (`QUEUE_DRIVER=database`)
  outside a transaction no longer hangs for 5 seconds with `database is locked`: it happened in
  a scheduled task, in a job, in a command. A SQLite file now uses WAL mode, where readers do
  not block writers; `-wal` and `-shm` files appear next to the file, and the `.gitignore` of
  `remige new` excludes them. WAL does not work on a network file system
  ([#44](https://github.com/Alessio-Siciliano/remige/issues/44)).
  Several connections opened together on a new file (API, worker and scheduler starting
  together, health checks in parallel) wait for one of them to switch it to WAL instead of
  getting `database is locked`; and a connection that fails to set itself up is closed,
  instead of being left to the garbage collector (on Python 3.14 it gave a `ResourceWarning`).

## [0.1.0a7] - 2026-12-13

No changes to Remige's code: this version only changes how the package is built, signed and
described.

### Added
- Wheel and sdist have a provenance attestation signed with Sigstore on the GitHub release too,
  attached as `remige-<versione>.sigstore.json`; how to verify it is in `SECURITY.md`
  ([#9](https://github.com/Alessio-Siciliano/remige/issues/9)).
- On PyPI: the link to the documentation and keywords that describe all the modules, not just
  the container.

### Changed
- The package is built with exact, hash-verified versions of `hatchling` and `twine`, pinned in
  `uv.lock`, like everything the CI installs
  ([#8](https://github.com/Alessio-Siciliano/remige/issues/8)).
- The GitHub release notes are the CHANGELOG section for that version.

## [0.1.0a6] - 2026-12-12

### Added
- **Cache in the database** (`CACHE_DRIVER=database`): `DatabaseCache` stores values in a
  table (`CACHE_TABLE`, default `cache`) shared by all processes and pods. Create the table
  with `remige cache:table` and `remige migrate`.
- New cache methods, the same for every driver:
  - `many(chiavi, default=None)` and `set_many(valori, ttl=None)`: many keys with a single query;
  - `add` (stores only if the key is not there), `increment` and `decrement`: atomic even across
    pods;
  - `lock(nome, seconds=10, wait=10)`: a shared lock, with `with`, `acquire()` and
    `release()`; it expires on its own and only the holder can release it; `LockTimeout`;
  - `remember(..., lock=True)`: with many processes, only one computes the value;
  - `prune()`; `ttl` also accepts a `timedelta`;
  - the async versions: `get_async`, `many_async`, `set_async`, `set_many_async`, `add_async`,
    `has_async`, `delete_async`, `increment_async`, `decrement_async`, `remember_async`,
    `lock_async` (with `async with`).
- Commands `remige cache:table`, `remige cache:clear` (asks for confirmation in production,
  `--force`) and `remige cache:prune`, to schedule with `schedule.command("cache:prune").hourly()`.
- Errors `CacheError` (database or table not responding) and `CacheValueError` (a value that
  cannot be stored, reported right away in `set`).
- **Mail module rewritten** (`remige.modules.mail`, now a package), with the standard library
  only:
  - `Message` is checked when you create it (`InvalidMessage`, with a message that says what to
    fix): addresses in `to`, `cc`, `bcc`, `reply_to` as text, a list or `Address`, names with
    accents, international domains (punycode), a name with a comma in quotes; subject on one
    line; your own headers in `headers` (Remige's are reserved); `unsubscribe`
    (`List-Unsubscribe` and one-click unsubscribe, RFC 8058); `tags`; `message_id`. Every
    email has `Date` and `Message-ID`.
  - HTML only: the plain text is derived from the HTML (`html_to_text`).
  - Attachments from memory, from a file (`Attachment.from_path`) or from Storage
    (`Attachment.from_storage`, read when sending); the type comes from the name via a Remige
    table (`MIME_TYPES`: `fattura.pdf` → `application/pdf`, `note.txt` → `text/plain`,
    Office, OpenDocument, modern images...) or from the first bytes; `charset=utf-8` for text
    files, `method=` for `.ics` invitations; images inside the HTML with `Attachment.inline`
    (`cid:`).
  - `Mailer` is the service, the **transports** deliver: `LogTransport`, `FileTransport`
    (`MAIL_DRIVER=file`, `.eml` files in `MAIL_PATH`), `SmtpTransport`, `FailoverTransport`
    (`MAIL_DRIVER=failover`, `MAIL_FAILOVER=smtp,riserva,log`, with `MAIL_<NOME>_HOST`... for
    the other servers).
  - `mailer.queue(email, delay=...)` and `queue_async`: the email becomes a `SendMail` job, with
    3 attempts (after 1, 5 and 15 minutes) only for temporary errors; queue in `MAIL_QUEUE`.
    `send_many` sends several emails over a single connection; `send_async` does not block the
    event loop.
  - `MailError` with `temporary`: SMTP errors become clear messages (credentials, sender,
    rejected recipients, TLS, wrong port, timeout) with the setting to check. Recipients
    rejected while others are accepted end up in the log.
  - Events `MailSending` (change or stop the email) and `MailSent` (with the rejected
    recipients), with `EventsProvider`.
  - `MAIL_REPLY_TO`, `MAIL_TO_OVERRIDE` (in staging, all emails go to these addresses, the
    originals in `X-Remige-Original-To`/`-Cc`), `MAIL_TIMEOUT`.
  - `MAIL_KEEPALIVE`: the SMTP connection stays open for that many seconds after a send and the
    next email reuses it (useful in the queue worker); before reusing it, it sends `NOOP`, so a
    connection closed by the server is reopened without sending twice. It is reopened after
    100 emails and after an error; `app.shutdown()` closes it (`Mailer.close()`).
    With failover, `send_many` uses one connection per server.
  - Command `remige mail:test INDIRIZZO [--subject]`.
  - `FakeMailer` prepares emails like the real `Mailer` and has `queued`, `assert_sent`,
    `assert_queued`, `assert_nothing_sent`, `assert_nothing_queued`.
  - `HEALTH_MAIL=true` also checks the failover SMTP servers (`warn` if only some of them
    respond).
  - The guide also explains the providers' HTTP APIs (advantages, limits and how to write your
    own transport), SPF, DKIM, DMARC and the Gmail and Yahoo requirements.
- **`Job.should_retry(errore)`**: a job can say that an error does not deserve more attempts;
  the worker sends it straight to the failed jobs.
- The integration tests send real emails to [Mailpit](https://mailpit.axllent.org/), in CI
  too.

### Changed
- **Breaking: no module is active by default anymore.** `DEFAULT_PROVIDERS` no longer exists:
  you turn on each module (database, mail, storage, cache, log, events, queue, scheduler,
  security, health) by putting its provider in the provider list. In projects created with
  `remige new` the list is `ENABLED_PROVIDERS`, in `bootstrap/app.py`, and
  `tests/conftest.py` imports it. To update a project, replace
  `[*DEFAULT_PROVIDERS, AppProvider]` with the providers you actually use, e.g.
  `[DatabaseProvider, MailProvider, AppProvider]`.
- **Explicit errors for a module that is not active.** A service that asks for `Database`,
  `Mailer`, `Cache`, `Events`, `Hasher`... without its provider stops with a message that says
  which provider to add, in which file (`Application.defined_in`) and with which import, plus
  the link to the guide. The container no longer silently builds the classes of disabled
  modules (new hook `Container.explain_missing`).
- **Providers with `schedule()`, `listen` or `health()` are checked at startup**: without
  `ScheduleProvider`, `EventsProvider` or `HealthProvider`, `Application(...)` stops instead of
  ignoring them. The same message for `CACHE_DRIVER=database` or `QUEUE_DRIVER=database`
  without `DatabaseProvider`, a `queued` listener without `QueueProvider`,
  `without_overlapping()` without a database and `health_app()` without `HealthProvider`.
- **`remige` outside a project stops** with `ApplicationNotFound` ("Nessuna applicazione
  trovata in questa cartella..."), instead of using a fallback application: only
  `remige new`, `--help` and `--version` work. This way `remige migrate` in the wrong folder
  never touches a database.
- **`remige new`**: the project starts with no active modules; `--postgres` adds
  `DatabaseProvider` (and a test with the migrations), `--fastapi` no longer mounts `/health`
  (health checks are optional: the guide explains how to add them). Without `--postgres`
  the printed steps no longer contain `remige migrate`.
- **The cache stores values as JSON in memory too**, with the same encoding as queued jobs
  (dataclasses, dates, `Decimal`, enums, `UUID`, `bytes`, tuples...). `MemoryCache.get` returns
  a copy, no longer the stored object, and a value that cannot be written (a connection, a
  client, a `set`) gives `CacheValueError` instead of being kept as it is.
- `cache_from_config(config, app)` also receives the application; the `remige.modules.cache`
  module is now a package (the public imports do not change).
- **The `remige` command closes the services at the end** (`app.shutdown()`), even after an
  error or a Ctrl+C: the database pool, the SMTP connection, your `app_singleton` with
  `close()`. For `async` commands, with `await app.shutdown_async()` in the command's loop.
  `app.console.run()` closes nothing.
- **Breaking, mail:** `SmtpMailer` and `LogMailer` become the transports `SmtpTransport` and
  `LogTransport`; `Mailer` is no longer an abstract interface but the service
  (`Mailer(transport, sender=..., app=...)`): your own sending service implements `Transport`.
  `mailer_from_config(config, app)` receives the application. `Message.text` is no longer
  required (`html` is enough), addresses become `Address` (`message.to` is a tuple) and the
  type of an attachment without `mimetype` comes from its name instead of being
  `application/octet-stream`. `send()` returns the sent email. Code that asks for `Mailer` and
  calls `send(Message(...))` does not change.
- The `Cache` interface for your own driver: you implement the basic operations (`_read`,
  `_write`, `_add`, `_increment`, `_delete`, `_clear`, `_prune`) instead of `get`/`set`/
  `delete`/`clear`.

## [0.1.0a5] - 2026-12-12

### Added
- **Application health** (`remige.modules.health`, `HealthProvider` in
  `DEFAULT_PROVIDERS`):
  - `remige health` (`--ready`, `--only`, `--json`): runs all the checks together, each one
    with a time limit (`HEALTH_TIMEOUT`); exits with 1 only if a critical check fails.
  - The checks of the installed modules: `database` (`SELECT 1`, warns if there are migrations
    to run) and `storage`, critical; `cache`; `queue` (late jobs, jobs stuck halfway, failed
    jobs) and `scheduler` (scheduled tasks that did not start or failed), which only warn;
    `mail` with `HEALTH_MAIL=true`.
  - Your own checks in the providers' `health()` method: `health.check(nome, ClasseOFunzione,
    critical=..., timeout=...)`, with `Result.ok`, `Result.warn`, `Result.fail`.
  - `health_app(app)` in `remige.asgi`: `/livez`, `/readyz` and `/healthz` to mount in the web
    app; in production, details only with `HEALTH_TOKEN`.
  - `--health-port` for `queue:work` and `schedule:work`: the same endpoints, with a heartbeat
    that says whether the loop is still running.
  - `remige new --fastapi` already mounts `health_app` on `/health`.
- **`remige schedule:prune`**: deletes the rows of scheduled tasks removed from the code (asks
  for confirmation in production); `schedule:list` warns when there are some.
- **Passwords, signatures and encryption** (`remige.modules.security`, `SecurityProvider` in
  `DEFAULT_PROVIDERS`):
  - `Hasher`: passwords with `hashlib.scrypt` (`hash`, `verify`, `needs_rehash`); `verify(password,
    None)` takes as long as a real check, so it does not reveal which users exist; cost in
    `HASH_SCRYPT_N`.
  - `Signer`: texts and JSON data signed with HMAC-SHA256 (`sign`/`unsign`, `dumps`/`loads`),
    with expiry (`expires_in`) and a required `purpose`; `BadSignature` and `SignatureExpired`.
  - `Encrypter`: AES-256-GCM encryption (`encrypt`/`decrypt`, `encrypt_json`/`decrypt_json`)
    with the new `remige[crypto]` extra; `DecryptionError`.
  - `APP_KEY`, from which `Signer` and `Encrypter` derive separate keys (HKDF);
    `APP_PREVIOUS_KEYS` to change it without breaking anything. Command `remige key:generate`
    (`--show`, `--rotate`, `--force`). `remige new` already creates the key in the project's
    `.env`.
- **`remige new`**: creates a new project, ready to install, migrate and test: `app/`,
  `bootstrap/app.py`, a provider with commented examples (services, commands, events, scheduled
  tasks), `tests/` with an `app` fixture and a first test, `.env`, `.env.example`,
  `.gitignore`, `pyproject.toml` and `README.md`. `--postgres` sets up PostgreSQL and the
  `remige[postgres]` dependency; `--fastapi` adds `main.py` with `RemigeMiddleware` and its test.
  `remige new .` uses the current folder. It never overwrites anything and does not load the
  application, so it also works outside a project.
- Docs: the pages "Application health" (with the YAML for GKE) and "Passwords, signatures and encryption" (with `APP_KEY` in a Kubernetes Secret and the change with `rollout restart`); the section "Creating a project" in Installation; "A real project" in the first
  project starts from `remige new`.

### Changed
- **The scheduler has a single table, `scheduled_tasks`**, instead of `schedule_locks`: one
  row per scheduled task, with how the last run went (`last_due_at`, `last_run_at`,
  `last_status`, `last_duration_ms`, `last_error`) and the `without_overlapping()` lock.
  The state is written on every run and `remige health` uses it; without the table, scheduled
  tasks without `without_overlapping()` still run. `SCHEDULE_TABLE` is now `scheduled_tasks`.
  **From 0.1.0a4:** `remige schedule:table` and `remige migrate`; then, when you want, a
  migration that drops `schedule_locks`. `ScheduleLocks` and `LockTableError` become
  `ScheduleStore` and `ScheduleTableError`.

## [0.1.0a4] - 2026-12-11

### Added
- **Query builder** (`remige.modules.database.query`): `db.table("users")` on `Connection` and
  `AsyncConnection` builds the query in Python, with names in quotes and values always as
  parameters. It includes:
  - `where` (also with an operator, `None` as `IS NULL` and groups in parentheses with a
    function), `or_where`, `where_in`/`where_not_in`, `where_null`/`where_not_null`,
    `where_between`, `where_column` and `where_raw`;
  - `select` (with aliases and aggregate functions), `select_raw`, `distinct`, `join`,
    `left_join`, `group_by`, `having`, `order_by`, `latest`/`oldest`, `limit`, `offset`;
  - `get`, `first`, `find`, `value`, `pluck`, `exists`, `count`/`sum`/`avg`/`min`/`max`,
    `paginate` (a `Page` with `to_dict()` for JSON responses) and `chunk` for large tables;
  - `insert` (several rows in a single `INSERT`), `insert_get_id` (`RETURNING`), `update`,
    `increment`/`decrement`, `delete` and `truncate`; `update` and `delete` without `where` are
    an error;
  - `to_sql()` to see the SQL without running it; in the hand-written parts the placeholder is
    always `?`, translated to `%s` for PostgreSQL.
- **Rows as objects**: `into(Classe)` in the query builder and `into=` in `fetch_all`/`fetch_one`
  create `Classe(**riga)` (dataclasses, Pydantic models, ...), with types for mypy.
- **Events and listeners** (`remige.modules.events`): `events.dispatch(UtenteRegistrato(...))`
  delivers the event to the listeners (classes with `handle(evento)`, created by the container
  in the current scope, or functions), wired in a provider's `listen` dictionary or with
  `events.listen()`. A listener wired to a class also receives its subclasses.
  - `after_commit = True` on the listener: inside `@transactional` it runs after the commit,
    and on rollback it does not run;
  - `queued = True`: the listener runs on the queue, with `tries`, `backoff`, `queue` and
    `failed(evento, errore)`;
  - `dispatch_async` for `async` listeners; `FakeEvents` for tests;
  - commands `event:list`, `make:event`, `make:listener` (`EVENTS_PATH`, `LISTENERS_PATH`).
- **Queues and jobs** (`remige.modules.queue`): a job is a dataclass subclass of `Job`, with the
  data in its fields and the dependencies in the parameters of `handle()`. `queue.push(job,
  delay=, queue=)` inside a transaction queues the job after the commit.
  - drivers `sync` (default: runs right away, in its own scope) and `database` (tables `jobs`
    and `failed_jobs`; on PostgreSQL, several workers with `FOR UPDATE SKIP LOCKED`);
  - jobs stored as JSON, no `pickle`: simple types, dates, `Decimal`, `UUID`, `Enum`, nested
    dataclasses; data that cannot be stored is an error already at `push`;
  - `tries`, `backoff` (also a list per attempt), `failed(errore)` and `QUEUE_RETRY_AFTER`
    for the jobs of a crashed worker;
  - commands `queue:work` (`--queue` with priority, `--once`, `--stop-when-empty`, `--max-jobs`,
    `--max-time`; with `SIGTERM` it finishes the current job), `queue:table`, `queue:failed`,
    `queue:retry`, `queue:forget`, `queue:flush`, `make:job`; `FakeQueue` for tests;
  - settings `QUEUE_DRIVER`, `QUEUE_NAME`, `QUEUE_TABLE`, `QUEUE_FAILED_TABLE`,
    `QUEUE_RETRY_AFTER`, `JOBS_PATH`.
- **Scheduler** (`remige.modules.schedule`): scheduled tasks at fixed times are written in a
  provider's `schedule(self, schedule)` method, with `schedule.command("db:export backup.sql")`,
  `schedule.call(Classe o funzione)` (dependencies from the container) and
  `schedule.job(Job(...))` (queued).
  - frequencies (`every_minute` ... `every_thirty_minutes`, `hourly`, `hourly_at`, `daily_at`,
    `twice_daily`, `weekly_on`, `monthly_on`, `yearly`), days (`weekdays`, `weekends`,
    `days`, `mondays` ...) and `cron("...")` with its own cron parser, with no dependencies;
  - conditions `between`, `when`, `environments`; `timezone` per scheduled task and
    `SCHEDULE_TIMEZONE` (default: the server time);
  - `without_overlapping()`: never two runs at once, anywhere: on the same server, across
    different servers and from one minute to the next; once finished, the scheduled task keeps
    the lock until the end of its minute, so it runs on one server only. The locks live in a
    database table (`schedule:table`, `SCHEDULE_TABLE`); without a database, startup stops and
    explains what to do;
  - commands `schedule:run` (exit code 1 if a scheduled task fails), `schedule:work` (stays on
    and acts as cron; with `SIGTERM` it waits for the running scheduled tasks),
    `schedule:list`, `schedule:table`;
  - `Schedule.due(datetime)` to know, in tests too, what runs at a given time.
- `EventsProvider`, `QueueProvider` and `ScheduleProvider` in `DEFAULT_PROVIDERS`.
- **Actions after commit**: `Scope.after_commit(funzione)` runs the function at the commit of
  the outermost `@transactional` transaction (right away, if there is no transaction), and
  discards it on rollback. Listener `after_commit` and job `push` are built on this.
- The site pages Events, Queues and jobs, and Scheduled tasks, for those who have never used
  events, queues and cron, with runnable examples.
- **The documentation site**, in English (default language) and in Italian (under `/it/`):
  <https://alessio-siciliano.github.io/remige/> (MkDocs Material). A homepage, and the guides
  split into sections: Getting started (installation, the first project, configuration,
  structure, deploy), Architecture (lifecycle, container, providers, scope), The basics (web,
  console), Database, Digging deeper (modules, mail, storage, cache, log) and Testing.
- `pip install -e ".[docs]"` installs MkDocs; `mkdocs serve` shows the site locally.
- The CI workflow, after tests and integration, also builds the site with `--strict` (broken
  links and anchors stop the build) and checks external links; on every push to `main` it
  publishes it to GitHub Pages.
- `tests/test_docs.py`: every `python` block in the pages must be valid code, complete examples
  are run, and the two languages must have the same pages and the same examples.

### Removed
- The `examples/` folder: the examples are in the site pages, checked by the tests.
- The guides `docs/*.md`: their content is in the site (`docs/it/`, `docs/en/`).

## [0.1.0a3] - 2026-12-11

### Added
- **Schema builder** in `remige.modules.database.schema`: tables, columns, indexes and constraints
  written in Python, with the SQL generated for SQLite (3.35+) and PostgreSQL (17+). In migrations
  it is `self.schema`; elsewhere you ask the container for `Schema`. Guide: `docs/schema.md`. It
  includes:
  - every change in a `with` block: `schema.create(...)` creates a table,
    `schema.table(...)` changes it, renames it (`rename()`) or drops it (`drop()`,
    `drop_if_exists()`); the SQL runs when the block closes;
  - 30 column types (`id`, `string`, `decimal`, `enum`, `json`, `uuid`, `ip_address`,
    `datetime` with precision, ...) and `custom()` for any database type;
  - the options `nullable`, `default`, `use_current`, `unique`, `index`, `primary`,
    `references`, `collation`, `comment`, `starting_value`, the computed columns
    `stored_as`/`virtual_as` and `change()` (with `using()` to convert the values);
  - indexes on several columns, partial (`where`), on expressions, with the method (`algorithm`,
    PostgreSQL), full-text and spatial (PostgreSQL); `CHECK` constraints (`check`, `drop_check`);
  - the table options `if_not_exists`, `temporary`, `strict`, `without_rowid`, `unlogged`;
  - `has_table`, `has_column`, `columns`, `tables`, `drop_all_tables`;
  - on SQLite, native `DROP COLUMN` when that is enough; the changes SQLite cannot do with
    `ALTER TABLE` rebuild the table starting from its original `CREATE TABLE`: data,
    indexes, triggers, views, `CHECK` constraints, collations, computed columns and the
    `AUTOINCREMENT` counter are kept;
  - `Schema.register_dialect()` to add the dialect of another database.
- On SQLite, with foreign keys on, migrations suspend them and check them at the
  end, before the commit: a migration that leaves broken references fails.
- `STUBS_PATH` (default `stubs`): the project's templates for `make:migration` and `make:seeder`
  take precedence over the bundled ones.
- `Connection.insert`, `update` and `delete` (and the `await` versions of `AsyncConnection`): rows
  written without SQL, with the driver's placeholder (`?`, `%s`); `None` becomes `IS NULL`, a
  list `IN (...)`, an empty `where` is an error. `Database.register_driver(..., placeholder=...)`.
- **Data migrations** documented as the way to load the configuration at first
  startup, only once per database; `Schema.sync_auto_increment(...)` realigns the counters
  after rows written with their id (PostgreSQL).
- **SQL import and export**, for the connection's database or for another one (`--dialect
  sqlite|postgresql`). Guide: `docs/dati.md`.
  - `remige db:export [FILE]` (`--table`, `--schema-only`, `--data-only`): schema and data, with the
    `CREATE TABLE` written by the target dialect, the values as that database wants them,
    the foreign keys after the data on PostgreSQL and the counters realigned;
  - `remige db:import FILE`: runs an SQL file in a single transaction, stops if the file is
    for another database (header `-- remige: dialect=...`);
  - `remige migrate --pretend --output FILE [--dialect ...]` and `migrate:rollback --pretend
    --output FILE`: the migrations' SQL ready to run, with the `migrations` table;
  - `remige schema:import [--table] [--file] [--dialect] [--name]`: a migration from the tables
    that already exist (or from an SQL file), recorded as run if the tables are there;
  - `remige make:seeder Nome --from-table tabella`: a seeder with the table's rows;
  - `Seeder.run_sql_file("file.sql")`: an SQL file in the seeders' transaction; with a
    folder (`run_sql_file("catalogo")`) all its `.sql` files, in name order;
  - `remige db:export --per-table`: a folder with one file per table (`001_teams.sql`, ...),
    numbered in foreign key order; on PostgreSQL the keys go in a last file.
    `remige db:import CARTELLA` runs all its files in a single transaction;
  - two folders for SQL files, so they don't get mixed: `database/imports`
    (`IMPORTS_PATH`), which `db:import`, `schema:import --file` and `run_sql_file()` read from,
    and `database/exports` (`EXPORTS_PATH`), where `db:export` and
    `migrate --pretend --output` write. A relative path is taken inside the folder (`./` and
    absolute paths are taken as they are);
  - `remige db:import` without arguments runs all the `.sql` files in the imports folder, in
    name order; with a subfolder its `.sql` files; with a file, only if it is a `.sql`;
    `db:export` without a name writes `export_<data>_<ora>.sql`, `db:export -` to the screen.
- Reading existing tables: `Schema.inspect()` → `TableInfo` (columns, keys, indexes,
  `CHECK`), `reflect()` → the `Table` that recreates them; in the dialects `inspect`, `abstract_type`,
  `portable_expression`, `sync_auto_increment_sql`.
- `DataTransferError` for failed imports and exports.
- `docs/nuovo-database.md`: how to add an SQL database, with a complete example.
- `examples/database/imports/`: a sample SQL file to load with `remige db:import`.
- **`remige --help`** complete and in Italian: usage, options (`-h`, `-V/--version`, `--app`), the
  commands grouped by prefix (`db:`, `make:`, `migrate`, ...) and how to get help for a
  command; `remige --version`; a mistyped command gets a suggestion ("Forse
  cercavi: migrate"); argument errors are in Italian.

### Changed
- **SQLite checks foreign keys**: the driver runs `PRAGMA foreign_keys = ON` on every
  connection (before, SQLite ignored them). A row that references a missing row now
  fails with `IntegrityError`, as on PostgreSQL; migrations and `db:import` suspend them and
  check them at the end.
- The database module is split into `schema/` (the schema builder, with one dialect per
  database in `schema/dialects/<database>/`), `migrations/`, `seeders/` and `commands/` (the
  commands). The folder name says the role and the file name the content, without
  suffixes: `dialects/postgres/dialect.py`, `migrations/generator.py`, `seeders/runner.py`.
  `drivers.py` becomes `database.py`. The templates of the generated files are
  `.stub` files in `migrations/stubs/` and `seeders/stubs/`. Structure and conventions:
  `docs/database.md`.
- `make:migration` generates files that use the schema builder (`schema.create`, `schema.table`).
- `migrate:fresh` drops the tables with the schema builder; on SQLite it also drops the views.
- `--pretend` on SQLite runs the migrations on an in-memory copy of the schema, without data:
  the SQL shown is the real one, rebuilds included, and pending migrations see each
  other. Data reads still return empty results.
- `make:seeder` generates a seeder that does nothing until you write it (before, it ran
  `execute("...")` and failed with an SQL error).
- `docs/cli.md` has the complete reference of the 13 bundled commands: every argument and option,
  the allowed and rejected combinations, with examples and output.

### To do (roadmap)
- More optional drivers as extras: Redis for the cache, MySQL, ...
- Schema builder: dialects for MySQL/MariaDB, then SQL Server.
- Scope as a *Unit of Work*: automatic commit/rollback at the context boundary.

## [0.1.0a2] - 2026-12-10

### ⚠️ Breaking changes
Remige moves from decorator-based injection to **class-based dependency injection**.

- Services are registered **by class** instead of by name: `app.register(Connessione, ...)`
  instead of `app.register("db", ...)`, and `app.resolve(UserService)` returns a `UserService`.
- Removed `@inject` and `@with_db`: dependencies are declared in the **constructor** and
  transactions are handled with `@transactional(Connessione)`.
- CLI: removed the `@app.console.command(...)` decorator; commands are subclasses of `Command`
  registered with `app.console.add(...)`. A missing command now returns exit code `2`
  (the `argparse` convention) instead of `1`.

### Added
- **Bundled modules**, standard library only, each with an interface, implementations
  chosen by the settings and a provider; all can be turned on with `DEFAULT_PROVIDERS`
  (documented in `docs/moduli.md`, example in `examples/04_moduli_inclusi.py`):
  - `remige.modules.database`: SQL database; `Connection` per request (rows as dictionaries,
    ready for `@transactional`) and `Database`; SQLite and PostgreSQL drivers (extra
    `pip install "remige[postgres]"`, with psycopg 3), others with `Database.register_driver()`;
  - `remige.modules.mail`: `Mailer` with `SmtpMailer`, `LogMailer` and `FakeMailer`; `Message` with
    HTML, cc/bcc and attachments;
  - `remige.modules.storage`: `Storage` with `LocalStorage` and `MemoryStorage`, protected from
    paths that leave the folder;
  - `remige.modules.archive`: `ZipArchiver`, protected from *zip slip* and *zip bomb*;
  - `remige.modules.cache`: `Cache` with `MemoryCache` (expiry, `remember()`);
  - `remige.modules.log`: `logging.Logger` configured from the settings.
- **Database migrations**: versioned files in `database/migrations/`
  with a subclass of `Migration` (`up()`/`down()`), run in *batches* and each in a
  transaction. Commands `make:migration`, `migrate`, `migrate:status`, `migrate:rollback`,
  `migrate:reset`, `migrate:refresh`, `migrate:fresh` with the options `--step`,
  `--path`, `--force` and confirmation with `APP_ENV=production`), added by `DatabaseProvider`;
  `make:migration` prefills the file from the name (`create_users_table`, `add_x_to_users_table`).
  `Migrator` to use them from code; `MigrationError`. Guide in `docs/migrazioni.md`, example in
  `examples/database/migrations/`.
- **`remige` command** (also `python -m remige`): finds the application with
  `--app modulo:variabile`, `REMIGE_APP`, `bootstrap/app.py`/`app.py`/`main.py`, or uses the
  bundled modules; `remige migrate` works in a project with only `.env` and `database/migrations/`.
- **`AsyncConnection`** for `async def` endpoints: the same methods as `Connection` with `await`,
  connection opened on first use and closed at the end of the scope; async psycopg for PostgreSQL,
  SQLite in a thread. `Database.register_driver(..., async_driver=...)`.
- **Seeders**: classes in `database/seeders/` with dependencies in the constructor, run in
  a single transaction; `Seeder.call()` to call others. Commands `remige db:seed [--class]`,
  `remige make:seeder` and the `--seed` option of `migrate`, `migrate:fresh`, `migrate:refresh`.
  `SeederRunner` to use them from code; `SeederError`. Guide in `docs/seeder.md`, example in
  `examples/database/seeders/`.
- **`migrate --pretend`** and **`migrate:rollback --pretend`**: show the SQL without running it.
- **`remige schema:dump [--prune]`**: saves the schema to `database/schema/<database>-schema.sql`
  (`SCHEMA_PATH`); on an empty database `migrate` loads it before the later migrations.
  PostgreSQL uses `pg_dump`/`psql`, with the password in `PGPASSWORD`.
- **`app.override(Tipo, oggetto)`**: replaces a service inside a `with`, for tests.
- **Connection pool** for PostgreSQL (`DB_POOL=true`, `DB_POOL_MIN`, `DB_POOL_MAX`,
  `DB_POOL_TIMEOUT`), with `psycopg_pool` (now in the `postgres` extra), sync and async:
  requests borrow an open connection and give it back, after a rollback
  of uncommitted changes. `Database.register_driver(..., pool=..., async_pool=...)`
  for other databases.
- **`Config`**: settings read from `.env` and environment variables, with typed reads;
  every `Application` has one, injectable anywhere. `ConfigError` and `UnsafePathError`.
- **Autowiring by type**: the `Container` builds services by reading the annotations of the
  constructor (or of the factory), recursively. Unregistered concrete classes build
  themselves; abstract classes and `Protocol`s are bound to an implementation
  (`app.singleton(Mailer, SmtpMailer)`).
- Registration shortcuts `app.transient()`, `app.scoped()`, `app.singleton()` and
  `app.instance()` (an object already built, not closed by Remige at `shutdown`).
- **`ServiceProvider`** with the `register()` and `boot()` phases:
  `Application(providers=[...])` and `app.register_provider(...)`.
- **`Command`**: class-based CLI commands with `argparse` arguments and options, dependencies in the
  constructor and `handle()` also `async def`.
- **`@transactional(Connessione)`**: commit/rollback around service methods, also with
  async drivers; nested transactions join the outer one (a single commit).
- `resolve(Tipo)`: takes a service from the active scope where there is no constructor (function
  endpoints, scripts).
- Checks on the dependency graph: `CircularDependencyError`, `ScopeMismatchError` (an
  `app_singleton` that depends on a `scoped` service, even indirectly) and
  `UnresolvableDependencyError`.
- `RemigeMiddleware` (`remige.asgi`): ASGI middleware that opens a scope for every HTTP request or
  WebSocket connection and closes the `app_singleton`s when the server shuts down (lifespan).
  No external dependencies; documented in `docs/web.md`, example in `examples/03_fastapi.py`.
- Support for **async drivers**: `app.scope_async()` and the new `app.shutdown_async()`
  await async `aclose()`/`close()`.
- `AsyncResourceError`: raised when an async connection is used by `@transactional` on a
  sync method, instead of silently losing the commit.
- `py.typed` marker (PEP 561): type checkers now use Remige's annotations.
- Automatic publishing to PyPI and GitHub release when a `v*` tag is created
  (`.github/workflows/release.yml`, with Trusted Publishing: no stored token).
- `.env.example` with all the settings of the bundled modules.
- `SECURITY.md` to report vulnerabilities privately; templates for bugs and proposals.
- Test coverage measured in CI (minimum threshold 95%, currently at 100%) and published on Codecov
  (token in the `CODECOV_TOKEN` secret);
  type checking with mypy and formatting checks in CI; Dependabot updates the GitHub Actions
  every week.
- CI: an integration job tests the database module on a real PostgreSQL (service
  container, `pytest -m integration tests/integration`).

### Changed
- `migrate:status` and the other reads no longer create the `migrations` table: the first
  `migrate` creates it.
- **Tests rewritten with pytest**, in a `tests/` folder that mirrors the packages
  (`tests/container`, `tests/modules/database/migrations`, ...): `pytest tests/container` tests
  only the container. Unit tests use no real services (PostgreSQL is faked) and cover
  100%; the ones on a real PostgreSQL are in `tests/integration`, with `pytest -m integration`.
- Migrations are the `remige.modules.database.migrations` subpackage (`migration`,
  `migrator`, `stubs`, `commands`); imports from `remige.modules.database` don't change.
- README in English (the PyPI description too); the guides in `docs/` stay in Italian.
- **Settings are checked at startup**: every provider of the bundled modules creates its
  service in `boot()`, so a `DATABASE_URL` without a driver (or without psycopg), a missing
  `MAIL_HOST` or a wrong `LOG_LEVEL` stop `Application(...)` instead of the first request.
  `Database.register_driver()` accepts `requires=(pacchetto, comando)` for this check.
- **Plaintext SMTP login rejected**: with a user, `SmtpMailer` requires STARTTLS or SSL;
  `MAIL_INSECURE_LOGIN=true` for local servers that don't support them.
- `remige.modules.database` is now a package (`connection`, `drivers`, `pool`, `migrations/`,
  `provider`); imports from `remige.modules.database` don't change.
- SQLite opens connections with `autocommit=False`: `CREATE`/`ALTER TABLE` are in a
  transaction too, and rollback undoes them.
- **Faster startup**: the bundled modules load on first use, `asyncio` only for async
  commands and `smtplib`/`ssl` only when an email is sent. `import remige` goes from ~105 to
  ~48 ms, of which ~43 are the base standard library (`typing`, `inspect`, `pathlib`, `logging`).
- The version is written only in `__version__` (`src/remige/__init__.py`); `pyproject.toml` reads
  it from there. README links are absolute, so they work on the PyPI page too.
- Package reorganized: the `container/` subpackage holds container, scope and context;
  the `modules/` subpackage holds the bundled modules; the root holds the single modules
  `application`, `config`, `console`, `provider`, `transactional` and `asgi`.
- `run_in_context()` and `run_in_context_async()` are typed: they return the type of the
  function they run.
- Scope activation centralized in `activate_scope()` (`container/context.py`), used by both
  `Application.scope()` and `Application.scope_async()`.
- Docs: `docs/decoratori.md` replaced by `docs/transazioni.md`; `docs/concetti.md` and
  `docs/cli.md` rewritten for the class-based API.

### Fixed
- With async drivers `commit`, `rollback` and `close` were called without `await`: the commit
  didn't happen and connections stayed open (only a `RuntimeWarning: coroutine was never awaited`).
- Closing the `app_singleton`s now logs errors to the `remige` logger, like closing
  `scoped` resources, instead of ignoring them.
- Context manager annotations: `Generator`/`AsyncGenerator` instead of `Iterator`
  (deprecated with `@contextmanager`); added the missing return type to `scope_async()`.
- Examples in `examples/` typed: they pass `mypy --strict` and `pyright` in strict mode.

## [0.1.0.dev1] - 2026-12-09

### Added
- `Application` instantiable with a dedicated `Container` (no global Singleton).
- Three lifetimes: `transient`, `scoped`, `app_singleton`.
- Scope isolation per context through `contextvars` (safe with asyncio and threads).
- `@inject` and `@with_db` decorators, both *async-aware*.
- Thread-safe creation of `app_singleton`s.
- Orderly closing of `scoped` resources at the end of the context and of `app_singleton`s at
  `shutdown`.
- Decorator-based CLI (`app.console.command`), with commands run inside a scope.
- Complete test suite, including the isolation test between concurrent contexts.
