# CLI a classi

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

```python
import argparse
from remige import Command

class ReportUtentiCommand(Command):
    name = "report:utenti"
    help = "Mostra quanti utenti si sono registrati negli ultimi giorni"

    def __init__(self, utenti: UtenteRepository) -> None:
        self.utenti = utenti

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--giorni", type=int, default=7, help="quanti giorni considerare")

    def handle(self, args: argparse.Namespace) -> int:
        print(f"Nuovi utenti: {self.utenti.registrati_negli_ultimi(args.giorni)}")
        return 0
```

- `name`: il nome con cui si invoca il comando;
- `help`: la descrizione mostrata da `--help`;
- `configure()`: argomenti e opzioni, con l'`ArgumentParser` standard;
- `handle()`: il lavoro vero. Può essere anche `async def`.

## Registrarlo

Nel `boot()` di un provider, quello della tua applicazione:

```python
# providers/app_provider.py
from remige import ServiceProvider

class AppProvider(ServiceProvider):
    def boot(self) -> None:
        self.app.console.add(ReportUtentiCommand, ImportaCsvCommand)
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
$ remige report:utenti --help    # argomenti e opzioni di un comando
$ remige --version               # la versione di Remige (anche -V)
$ remige report:utenti --giorni 30
Nuovi utenti: 42
```

`remige --help` mostra uso, opzioni e comandi, raggruppati per prefisso (`db:`, `make:`,
`migrate`, ..., e i tuoi, es. `report:`). Qui l'applicazione ha il modulo database attivo:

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
  report:utenti       Mostra quanti utenti si sono registrati negli ultimi giorni

Aiuto su un comando: remige <comando> --help
```

L'aiuto di un comando elenca i suoi argomenti e opzioni, con il testo di `help=` di
`add_argument` (dagli anche un `metavar` leggibile, es. `metavar="GIORNI"`):

```text
$ remige report:utenti --help
uso: remige report:utenti [-h] [--giorni GIORNI]

Mostra quanti utenti si sono registrati negli ultimi giorni

opzioni:
  -h, --help       mostra questo aiuto ed esce
  --giorni GIORNI  quanti giorni considerare
```

Un comando scritto male riceve un suggerimento:

```text
$ remige migrat
Comando 'migrat' sconosciuto.
Forse cercavi: migrate, migrate:reset, migrate:fresh
I comandi disponibili: remige --help
```

I comandi senza prefisso (es. `serve`) finiscono nel gruppo `generali`; dare un prefisso ai
tuoi (`report:utenti`, `report:vendite`) li tiene insieme nell'elenco.

`remige` trova da solo `bootstrap/app.py`. Cerca la variabile `app`, in ordine:

1. dove indicato con `remige --app modulo:variabile ...`;
2. nella variabile d'ambiente `REMIGE_APP` (stesso formato), es. `REMIGE_APP=mio_progetto.app:app`;
3. in `bootstrap/app.py`, `app.py` o `main.py` della cartella corrente.

**Se non la trova, non ne inventa una.** In una cartella che non è un progetto (o che non ha
nessuno di quei file) funzionano solo `remige new`, `remige --help` e `remige --version`:
l'aiuto mostra soltanto `new`. Ogni altro comando si ferma, senza toccare niente:

```text
$ remige migrate
Errore: Nessuna applicazione trovata in questa cartella (cercate: bootstrap/app.py, app.py, main.py, con una variabile `app`).
Crea un progetto con `remige new`, o indica la tua applicazione con `remige --app modulo:app`.
```

Così `remige migrate` lanciato nella cartella sbagliata non tocca mai un database per errore,
neanche se lì c'è un `.env` con un `DATABASE_URL`.

Se `remige` non è nel `PATH` (es. un virtualenv non attivato), `python -m remige ...` è la
stessa cosa.

Se un comando fallisce, `remige` lo scrive nel log ed esce con codice `1`:

```text
$ remige migrate
2026-12-15 10:12:40,551 ERROR    remige: Comando migrate fallito: La migrazione '2026_03_01_000000_add_phone_to_users_table' (up) è fallita: ...
```

Un errore di Remige ha un messaggio che dice cosa fare, senza traceback; ogni altro errore ha
anche il traceback. Se il log va in un file e non sul terminale
([`LOG_CHANNELS`](../digging-deeper/logging.md#dove-va-il-log-i-canali)), il terminale dice dove
guardare (`Comando fallito: i dettagli sono nel log (storage/logs/app-2026-12-15.log).`). Gli errori che arrivano
prima che l'applicazione esista, come quello qui sopra, restano `Errore: ...` sullo standard
error. Tutti i casi sono in [Log](../digging-deeper/logging.md#errori-che-nessuno-gestisce).

**Alla fine di ogni comando**, anche dopo un errore o un Ctrl+C, `remige` chiude i servizi
dell'applicazione con `app.shutdown()`: il pool di connessioni del database, la connessione SMTP
tenuta aperta da [`MAIL_KEEPALIVE`](../digging-deeper/mail.md#riusare-la-connessione-mail_keepalive),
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
provider dell'applicazione (vedi [Attivare i moduli](../digging-deeper/modules.md#attivare-i-moduli)).
In tutto sono 33. Le guide spiegano
il perché; qui c'è il riferimento completo: ogni argomento, ogni opzione, le combinazioni
ammesse e quelle rifiutate.

| Gruppo | Comandi | Guida |
|---|---|---|
| migrazioni | `make:migration`, `migrate`, `migrate:status`, `migrate:rollback`, `migrate:reset`, `migrate:refresh`, `migrate:fresh` | [Migrazioni](../database/migrations.md) |
| schema | `schema:dump`, `schema:import` | [Migrazioni §7-8](../database/migrations.md#7-lo-schema-in-un-file-schemadump), [Import ed export §5](../database/import-export.md#5-schemaimport-dallsql-alle-migrazioni) |
| seeder | `make:seeder`, `db:seed` | [Seeder](../database/seeding.md) |
| import ed export | `db:export`, `db:import` | [Import ed export](../database/import-export.md) |
| cache | `cache:table`, `cache:clear`, `cache:prune` | [Cache](../digging-deeper/cache.md#comandi) |
| eventi | `event:list`, `make:event`, `make:listener` | [Eventi](../digging-deeper/events.md#comandi) |
| code | `queue:work`, `queue:table`, `queue:failed`, `queue:retry`, `queue:forget`, `queue:flush`, `make:job` | [Code e job](../digging-deeper/queues.md#comandi) |
| scheduler | `schedule:run`, `schedule:work`, `schedule:list`, `schedule:table`, `schedule:prune` | [Attività pianificate](../digging-deeper/scheduling.md#comandi) |
| sicurezza | `key:generate` | [Password, firme e cifratura](../digging-deeper/security.md#3-la-chiave-segreta-app_key) |
| salute | `health` | [Salute dell'applicazione](../digging-deeper/health.md#3-il-comando-remige-health) |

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
$ remige db:import ../altro/dati.sql     # ../altro/dati.sql
```

**`--dialect`** è il database per cui è (o deve essere) scritto l'SQL: `sqlite`,
`postgresql` (o `postgres`), o uno che hai [aggiunto tu](../database/new-database.md). Un nome
sconosciuto si ferma subito, prima di scrivere qualcosa.

**Produzione e `--force`.** Con `APP_ENV=production` i comandi che modificano il database
chiedono conferma (`[s/N]`). Senza un terminale (un deploy automatico) non possono chiedere:
rifiutano, e serve `--force`. Fuori dalla produzione `--force` non cambia nulla.

| Chiede conferma (ha `--force`) | Non chiede mai |
|---|---|
| `migrate`, `migrate:rollback`, `migrate:reset`, `migrate:refresh`, `migrate:fresh`, `db:seed`, `db:import` | `make:migration`, `make:seeder`, `migrate:status`, `schema:dump`, `schema:import`, `db:export`, e `--pretend` |

```text
$ APP_ENV=production remige migrate
Siamo in produzione (APP_ENV=production). Procedere? [s/N] n
Comando annullato.
$ APP_ENV=production remige migrate --force        # nel deploy
Eseguita: 2026_12_10_090000_create_users_table
```

Il codice di uscita è `0` se il comando è riuscito, `1` se si è fermato (conferma negata,
file mancante, opzioni incompatibili tra loro), `2` se gli argomenti non sono validi.

### `make:migration`

```text
remige make:migration NOME [--path CARTELLA]
```

| Argomento / opzione | Cosa fa |
|---|---|
| `NOME` | obbligatorio: cosa fa la migrazione, in `snake_case`. `create_<tabella>_table` crea uno scheletro con `create()`, gli altri con `table()` |
| `--path CARTELLA` | scrive in un'altra cartella invece di `MIGRATIONS_PATH` |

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

| Opzione | Cosa fa |
|---|---|
| (nessuna) | esegue le migrazioni in sospeso, tutte in un batch. Se il database è vuoto e c'è uno schema salvato (`schema:dump`), lo carica prima |
| `--step` | un batch per ogni migrazione: `migrate:rollback` poi le annulla una alla volta |
| `--seed` | dopo le migrazioni esegue `DatabaseSeeder` |
| `--force` | in produzione, non chiede conferma |
| `--pretend` | mostra l'SQL delle migrazioni in sospeso, senza eseguirlo (non chiede conferma) |
| `--output FILE` | con `--pretend`: scrive l'SQL in `EXPORTS_PATH/FILE`, pronto da eseguire, con la tabella `migrations` |
| `--dialect DATABASE` | con `--pretend`: l'SQL per un altro database, **da zero** (tutte le migrazioni, non solo quelle in sospeso) |
| `--path CARTELLA` | le migrazioni di un'altra cartella |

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
| `remige migrate --output x.sql` / `--dialect ...` senza `--pretend` | rifiutato: `--output e --dialect vanno con --pretend.` |

`--step` e `--seed` con `--pretend` non hanno effetto: `--pretend` non esegue nulla.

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

Una riga per migrazione: il batch in cui è stata eseguita, o `in sospeso`.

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

| Opzione | Cosa fa |
|---|---|
| (nessuna) | annulla l'ultimo batch (con `down()`, dall'ultima alla prima) |
| `--step N` | annulla le ultime `N` migrazioni, di qualunque batch |
| `--pretend` | mostra l'SQL di `down()`, senza eseguirlo |
| `--output FILE` | con `--pretend`: lo scrive in `EXPORTS_PATH/FILE` |
| `--force` | in produzione, non chiede conferma |
| `--path CARTELLA` | le migrazioni di un'altra cartella |

`--output` senza `--pretend` è rifiutato (`--output va con --pretend.`). Il rollback non ha
`--dialect`: l'SQL di `down()` è sempre per il database collegato.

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

Annulla **tutte** le migrazioni eseguite, con `down()`, dall'ultima alla prima.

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
remige migrate:fresh [--seed] [--force] [--path CARTELLA]
```

Elimina **tutte le tabelle** (senza `down()`: anche quelle create a mano) e riesegue le
migrazioni. È il modo più veloce per ripartire da zero in sviluppo; in produzione serve
conferma.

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

| Opzione | Cosa fa |
|---|---|
| (nessuna) | salva lo schema e l'elenco delle migrazioni eseguite in `database/schema/<database>-schema.sql` |
| `--prune` | poi cancella i file delle migrazioni ora contenute nello schema |
| `--path CARTELLA` | la cartella delle migrazioni da registrare (e da cancellare con `--prune`) |

Su PostgreSQL usa `pg_dump`, che deve essere installato. Un `migrate` su un database vuoto
carica prima lo schema e poi esegue solo le migrazioni più nuove.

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

| Opzione | Cosa fa |
|---|---|
| (nessuna) | scrive una migrazione con **tutte** le tabelle del database, e la registra come già eseguita (le tabelle ci sono già) |
| `--table TABELLA` | solo questa tabella; si ripete: `--table users --table posts` |
| `--file FILE` | legge le tabelle da un file SQL in `IMPORTS_PATH` invece che dal database; la migrazione **non** è registrata, `migrate` la eseguirà |
| `--dialect DATABASE` | con `--file`: per quale database è scritto il file (default: la sua intestazione, o il database collegato) |
| `--name NOME` | il nome della migrazione (default `import_schema`) |
| `--path CARTELLA` | dove scriverla |

`--dialect` senza `--file` è rifiutato (`--dialect va con --file.`); un `--file` che non
esiste si ferma con `Il file '...' non esiste.`

```text
$ remige schema:import
Creata: database/migrations/2026_12_11_120000_import_schema.py (tabelle: posts, users)
Registrata come già eseguita: le tabelle ci sono già.
$ remige schema:import --table users --name create_users_table
Creata: database/migrations/2026_12_11_120100_create_users_table.py (tabelle: users)
Registrata come già eseguita: le tabelle ci sono già.
$ remige schema:import --file legacy.sql --dialect postgresql --name import_legacy
Creata: database/migrations/2026_12_11_120200_import_legacy.py (tabelle: clienti, ordini)
$ remige schema:import --file legacy.sql --table clienti
Creata: database/migrations/2026_12_11_120300_import_schema.py (tabelle: clienti)
```

### `make:seeder`

```text
remige make:seeder NOME [--from-table TABELLA ...] [--path CARTELLA]
```

| Argomento / opzione | Cosa fa |
|---|---|
| `NOME` | obbligatorio: il nome della classe, es. `UtentiSeeder` (il file sarà `utenti_seeder.py`) |
| `--from-table TABELLA` | il seeder contiene già le righe di questa tabella; si ripete per più tabelle, nell'ordine delle chiavi esterne |
| `--path CARTELLA` | scrive in un'altra cartella invece di `SEEDERS_PATH` |

```text
$ remige make:seeder UtentiSeeder
Creato: database/seeders/utenti_seeder.py
$ remige make:seeder StatiSeeder --from-table stati
Creato: database/seeders/stati_seeder.py
$ remige make:seeder CatalogoSeeder --from-table categorie --from-table prodotti
Creato: database/seeders/catalogo_seeder.py
$ remige make:seeder DemoSeeder --path tests/seeders
Creato: tests/seeders/demo_seeder.py
```

### `db:seed`

```text
remige db:seed [--class CLASSE] [--force] [--path CARTELLA]
```

| Opzione | Cosa fa |
|---|---|
| (nessuna) | esegue `DatabaseSeeder`, in una transazione |
| `--class CLASSE` | esegue un altro seeder, es. `--class UtentiSeeder` |
| `--force` | in produzione, non chiede conferma |
| `--path CARTELLA` | cerca i seeder in un'altra cartella |

```text
$ remige db:seed
Seeder eseguito: DatabaseSeeder
$ remige db:seed --class StatiSeeder
Seeder eseguito: StatiSeeder
$ remige db:seed --class DemoSeeder --path tests/seeders
$ APP_ENV=production remige db:seed --class StatiSeeder --force
```

### `db:export`

```text
remige db:export [FILE | -] [--dialect DATABASE] [--table TABELLA ...] [--schema-only | --data-only]
remige db:export [CARTELLA] --per-table [--dialect DATABASE] [--table TABELLA ...] [--schema-only | --data-only]
```

| Argomento / opzione | Cosa fa |
|---|---|
| (nessun `FILE`) | scrive `database/exports/export_<data>_<ora>.sql` |
| `FILE` | scrive `EXPORTS_PATH/FILE` (o il percorso com'è, con `./`, `../` o assoluto) |
| `-` | stampa l'SQL sullo schermo, per una pipe |
| `--per-table` | un file per tabella in una cartella (`FILE` è la cartella; senza, `export_<data>_<ora>/`): `001_teams.sql`, `002_users.sql`, ..., in ordine di chiavi esterne. La cartella non deve esistere |
| `--dialect DATABASE` | l'SQL per un altro database (default: questo) |
| `--table TABELLA` | solo questa tabella; si ripete |
| `--schema-only` | solo `CREATE TABLE` e indici, senza righe |
| `--data-only` | solo le righe, per un database già migrato |

Combinazioni rifiutate: `--schema-only` con `--data-only` (codice `2`), `--per-table` con
`-` (`--per-table scrive una cartella: non va con - (lo schermo).`).

| Comando | Risultato |
|---|---|
| `remige db:export` | tutto, `database/exports/export_2026-12-11_093000.sql` |
| `remige db:export backup.sql` | tutto, `database/exports/backup.sql` |
| `remige db:export ./backup.sql` | tutto, `./backup.sql` |
| `remige db:export -` | tutto, sullo schermo |
| `remige db:export - --schema-only \| less` | lo schema, da sfogliare |
| `remige db:export prod.sql --dialect postgresql` | tutto, scritto per PostgreSQL |
| `remige db:export stati.sql --table stati --data-only` | le righe di una tabella |
| `remige db:export --table users --table posts` | due tabelle, schema e righe |
| `remige db:export schema.sql --schema-only --dialect sqlite` | solo lo schema, per SQLite |
| `remige db:export --per-table` | `database/exports/export_<data>_<ora>/001_....sql` |
| `remige db:export backup --per-table --data-only` | `database/exports/backup/001_....sql`, solo righe |
| `remige db:export pg --per-table --dialect postgresql` | una cartella per PostgreSQL (con `NNN_foreign_keys.sql` alla fine) |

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

| Argomento / opzione | Cosa fa |
|---|---|
| (nessun argomento) | esegue tutti i `.sql` di `database/imports`, in ordine alfabetico (le sottocartelle no) |
| `CARTELLA` | tutti i `.sql` di quella cartella di `IMPORTS_PATH`, in ordine alfabetico |
| `FILE.sql` | un file solo; deve avere l'estensione `.sql` |
| `--dialect DATABASE` | per quale database sono scritti i file (default: la loro intestazione; senza, si eseguono così come sono) |
| `--force` | in produzione, non chiede conferma |

Tutti i file vanno in **una** transazione: se uno fallisce non resta nulla, e l'errore dice
quale file e quale istruzione. Un file che non esiste, o che non finisce con `.sql`, si
ferma prima di toccare il database.

| Comando | Esegue |
|---|---|
| `remige db:import` | `database/imports/*.sql` |
| `remige db:import catalogo` | `database/imports/catalogo/*.sql` |
| `remige db:import clienti.sql` | `database/imports/clienti.sql` |
| `remige db:import ./database/exports/backup` | la cartella scritta da `db:export backup --per-table` (su un database vuoto: l'export completo crea le tabelle) |
| `remige db:import ./dump.sql --dialect postgresql` | `./dump.sql`, scritto per PostgreSQL |
| `remige db:import legacy.sql --force` | in produzione, senza domanda |
| `remige db:import note.txt` | niente: `'database/imports/note.txt' non è un file .sql.` |

```text
$ remige db:import
Importato: database/imports (2 file, 14 istruzioni)
$ remige db:import clienti.sql
Importato: database/imports/clienti.sql (6 istruzioni)
```

### Opzioni globali

| Opzione | Cosa fa |
|---|---|
| `-h`, `--help` | l'aiuto di `remige`, o di un comando (`remige migrate --help`) |
| `-V`, `--version` | la versione di Remige |
| `--app MODULO:VARIABILE` | l'applicazione da usare, prima del comando |

```text
$ remige --app mio_progetto.app:app migrate:status
$ REMIGE_APP=mio_progetto.app:app remige db:seed
```
