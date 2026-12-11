# Installazione

## Requisiti

- **Python 3.12** o più recente (Remige è provato fino alla 3.15).
- Nient'altro: senza extra, Remige usa solo la libreria standard.

## Installare Remige

=== "pip"

    ```bash
    pip install remige
    ```

=== "uv"

    ```bash
    uv add remige
    ```

=== "Poetry"

    ```bash
    poetry add remige
    ```

!!! note "Versioni alfa"

    Remige è in versione alfa (`0.1.0aN`): l'API può ancora cambiare tra una versione e
    l'altra. Le novità di ogni versione sono nelle [Novità](../prologue/changelog.md).

### Con PostgreSQL

SQLite è incluso in Python. Per PostgreSQL serve il driver psycopg 3, che si installa con
l'extra `postgres` (comprende anche il pool di connessioni):

```bash
pip install "remige[postgres]"
```

Per altri database (MySQL, SQL Server, ...) si registra il driver del database: vedi
[Connessioni e query](../database/getting-started.md#altri-database).

### Dai sorgenti

Per provare l'ultima versione, o per contribuire:

```bash
git clone https://github.com/Alessio-Siciliano/remige.git
cd remige
pip install -e ".[dev]"     # con gli strumenti di sviluppo: pytest, ruff, mypy
```

## Verificare l'installazione

L'installazione aggiunge il comando `remige`:

```text
$ remige --version
Remige 0.1.0a4
$ remige --help
uso: remige <comando> [argomenti] [opzioni]
...
```

Se `remige` non è nel `PATH` (per esempio in un virtualenv non attivato), `python -m remige`
fa la stessa cosa.

## Cosa installa, e cosa no

| Pacchetto | Cosa aggiunge |
|---|---|
| `remige` | container, scope, provider, CLI, moduli inclusi (database SQLite, mail, storage, zip, cache, log), middleware ASGI |
| `remige[postgres]` | `psycopg[binary,pool]`: PostgreSQL, sincrono e asincrono, con il pool |

Remige non installa un framework web: il middleware ASGI funziona con quello che usi già
(FastAPI, Starlette, Litestar, ...). Vedi [Integrazione web](../basics/web.md).

## E adesso?

<div class="grid cards" markdown>

-   :material-rocket-launch-outline: **[Il primo progetto](first-project.md)**

    Un'applicazione completa in un file, spiegata riga per riga.

-   :material-cog-outline: **[Configurazione](configuration.md)**

    Il file `.env` e tutte le impostazioni.

-   :material-folder-outline: **[Struttura del progetto](structure.md)**

    Dove mettere servizi, provider, migrazioni e comandi.

</div>
