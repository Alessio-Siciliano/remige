---
title: "Comandi"
---

Remige include una piccola CLI (`app.console`) per i comandi da terminale. Ogni comando è una
sottoclasse di `Command` e viene eseguito **dentro uno scope isolato**: le sue dipendenze si
chiedono nel costruttore, come per qualsiasi servizio.

> **Ogni applicazione può aggiungere i suoi comandi.** Chi installa Remige non è limitato ai
> comandi inclusi (`migrate`, `db:seed`, ...): può scriverne quanti ne vuole per il proprio
> progetto (import di dati, report, pulizie periodiche, invio di email, ...) e lanciarli con lo
> stesso comando `remige`, accanto a quelli inclusi. Bastano tre passi:
>
> 1. scrivere una sottoclasse di `Command` ([sotto](#scrivere-un-comando));
> 2. registrarla nel `boot()` di un provider della tua applicazione ([Registrarlo](#registrarlo));
> 3. lanciarla con `remige nome:comando` ([Eseguirlo](#eseguirlo-con-remige)).
>
> I comandi inclusi sono scritti nello stesso modo: non hanno privilegi rispetto ai tuoi.

## Scrivere un comando

```python title="app/commands/report_users.py"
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

- `name`: il nome con cui si invoca il comando;
- `help`: la descrizione mostrata da `--help`;
- `configure()`: argomenti e opzioni, con l'`ArgumentParser` standard;
- `handle()`: il lavoro vero. Può essere anche `async def`.

## Registrarlo

Nel `boot()` di un provider, quello della tua applicazione:

```python title="providers/app_provider.py"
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
    AppProvider,  # aggiunge i tuoi comandi nel boot()
]

app = Application(providers=ENABLED_PROVIDERS)
```

I comandi dei moduli (`migrate`, `queue:work`...) ci sono solo con il loro provider nella lista:
vedi [Comandi inclusi](#comandi-inclusi).

## Eseguirlo con `remige`

I comandi si lanciano sempre con `remige`. Dalla cartella del
progetto:

```text
$ remige --help                  # tutti i comandi: i tuoi e quelli dei moduli attivi (anche solo `remige`)
$ remige report:users --help     # argomenti e opzioni di un comando
$ remige --version               # la versione di Remige (anche -V)
$ remige report:users --days 30
New users: 42
```

`remige --help` mostra uso, opzioni e comandi, raggruppati per prefisso (`db:`, `make:`,
`migrate`, ..., e i tuoi, es. `report:`). Qui l'applicazione ha il modulo database attivo:

```text
$ remige --help
usage: remige <command> [arguments] [options]

Remige {{ remige_version }}: the application's commands.

options:
  -h, --help            show this help message and exit
  -V, --version         show the version and exit
  --app MODULE:VARIABLE
                        the application to use (default: bootstrap/app.py,
                        app.py or main.py)

commands:
 db
  db:export           Write schema and data as SQL (one file, or one per table),
                      for this database or another one
  db:import           Run the SQL files of the imports folder (or a subfolder,
                      or one file) in one transaction
  db:seed             Fill the database with the seeders (DatabaseSeeder or
                      --class)
 make
  make:migration      Create the file of a new migration
  make:seeder         Create the file of a new seeder
 migrate
  migrate             Run the pending migrations
  ...
 report
  report:users        Show how many users signed up in the last few days

Help on a command: remige <command> --help
```

L'aiuto di un comando elenca i suoi argomenti e opzioni, con il testo di `help=` di
`add_argument` (dagli anche un `metavar` leggibile, es. `metavar="DAYS"`):

```text
$ remige report:users --help
usage: remige report:users [-h] [--days DAYS]

Show how many users signed up in the last few days

options:
  -h, --help   show this help message and exit
  --days DAYS  how many days to consider
```

Un comando scritto male riceve un suggerimento:

```text
$ remige migrat
Unknown command 'migrat'.
Did you mean: migrate, migrate:reset, migrate:fresh
Available commands: remige --help
```

I comandi senza prefisso (es. `serve`) finiscono nel gruppo `general`; dare un prefisso ai
tuoi (`report:users`, `report:sales`) li tiene insieme nell'elenco.

`remige` trova da solo `bootstrap/app.py`. Cerca la variabile `app`, in ordine:

1. dove indicato con `remige --app module:variable ...`;
2. nella variabile d'ambiente `REMIGE_APP` (stesso formato), es. `REMIGE_APP=my_project.app:app`;
3. in `bootstrap/app.py`, `app.py` o `main.py` della cartella corrente.

**Se non la trova, non ne inventa una.** In una cartella che non è un progetto (o che non ha
nessuno di quei file) funzionano solo `remige new`, `remige --help` e `remige --version`:
l'aiuto mostra soltanto `new`. Ogni altro comando si ferma, senza toccare niente:

```text
$ remige migrate
Error: No application found in this folder (looked for: bootstrap/app.py, app.py, main.py, with an `app` variable).
Create a project with `remige new`, or name your application with `remige --app module:app`.
```

Così `remige migrate` lanciato nella cartella sbagliata non tocca mai un database per errore,
neanche se lì c'è un `.env` con un `DATABASE_URL`.

Se `remige` non è nel `PATH` (es. un virtualenv non attivato), `python -m remige ...` è la
stessa cosa.

Se un comando fallisce, `remige` lo scrive nel log ed esce con codice `1`:

```text
$ remige migrate
2026-12-15 10:12:40,551 ERROR    remige: Command migrate failed: The migration '2026_03_01_000000_add_phone_to_users_table' (up) failed: ...
```

Un errore di Remige ha un messaggio che dice cosa fare, senza traceback; ogni altro errore ha
anche il traceback. Se il log va in un file e non sul terminale
([`LOG_CHANNELS`](logging.md#dove-va-il-log-i-canali)), il terminale dice dove
guardare (`Command failed: the details are in the log (storage/logs/app-2026-12-15.log).`). Gli errori che arrivano
prima che l'applicazione esista, come quello qui sopra, restano `Error: ...` sullo standard
error. Tutti i casi sono in [Log](logging.md#errori-che-nessuno-gestisce).

**Alla fine di ogni comando**, anche dopo un errore o un Ctrl+C, `remige` chiude i servizi
dell'applicazione con `app.shutdown()`: il pool di connessioni del database, la connessione SMTP
tenuta aperta da [`MAIL_KEEPALIVE`](mail.md#riusare-la-connessione-mail_keepalive),
e ogni tuo `app_singleton` con un metodo `close()`. Per un comando `async` la chiusura avviene
con `await app.shutdown_async()`, nello stesso event loop del comando: i pool asincroni sono
legati a lui. `app.console.run([...])`, che si usa nei test, invece non chiude niente: i servizi
restano pronti per il comando successivo.

## Codici di uscita

`remige` esce con questi codici, utili negli script e nei deploy:

- `0` — comando eseguito, `--help`, `--version`, o nessun comando (stampa l'aiuto);
- `2` — comando inesistente o argomenti non validi (convenzione di `argparse`);
- il valore restituito da `handle()` se è un `int` (`None` vale `0`).

## Comandi inclusi

I comandi inclusi arrivano con i moduli: ognuno c'è solo se il provider del suo modulo è tra i
provider dell'applicazione (vedi [Attivare i moduli](index.md#attivare-i-moduli)).
In tutto sono 33. Le guide spiegano
il perché; qui c'è il riferimento completo: ogni argomento, ogni opzione, le combinazioni
ammesse e quelle rifiutate.

| Gruppo | Comandi | Guida |
|---|---|---|
| migrazioni | `make:migration`, `migrate`, `migrate:status`, `migrate:rollback`, `migrate:reset`, `migrate:refresh`, `migrate:fresh` | [Migrazioni](../database/migrations.md) |
| schema | `schema:dump`, `schema:import` | [Migrazioni §7-8](../database/migrations.md#7-lo-schema-in-un-file-schemadump), [Import ed export §5](../database/import-export.md#5-schemaimport-dallsql-alle-migrazioni) |
| seeder | `make:seeder`, `db:seed` | [Seeder](../database/seeding.md) |
| import ed export | `db:export`, `db:import` | [Import ed export](../database/import-export.md) |
| cache | `cache:table`, `cache:clear`, `cache:prune` | [Cache](cache.md#comandi) |
| eventi | `event:list`, `make:event`, `make:listener` | [Eventi](events.md#comandi) |
| code | `queue:work`, `queue:table`, `queue:failed`, `queue:retry`, `queue:forget`, `queue:flush`, `make:job` | [Code e job](queues.md#comandi) |
| scheduler | `schedule:run`, `schedule:work`, `schedule:list`, `schedule:table`, `schedule:prune` | [Attività pianificate](scheduling.md#comandi) |
| sicurezza | `key:generate` | [Password, firme e cifratura](security.md#3-la-chiave-segreta-app_key) |
| salute | `health` | [Salute dell'applicazione](health.md#3-il-comando-remige-health) |

`remige --help` li elenca tutti, insieme ai tuoi. I nomi dei tuoi comandi non devono
coincidere con quelli inclusi.

In più c'è sempre `remige new`, che crea un progetto nuovo e funziona anche fuori da un
progetto: vedi [Creare un progetto](../getting-started/installation.md#creare-un-progetto-remige-new).

### Regole comuni

**Cartelle e file.** Ogni comando ha le sue cartelle, prese dalle impostazioni:

| Impostazione | Default | Usata da |
|---|---|---|
| `MIGRATIONS_PATH` | `database/migrations` | i comandi `make:migration`, `migrate*`, `schema:*` (o `--path`) |
| `SEEDERS_PATH` | `database/seeders` | `make:seeder`, `db:seed` (o `--path`) |
| `EXPORTS_PATH` | `database/exports` | `db:export`, `--output` |
| `IMPORTS_PATH` | `database/imports` | `db:import`, `schema:import --file` |

Un file passato a `db:export`, `db:import`, `--output` e `--file` è relativo alla sua
cartella, **a meno che** sia assoluto o inizi con `./` o `../`: allora si usa com'è (dalla
cartella corrente). `--path` invece è sempre un percorso normale, relativo alla cartella
corrente.

```text
$ remige db:export backup.sql            # database/exports/backup.sql
$ remige db:export ./backup.sql          # ./backup.sql
$ remige db:export /tmp/backup.sql       # /tmp/backup.sql
$ remige db:import ../other/data.sql     # ../other/data.sql
```

**`--dialect`** è il database per cui è (o deve essere) scritto l'SQL: `sqlite`,
`postgresql` (o `postgres`), o uno che hai [aggiunto tu](../under-the-hood/new-database.md). Un nome
sconosciuto si ferma subito, prima di scrivere qualcosa.

**Produzione e `--force`.** Con `APP_ENV=production` i comandi che modificano il database
chiedono conferma (`[y/N]`). Senza un terminale (un deploy automatico) non possono chiedere:
rifiutano, e serve `--force`. Fuori dalla produzione `--force` non cambia nulla.

| Chiede conferma (ha `--force`) | Non chiede mai |
|---|---|
| `migrate`, `migrate:rollback`, `migrate:reset`, `migrate:refresh`, `migrate:fresh`, `db:seed`, `db:import` | `make:migration`, `make:seeder`, `migrate:status`, `schema:dump`, `schema:import`, `db:export`, e `--pretend` |

```text
$ APP_ENV=production remige migrate
This is production (APP_ENV=production). Go ahead? [y/N] n
Command cancelled.
$ APP_ENV=production remige migrate --force        # nel deploy
Migrated: 2026_12_10_090000_create_users_table
```

Il codice di uscita è `0` se il comando è riuscito, `1` se si è fermato (conferma negata,
file mancante, opzioni incompatibili tra loro), `2` se gli argomenti non sono validi.

### `make:migration`

```text
remige make:migration NAME [--path FOLDER]
```

| Argomento / opzione | Cosa fa |
|---|---|
| `NAME` | obbligatorio: cosa fa la migrazione, in `snake_case`. `create_<tabella>_table` crea uno scheletro con `create()`, gli altri con `table()` |
| `--path FOLDER` | scrive in un'altra cartella invece di `MIGRATIONS_PATH` |

```text
$ remige make:migration create_posts_table
Created: database/migrations/2026_12_11_093000_create_posts_table.py
$ remige make:migration add_slug_to_posts_table
Created: database/migrations/2026_12_11_093512_add_slug_to_posts_table.py
$ remige make:migration create_audit_table --path database/audit
Created: database/audit/2026_12_11_094001_create_audit_table.py
```

### `migrate`

```text
remige migrate [--step] [--seed] [--force] [--path FOLDER]
remige migrate --pretend [--output FILE] [--dialect DATABASE] [--path FOLDER]
```

| Opzione | Cosa fa |
|---|---|
| (nessuna) | esegue le migrazioni in sospeso, tutte in un batch. Se il database è vuoto e c'è uno schema salvato (`schema:dump`), lo carica prima |
| `--step` | un batch per ogni migrazione: `migrate:rollback` poi le annulla una alla volta |
| `--seed` | dopo le migrazioni esegue `DatabaseSeeder` |
| `--force` | in produzione, non chiede conferma |
| `--pretend` | mostra l'SQL delle migrazioni in sospeso, senza eseguirlo (non chiede conferma) |
| `--output FILE` | con `--pretend`: scrive l'SQL in `EXPORTS_PATH/FILE`, pronto da eseguire, con la tabella `migrations` |
| `--dialect DATABASE` | con `--pretend`: l'SQL per un altro database, **da zero** (tutte le migrazioni, non solo quelle in sospeso) |
| `--path FOLDER` | le migrazioni di un'altra cartella |

Combinazioni:

| Comando | Risultato |
|---|---|
| `remige migrate` | esegue |
| `remige migrate --step` | esegue, un batch per migrazione |
| `remige migrate --seed` | esegue, poi i seeder |
| `remige migrate --step --seed --force` | tutto insieme, in produzione senza domanda |
| `remige migrate --pretend` | SQL sullo schermo, per questo database |
| `remige migrate --pretend --dialect postgresql` | SQL sullo schermo, per PostgreSQL, da zero |
| `remige migrate --pretend --output install.sql` | SQL in `database/exports/install.sql` |
| `remige migrate --pretend --output install.sql --dialect postgresql` | SQL per PostgreSQL in un file, da zero |
| `remige migrate --output x.sql` / `--dialect ...` senza `--pretend` | rifiutato: `Error: --output and --dialect only work with --pretend.` |

`--step` e `--seed` con `--pretend` non hanno effetto: `--pretend` non esegue nulla.

```text
$ remige migrate
Migrated: 2026_12_10_090000_create_users_table
Migrated: 2026_12_11_090000_add_email_to_users_table
$ remige migrate
Nothing to migrate.
$ remige migrate --pretend
2026_12_11_100000_create_posts_table
  CREATE TABLE "posts" ("id" INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL, ...)
$ remige migrate --pretend --output install-pg.sql --dialect postgresql
SQL written: database/exports/install-pg.sql
$ remige migrate --seed
Migrated: 2026_12_11_100000_create_posts_table
Seeded: DatabaseSeeder
```

### `migrate:status`

```text
remige migrate:status [--path FOLDER]
```

Una riga per migrazione: il batch in cui è stata eseguita, o `pending` (in sospeso).

```text
$ remige migrate:status
batch 1      2026_12_10_090000_create_users_table
batch 2      2026_12_11_090000_add_email_to_users_table
pending      2026_12_11_100000_create_posts_table
$ remige migrate:status --path database/audit
No migrations in database/audit.
```

### `migrate:rollback`

```text
remige migrate:rollback [--step N] [--force] [--path FOLDER]
remige migrate:rollback --pretend [--output FILE] [--step N] [--path FOLDER]
```

| Opzione | Cosa fa |
|---|---|
| (nessuna) | annulla l'ultimo batch (con `down()`, dall'ultima alla prima) |
| `--step N` | annulla le ultime `N` migrazioni, di qualunque batch |
| `--pretend` | mostra l'SQL di `down()`, senza eseguirlo |
| `--output FILE` | con `--pretend`: lo scrive in `EXPORTS_PATH/FILE` |
| `--force` | in produzione, non chiede conferma |
| `--path FOLDER` | le migrazioni di un'altra cartella |

`--output` senza `--pretend` è rifiutato (`Error: --output only works with --pretend.`). Il rollback non ha
`--dialect`: l'SQL di `down()` è sempre per il database collegato.

```text
$ remige migrate:rollback
Rolled back: 2026_12_11_100000_create_posts_table
$ remige migrate:rollback --step 2
Rolled back: 2026_12_11_090000_add_email_to_users_table
Rolled back: 2026_12_10_090000_create_users_table
$ remige migrate:rollback --pretend --step 1
2026_12_11_100000_create_posts_table
  DROP TABLE "posts"
$ remige migrate:rollback --pretend --output rollback.sql
SQL written: database/exports/rollback.sql
```

### `migrate:reset`

```text
remige migrate:reset [--force] [--path FOLDER]
```

Annulla **tutte** le migrazioni eseguite, con `down()`, dall'ultima alla prima.

```text
$ remige migrate:reset
Rolled back: 2026_12_11_090000_add_email_to_users_table
Rolled back: 2026_12_10_090000_create_users_table
$ APP_ENV=production remige migrate:reset --force
```

### `migrate:refresh`

```text
remige migrate:refresh [--step N] [--seed] [--force] [--path FOLDER]
```

| Opzione | Cosa fa |
|---|---|
| (nessuna) | annulla tutte le migrazioni e le riesegue |
| `--step N` | annulla e riesegue solo le ultime `N` |
| `--seed` | alla fine esegue `DatabaseSeeder` |
| `--force`, `--path` | come sopra |

```text
$ remige migrate:refresh                  # tutto da capo, con down() e up()
$ remige migrate:refresh --step 1         # rifai solo l'ultima, mentre la scrivi
$ remige migrate:refresh --seed           # da capo, con i dati di prova
$ remige migrate:refresh --step 2 --seed --force
```

### `migrate:fresh`

```text
remige migrate:fresh [--seed] [--force] [--path FOLDER]
```

Elimina **tutte le tabelle** (senza `down()`: anche quelle create a mano) e riesegue le
migrazioni. È il modo più veloce per ripartire da zero in sviluppo; in produzione serve
conferma.

```text
$ remige migrate:fresh
Tables dropped: 2
Migrated: 2026_12_10_090000_create_users_table
$ remige migrate:fresh --seed
$ remige migrate:fresh --path database/audit
```

### `schema:dump`

```text
remige schema:dump [--prune] [--path FOLDER]
```

| Opzione | Cosa fa |
|---|---|
| (nessuna) | salva lo schema e l'elenco delle migrazioni eseguite in `database/schema/<database>-schema.sql` |
| `--prune` | poi cancella i file delle migrazioni ora contenute nello schema |
| `--path FOLDER` | la cartella delle migrazioni da registrare (e da cancellare con `--prune`) |

Su PostgreSQL usa `pg_dump`, che deve essere installato. Un `migrate` su un database vuoto
carica prima lo schema e poi esegue solo le migrazioni più nuove.

```text
$ remige schema:dump
Schema saved: database/schema/sqlite-schema.sql
$ remige schema:dump --prune
Schema saved: database/schema/sqlite-schema.sql
Deleted: 2026_12_10_090000_create_users_table
Deleted: 2026_12_11_090000_add_email_to_users_table
```

### `schema:import`

```text
remige schema:import [--table TABLE ...] [--name NAME] [--path FOLDER]
remige schema:import --file FILE [--dialect DATABASE] [--table TABLE ...] [--name NAME] [--path FOLDER]
```

| Opzione | Cosa fa |
|---|---|
| (nessuna) | scrive una migrazione con **tutte** le tabelle del database, e la registra come già eseguita (le tabelle ci sono già) |
| `--table TABLE` | solo questa tabella; si ripete: `--table users --table posts` |
| `--file FILE` | legge le tabelle da un file SQL in `IMPORTS_PATH` invece che dal database; la migrazione **non** è registrata, `migrate` la eseguirà |
| `--dialect DATABASE` | con `--file`: per quale database è scritto il file (default: la sua intestazione, o il database collegato) |
| `--name NAME` | il nome della migrazione (default `import_schema`) |
| `--path FOLDER` | dove scriverla |

`--dialect` senza `--file` è rifiutato (`Error: --dialect only works with --file.`); un `--file` che non
esiste si ferma con `Error: The file '...' doesn't exist.`

```text
$ remige schema:import
Created: database/migrations/2026_12_11_120000_import_schema.py (tables: posts, users)
Recorded as already run: the tables are already there.
$ remige schema:import --table users --name create_users_table
Created: database/migrations/2026_12_11_120100_create_users_table.py (tables: users)
Recorded as already run: the tables are already there.
$ remige schema:import --file legacy.sql --dialect postgresql --name import_legacy
Created: database/migrations/2026_12_11_120200_import_legacy.py (tables: customers, orders)
$ remige schema:import --file legacy.sql --table customers
Created: database/migrations/2026_12_11_120300_import_schema.py (tables: customers)
```

### `make:seeder`

```text
remige make:seeder NAME [--from-table TABLE ...] [--path FOLDER]
```

| Argomento / opzione | Cosa fa |
|---|---|
| `NAME` | obbligatorio: il nome della classe, es. `UsersSeeder` (il file sarà `users_seeder.py`) |
| `--from-table TABLE` | il seeder contiene già le righe di questa tabella; si ripete per più tabelle, nell'ordine delle chiavi esterne |
| `--path FOLDER` | scrive in un'altra cartella invece di `SEEDERS_PATH` |

```text
$ remige make:seeder UsersSeeder
Created: database/seeders/users_seeder.py
$ remige make:seeder CountriesSeeder --from-table countries
Created: database/seeders/countries_seeder.py
$ remige make:seeder CatalogSeeder --from-table categories --from-table products
Created: database/seeders/catalog_seeder.py
$ remige make:seeder DemoSeeder --path tests/seeders
Created: tests/seeders/demo_seeder.py
```

### `db:seed`

```text
remige db:seed [--class CLASS] [--force] [--path FOLDER]
```

| Opzione | Cosa fa |
|---|---|
| (nessuna) | esegue `DatabaseSeeder`, in una transazione |
| `--class CLASS` | esegue un altro seeder, es. `--class UsersSeeder` |
| `--force` | in produzione, non chiede conferma |
| `--path FOLDER` | cerca i seeder in un'altra cartella |

```text
$ remige db:seed
Seeded: DatabaseSeeder
$ remige db:seed --class CountriesSeeder
Seeded: CountriesSeeder
$ remige db:seed --class DemoSeeder --path tests/seeders
$ APP_ENV=production remige db:seed --class CountriesSeeder --force
```

### `db:export`

```text
remige db:export [FILE | -] [--overwrite] [--dialect DATABASE] [--table TABLE ...] [--schema-only | --data-only]
remige db:export [FOLDER] --per-table [--dialect DATABASE] [--table TABLE ...] [--schema-only | --data-only]
```

| Argomento / opzione | Cosa fa |
|---|---|
| (nessun `FILE`) | scrive `database/exports/export_<data>_<ora>.sql` |
| `FILE` | scrive `EXPORTS_PATH/FILE` (o il percorso com'è, con `./`, `../` o assoluto), leggibile solo da te. Un file che esiste già non viene sostituito |
| `--overwrite` | sostituisce `FILE` se esiste già |
| `-` | stampa l'SQL sullo schermo, per una pipe |
| `--per-table` | un file per tabella in una cartella (`FILE` è la cartella; senza, `export_<data>_<ora>/`): `001_teams.sql`, `002_users.sql`, ..., in ordine di chiavi esterne. La cartella non deve esistere |
| `--dialect DATABASE` | l'SQL per un altro database (default: questo) |
| `--table TABLE` | solo questa tabella; si ripete |
| `--schema-only` | solo `CREATE TABLE` e indici, senza righe |
| `--data-only` | solo le righe, per un database già migrato |

Combinazioni rifiutate: `--schema-only` con `--data-only` (codice `2`), `--per-table` con
`-` (`Error: --per-table writes a folder, so it can't be used with - (the screen).`),
`--per-table` con `--overwrite`
(`Error: --overwrite replaces a file; --per-table never replaces a folder: choose another name.`).

| Comando | Risultato |
|---|---|
| `remige db:export` | tutto, `database/exports/export_2026-12-11_093000.sql` |
| `remige db:export backup.sql` | tutto, `database/exports/backup.sql` |
| `remige db:export backup.sql --overwrite` | tutto, sostituendo `database/exports/backup.sql` |
| `remige db:export ./backup.sql` | tutto, `./backup.sql` |
| `remige db:export -` | tutto, sullo schermo |
| `remige db:export - --schema-only \| less` | lo schema, da sfogliare |
| `remige db:export prod.sql --dialect postgresql` | tutto, scritto per PostgreSQL |
| `remige db:export countries.sql --table countries --data-only` | le righe di una tabella |
| `remige db:export --table users --table posts` | due tabelle, schema e righe |
| `remige db:export schema.sql --schema-only --dialect sqlite` | solo lo schema, per SQLite |
| `remige db:export --per-table` | `database/exports/export_<data>_<ora>/001_....sql` |
| `remige db:export backup --per-table --data-only` | `database/exports/backup/001_....sql`, solo righe |
| `remige db:export pg --per-table --dialect postgresql` | una cartella per PostgreSQL (con `NNN_foreign_keys.sql` alla fine) |

```text
$ remige db:export backup.sql
Exported: database/exports/backup.sql
$ remige db:export backup --per-table
Exported: database/exports/backup (3 files)
$ ls database/exports/backup
001_teams.sql  002_users.sql  003_posts.sql
```

### `db:import`

```text
remige db:import [FILE.sql | FOLDER] [--dialect DATABASE] [--force]
```

| Argomento / opzione | Cosa fa |
|---|---|
| (nessun argomento) | esegue tutti i `.sql` di `database/imports`, in ordine alfabetico (le sottocartelle no) |
| `FOLDER` | tutti i `.sql` di quella cartella di `IMPORTS_PATH`, in ordine alfabetico |
| `FILE.sql` | un file solo; deve avere l'estensione `.sql` |
| `--dialect DATABASE` | per quale database sono scritti i file (default: la loro intestazione; senza, si eseguono così come sono) |
| `--force` | in produzione, non chiede conferma |

Tutti i file vanno in **una** transazione: se uno fallisce non resta nulla, e l'errore dice
quale file e quale istruzione. Un file che non esiste, o che non finisce con `.sql`, si
ferma prima di toccare il database.

| Comando | Esegue |
|---|---|
| `remige db:import` | `database/imports/*.sql` |
| `remige db:import catalog` | `database/imports/catalog/*.sql` |
| `remige db:import customers.sql` | `database/imports/customers.sql` |
| `remige db:import ./database/exports/backup` | la cartella scritta da `db:export backup --per-table` (su un database vuoto: l'export completo crea le tabelle) |
| `remige db:import ./dump.sql --dialect postgresql` | `./dump.sql`, scritto per PostgreSQL |
| `remige db:import legacy.sql --force` | in produzione, senza domanda |
| `remige db:import notes.txt` | niente: `Error: 'database/imports/notes.txt' isn't a .sql file.` |

```text
$ remige db:import
Imported: database/imports (2 files, 14 statements)
$ remige db:import customers.sql
Imported: database/imports/customers.sql (6 statements)
```

### Opzioni globali

| Opzione | Cosa fa |
|---|---|
| `-h`, `--help` | l'aiuto di `remige`, o di un comando (`remige migrate --help`) |
| `-V`, `--version` | la versione di Remige |
| `--app MODULE:VARIABLE` | l'applicazione da usare, prima del comando |

```text
$ remige --app my_project.app:app migrate:status
$ REMIGE_APP=my_project.app:app remige db:seed
```
