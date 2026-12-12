# Logging

The log module configures the Python standard library's `logging` from the settings, and makes
it available in the constructor like any other service.

```python
import logging


class Orders:
    def __init__(self, log: logging.Logger) -> None:
        self.log = log

    def confirm(self, order_id: int) -> None:
        self.log.info("Order %d confirmed", order_id)
```

| Ask for | Scope | Provider |
|---|---|---|
| `logging.Logger` | `app_singleton` | `LogProvider` |

It is a real `logging.Logger`: `debug`, `info`, `warning`, `error`, `exception`, with the `%s`
and `%d` placeholders (better than f-strings: the text is built only if the line is actually
written).

```text
2026-12-11 09:15:02,114 INFO     shop: Order 42 confirmed
```

## Enabling it

The module is **off** until you add `LogProvider` to the application's providers. In a project
created with `remige new` the list is `ENABLED_PROVIDERS`, in `bootstrap/app.py`:

```python title="bootstrap/app.py"
from providers.app_provider import AppProvider
from remige import Application, LogProvider

ENABLED_PROVIDERS = [
    LogProvider,
    AppProvider,
]

app = Application(providers=ENABLED_PROVIDERS)
```

With `LogProvider` you can ask for `logging.Logger`: the application logger, configured by
`LOG_*` (a wrong `LOG_LEVEL` stops startup). Without it, a service asking for `logging.Logger`
stops with a message saying to add `LogProvider`; a parameter with a default
(`log: logging.Logger | None = None`) keeps its default instead.

## Settings

| Setting | Default | What it does |
|---|---|---|
| `LOG_NAME` | `APP_NAME`, or `app` | the logger's name |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` |
| `LOG_FILE` | none | the file; without it, writes to standard error |
| `LOG_FORMAT` | `%(asctime)s %(levelname)-8s %(name)s: %(message)s` | the [`logging` format](https://docs.python.org/3/library/logging.html#logrecord-attributes) |

A wrong `LOG_LEVEL` stops startup:
`LOG_LEVEL 'VERBOSE' non valido. Ammessi: DEBUG, INFO, WARNING, ERROR, CRITICAL.`

=== "Development"

    ```ini title=".env"
    LOG_LEVEL=DEBUG
    ```

=== "Production"

    ```ini
    LOG_LEVEL=WARNING
    LOG_FILE=/var/log/shop/app.log
    ```

=== "JSON-like format"

    ```ini
    LOG_FORMAT={"time": "%(asctime)s", "level": "%(levelname)s", "message": "%(message)s"}
    ```

## Who else writes to the log

- `LogTransport` (with `MAIL_DRIVER=log`) writes emails to the application log, and the `Mailer`
  reports there the recipients refused by the server.
- Errors when closing resources at the end of a scope go to the `remige` logger.

## Errors with the traceback

Inside an `except`, `log.exception(...)` adds the traceback:

```python
try:
    self.payments.charge(customer, amount)
except PaymentDeclined:
    self.log.exception("Payment declined for %s", customer)
    raise
```

## In tests

Remige's logger does not pass lines on to the root logger (`propagate=False`), so pytest's
`caplog` does not see them. In tests replace it with a normal logger, which `caplog` captures:

```python
import logging

import pytest


def test_confirm_writes_to_the_log(app: Application, caplog: pytest.LogCaptureFixture) -> None:
    with (
        app.override(logging.Logger, logging.getLogger("test")),
        caplog.at_level("INFO", logger="test"),
        app.scope(),
    ):
        app.resolve(Orders).confirm(42)
    assert "Order 42 confirmed" in caplog.text
```
