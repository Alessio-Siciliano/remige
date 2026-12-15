# Logging

The log is **always on**: Remige configures the Python standard library's `logging` from the
settings, and you can ask for it in the constructor like any other service, without enabling
anything.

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
| `logging.Logger` | `app_singleton` | none: always on |

It is a real `logging.Logger`: `debug`, `info`, `warning`, `error`, `exception`, with the `%s`
and `%d` placeholders (better than f-strings: the text is built only if the line is actually
written).

```text
2026-12-11 09:15:02,114 INFO     shop: Order 42 confirmed
```

## Always on

When it's created, the `Application` connects two loggers to the standard output:

- **the application logger**, the one you get with `logging.Logger`, named after `APP_NAME`;
- **Remige's logger**, `remige`, with its children: `remige.mail`, `remige.queue`,
  `remige.schedule`.

So the lines of Remige show up too, with date, level and name, even in a project just created
with `remige new` or started with `uvicorn main:api`. The emails of `MAIL_DRIVER=log`, for
example, are written in the terminal:

```text
2026-12-15 10:00:00,001 INFO     shop: Email (non inviata, MAIL_DRIVER=log)
  Da:         noreply@shop.com
  A:          ada@example.com
  Oggetto:    Welcome!
```

`LogProvider` is no longer needed. A project that still lists it among its providers keeps
working: you can remove it whenever you like.

## Using your own logging

If you already configure Python's `logging` yourself, Remige steps aside: the lines, its own and
the application's, go to your configuration, **once**. It doesn't matter whether you configure
it before or after creating the `Application`:

```python
import logging

logging.basicConfig(level=logging.INFO, format="%(levelname)s [%(name)s] %(message)s")
```

```text
INFO [shop] Order 42 confirmed
```

The same happens with a `dictConfig` on the root logger, with a library that configures it for
you, and with pytest (see [In tests](#in-tests)).

To give the services a logger of your own instead, register it like any service:

```python
app.instance(logging.Logger, logging.getLogger("shop.orders"))
```

## Settings

| Setting | Default | What it does |
|---|---|---|
| `LOG_NAME` | `APP_NAME`, or `app` | the name of the application logger |
| `LOG_LEVEL` | `DEBUG`; `INFO` with `APP_ENV=production` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` |
| `LOG_FILE` | none | the file; without it, writes to standard output |
| `LOG_FORMAT` | `%(asctime)s %(levelname)-8s %(name)s: %(message)s` | the [`logging` format](https://docs.python.org/3/library/logging.html#logrecord-attributes) |

They apply to the application logger and to Remige's. A wrong `LOG_LEVEL` stops startup:
`LOG_LEVEL 'VERBOSE' non valido. Ammessi: DEBUG, INFO, WARNING, ERROR, CRITICAL.`

Without `LOG_LEVEL` the level follows `APP_ENV`; if you set `LOG_LEVEL`, it always wins:

| In `.env` | Level | What you see |
|---|---|---|
| no `LOG_LEVEL`, `APP_ENV=local`, `APP_ENV=testing` or no `APP_ENV` | `DEBUG` | everything, details included |
| no `LOG_LEVEL`, `APP_ENV=production` | `INFO` | the events and the problems, without the details |
| `LOG_LEVEL=WARNING` (any `APP_ENV`) | `WARNING` | what `LOG_LEVEL` says |

Every `APP_ENV` other than `production` counts as development.

=== "Development, fewer lines"

    ```ini title=".env"
    LOG_LEVEL=INFO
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

- `LogTransport` (with `MAIL_DRIVER=log`) writes emails to the application log; `remige.mail`
  gets the emails sent, saved by `MAIL_DRIVER=file` or stopped by a listener, the failover
  servers that don't answer and the refused recipients ([Email](mail.md#in-the-log)).
- `remige.queue` gets the worker's story: start, every job, stop ([Queues](queues.md));
  `remige.schedule` the scheduler's: start, every task, stop
  ([Scheduling](scheduling.md#9-logs-and-errors)). Running at `DEBUG`, done at `INFO`, problems at `WARNING`
  or `ERROR`.
- `remige.health` gets the health-check port of `--health-port`.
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

pytest configures `logging` to capture the lines, so Remige steps aside and `caplog` sees them
all, the application's and Remige's:

```python
import pytest


def test_confirm_writes_to_the_log(app: Application, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("INFO"), app.scope():
        app.resolve(Orders).confirm(42)
    assert "Order 42 confirmed" in caplog.text
```
