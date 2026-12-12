# Log

Il modulo log configura il `logging` della libreria standard di Python dalle impostazioni, e lo
mette a disposizione nel costruttore come qualsiasi servizio.

```python
import logging


class Ordini:
    def __init__(self, log: logging.Logger) -> None:
        self.log = log

    def conferma(self, ordine_id: int) -> None:
        self.log.info("Ordine %d confermato", ordine_id)
```

| Chiedi | Scope | Provider |
|---|---|---|
| `logging.Logger` | `app_singleton` | `LogProvider` |

È un `logging.Logger` vero: `debug`, `info`, `warning`, `error`, `exception`, con i
segnaposto `%s` e `%d` (meglio delle f-string: il testo si compone solo se la riga viene
scritta).

```text
2026-12-11 09:15:02,114 INFO     negozio: Ordine 42 confermato
```

## Attivarlo

Il modulo è **spento** finché non aggiungi `LogProvider` ai provider dell'applicazione. In un
progetto creato con `remige new` la lista è `ENABLED_PROVIDERS`, in `bootstrap/app.py`:

```python title="bootstrap/app.py"
from providers.app_provider import AppProvider
from remige import Application, LogProvider

ENABLED_PROVIDERS = [
    LogProvider,
    AppProvider,
]

app = Application(providers=ENABLED_PROVIDERS)
```

Con `LogProvider` puoi chiedere `logging.Logger`: il logger dell'applicazione, configurato
da `LOG_*` (un `LOG_LEVEL` sbagliato ferma l'avvio). Senza, un servizio che chiede
`logging.Logger` si ferma con un messaggio che dice di aggiungere `LogProvider`; un parametro
con un default (`log: logging.Logger | None = None`) resta invece al default.

## Impostazioni

| Impostazione | Default | Cosa fa |
|---|---|---|
| `LOG_NAME` | `APP_NAME`, oppure `app` | il nome del logger |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` |
| `LOG_FILE` | nessuno | il file; senza, scrive sullo standard error |
| `LOG_FORMAT` | `%(asctime)s %(levelname)-8s %(name)s: %(message)s` | il [formato di `logging`](https://docs.python.org/3/library/logging.html#logrecord-attributes) |

Un `LOG_LEVEL` sbagliato ferma l'avvio:
`LOG_LEVEL 'VERBOSE' non valido. Ammessi: DEBUG, INFO, WARNING, ERROR, CRITICAL.`

=== "Sviluppo"

    ```ini title=".env"
    LOG_LEVEL=DEBUG
    ```

=== "Produzione"

    ```ini
    LOG_LEVEL=WARNING
    LOG_FILE=/var/log/negozio/app.log
    ```

=== "Formato JSON-like"

    ```ini
    LOG_FORMAT={"ora": "%(asctime)s", "livello": "%(levelname)s", "messaggio": "%(message)s"}
    ```

## Chi altro scrive nel log

- `LogTransport` (con `MAIL_DRIVER=log`) scrive le email nel log dell'applicazione, e il `Mailer` vi
  segnala i destinatari rifiutati dal server.
- Gli errori di chiusura delle risorse a fine scope vanno nel logger `remige`.

## Errori con il traceback

Dentro un `except`, `log.exception(...)` aggiunge il traceback:

```python
try:
    self.pagamenti.addebita(cliente, importo)
except PagamentoRifiutato:
    self.log.exception("Pagamento rifiutato per %s", cliente)
    raise
```

## Nei test

Il logger di Remige non passa le righe al logger radice (`propagate=False`), quindi `caplog` di
pytest non le vede. Nei test sostituiscilo con un logger normale, che `caplog` cattura:

```python
import logging

import pytest


def test_conferma_scrive_nel_log(app: Application, caplog: pytest.LogCaptureFixture) -> None:
    with (
        app.override(logging.Logger, logging.getLogger("test")),
        caplog.at_level("INFO", logger="test"),
        app.scope(),
    ):
        app.resolve(Ordini).conferma(42)
    assert "Ordine 42 confermato" in caplog.text
```
