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
from remige import DEFAULT_PROVIDERS, Application
from providers.app_provider import AppProvider

app = Application(providers=[*DEFAULT_PROVIDERS, AppProvider])
```

## Eseguirlo con `remige`

I comandi si lanciano sempre con `remige`. Dalla cartella del
progetto:

```text
$ remige --help                  # tutti i comandi: i tuoi e quelli inclusi
$ remige report:utenti --help    # argomenti e opzioni di un comando
$ remige report:utenti --giorni 30
Nuovi utenti: 42
```

`remige` trova da solo `bootstrap/app.py`. Cerca la variabile `app`, in ordine:

1. dove indicato con `remige --app modulo:variabile ...`;
2. nella variabile d'ambiente `REMIGE_APP` (stesso formato), es. `REMIGE_APP=mio_progetto.app:app`;
3. in `bootstrap/app.py`, `app.py` o `main.py` della cartella corrente;
4. se non c'è, usa un'applicazione con i moduli inclusi e le impostazioni di `.env`: bastano
   le migrazioni, ma non vedrai i tuoi comandi.

Se `remige` non è nel `PATH` (es. un virtualenv non attivato), `python -m remige ...` è la
stessa cosa.

Se un comando solleva un errore di Remige (es. configurazione mancante), `remige` stampa
`Errore: ...` ed esce con codice `1`, senza traceback.

## Codici di uscita

`remige` esce con questi codici, utili negli script e nei deploy:

- `0` — comando eseguito, `--help`, o nessun comando (stampa l'aiuto);
- `2` — comando inesistente o argomenti non validi (convenzione di `argparse`);
- il valore restituito da `handle()` se è un `int` (`None` vale `0`).

## Comandi inclusi

`DatabaseProvider` (e quindi `DEFAULT_PROVIDERS`) aggiunge:

- le migrazioni: `make:migration`, `migrate`, `migrate:status`, `migrate:rollback`,
  `migrate:reset`, `migrate:refresh`, `migrate:fresh`, `schema:dump`. Vedi
  [migrazioni.md](migrazioni.md);
- i seeder: `make:seeder`, `db:seed`. Vedi [seeder.md](seeder.md).

`remige --help` li elenca tutti, insieme ai tuoi. I nomi dei tuoi comandi non devono
coincidere con quelli inclusi.
