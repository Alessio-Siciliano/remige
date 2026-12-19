---
title: "Struttura del progetto"
---

Remige non impone cartelle: l'unica che cerca da sola è `bootstrap/app.py` (per il comando
`remige`), e i moduli inclusi usano dei default per migrazioni, seeder e storage. Questa è la
struttura consigliata, che segue quei default.

`remige new` crea la parte essenziale (`app/`, `bootstrap/app.py`, `providers/`, `tests/`,
`.env`, ...): vedi [Creare un progetto](installation.md#creare-un-progetto-remige-new). Il resto
nasce quando serve.

```text
my_project/
├── app/
│   ├── commands/            # i comandi remige del progetto (sottoclassi di Command)
│   ├── events/              # gli eventi (remige make:event)
│   ├── listeners/           # i listener (remige make:listener)
│   ├── jobs/                # i job della coda (remige make:job)
│   ├── services/            # la logica: classi con le dipendenze nel costruttore
│   ├── repositories/        # l'accesso ai dati
│   └── models/              # modelli e DTO
├── bootstrap/
│   └── app.py               # crea l'Application con i suoi provider
├── database/
│   ├── migrations/          # remige make:migration, remige migrate
│   ├── seeders/             # remige make:seeder, remige db:seed
│   ├── schema/              # remige schema:dump (facoltativa)
│   ├── imports/             # file SQL da caricare (remige db:import)
│   └── exports/             # file SQL generati (remige db:export), fuori da git
├── providers/               # i ServiceProvider: registrano servizi e comandi
├── storage/                 # i file dell'applicazione (STORAGE_ROOT)
├── stubs/                   # i tuoi modelli per i comandi make:* (facoltativa)
├── tests/
├── .env                     # le impostazioni, fuori da git
├── .env.example             # le chiavi di .env, con valori finti, in git
└── main.py                  # l'avvio web o del worker
```

## Le cartelle, una per una

### `app/`

Il codice dell'applicazione. Remige non la legge: la dividi come preferisci. La divisione
proposta tiene separati i **ruoli**:

- `services/` contiene la logica ("registra un utente", "chiudi il mese"), con
  [`@transactional`](../database/transactions.md) dove serve;
- `repositories/` contiene solo le query;
- `commands/` contiene i [comandi](../basics/console.md), che chiedono i servizi nel
  costruttore e non hanno logica loro;
- `events/` e `listeners/` contengono gli [eventi](../digging-deeper/events.md) e chi reagisce,
  `jobs/` i [job della coda](../digging-deeper/queues.md). Il worker li importa per nome, quindi
  devono stare in moduli (non in `__main__`).

### `bootstrap/app.py`

Il punto in cui nasce l'applicazione. `remige` lo cerca da solo (vedi
[Comandi](../basics/console.md#eseguirlo-con-remige)):

```python title="bootstrap/app.py"
from providers.app_provider import AppProvider
from remige import Application, DatabaseProvider

ENABLED_PROVIDERS = [
    DatabaseProvider,  # i moduli che usi (qui solo il database)
    AppProvider,       # il tuo
]

app = Application(providers=ENABLED_PROVIDERS)
```

`ENABLED_PROVIDERS` è la lista dei moduli attivi: `remige new` la crea con il solo `AppProvider`
(più `DatabaseProvider` con `--sqlite` o `--postgres`), e ogni modulo si accende aggiungendo qui il suo
provider. Anche `tests/conftest.py` la importa, così i test hanno gli stessi moduli
dell'applicazione. Vedi [Attivare i moduli](../digging-deeper/modules.md#attivare-i-moduli).

Il server web e i worker importano la stessa `app`, così tutti usano la stessa configurazione.

### `providers/`

Un [service provider](../architecture/providers.md) per area dell'applicazione: cosa
registrare nel container e quali comandi aggiungere. In un progetto piccolo basta
`app_provider.py`.

### `database/`

Tutto quello che riguarda la struttura e i dati del database:

| Cartella | Impostazione | Guida |
|---|---|---|
| `migrations/` | `MIGRATIONS_PATH` | [Migrazioni](../database/migrations.md) |
| `seeders/` | `SEEDERS_PATH` | [Seeder](../database/seeding.md) |
| `schema/` | `SCHEMA_PATH` | [Migrazioni](../database/migrations.md#7-lo-schema-in-un-file-schemadump) |
| `imports/` e `exports/` | `IMPORTS_PATH`, `EXPORTS_PATH` | [Import ed export](../database/import-export.md) |

Le cartelle si creano da sole al primo uso. `database/exports/` contiene copie dei dati: tienila
fuori da git (`database/exports/` nel `.gitignore`).

### `storage/`

I file scritti dall'applicazione con lo [Storage](../digging-deeper/storage.md) (report,
caricamenti, zip). Come per gli export, di solito resta fuori da git.

### `stubs/`

Facoltativa: i tuoi modelli per i file generati da `make:migration` e `make:seeder`, con lo
stesso nome di quelli inclusi. Vedi [Com'è fatto](../database/internals.md#9-gli-stub-i-modelli-dei-file-generati).

## Un progetto piccolo

Per uno script o un servizio piccolo basta un file: `app.py` (o `main.py`) con la variabile
`app`, che `remige` trova lo stesso.

```text
service/
├── app.py
├── database/
│   └── migrations/
└── .env
```

E senza nemmeno quello: in una cartella con solo `.env` e `database/migrations/`,
`remige migrate` funziona già, con i moduli inclusi e le impostazioni di `.env`.
