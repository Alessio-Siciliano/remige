# CLI a decoratori

Remige include una piccola CLI (`app.console`) per registrare comandi custom da terminale. Ogni
comando viene eseguito **dentro uno scope isolato**, quindi al suo interno la dependency injection
funziona esattamente come in una richiesta web.

## Registrare un comando

```python
from remige import Application, with_db

app = Application()
app.register("db", crea_connessione, scope="scoped")

@app.console.command("db:seed", help_text="Popola il database con i dati iniziali")
@with_db()
def seed(db=None):
    db.execute("INSERT INTO users(name) VALUES ('Admin')")
    print("Database popolato.")
```

## Entry point

```python
# manage.py
import sys
from bootstrap.app import app   # la tua Application già configurata

if __name__ == "__main__":
    sys.exit(app.console.run())
```

## Uso

```text
$ python manage.py --help
Comandi disponibili:

  db:seed  Popola il database con i dati iniziali

$ python manage.py db:seed
Database popolato.

$ python manage.py comando-inesistente
Comando 'comando-inesistente' non trovato.
```

## Argomenti

Gli argomenti dopo il nome del comando vengono passati come **posizionali** alla funzione:

```python
@app.console.command("saluta")
def saluta(nome):
    print(f"Ciao {nome}!")
```

```text
$ python manage.py saluta Alessio
Ciao Alessio!
```

## Codici di uscita

`console.run()` restituisce un *exit code*:

- `0` — comando eseguito (o `--help`);
- `1` — comando non trovato;
- se il comando restituisce un `int`, viene usato come exit code.

> **Roadmap.** Opzioni e flag tipizzati per comando (via `argparse`) sono previsti: vedi il
> [CHANGELOG](../CHANGELOG.md).
