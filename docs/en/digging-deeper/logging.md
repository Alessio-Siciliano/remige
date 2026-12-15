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
    return False
```

Write the error where you **handle** it. If instead you raise it again with `raise`, don't write
it: whoever receives it writes it (the worker, the web server, `remige`), and you would see it
twice.

## Errors nobody handles

An exception travels up from a function to its caller, until someone stops it with an `except`.
If it reaches the top without anyone stopping it, Remige writes it to the log, in the `remige`
logger, with the traceback. So no error stays out of the log, and none ends up there twice:

| Where | Who writes the error |
|---|---|
| a queued job | the worker: `Job X: fallito ...` ([Queues](queues.md)) |
| a scheduled task | the scheduler: `Attività X: fallita ...` ([Scheduling](scheduling.md#9-logs-and-errors)) |
| a web request | the web server (uvicorn), with the 500 response |
| your `except` | you, if you need to, with `log.exception(...)` |
| a `remige` command | `remige`: `ERROR` |
| a script or program of yours | Remige: `CRITICAL`, the program stops |
| a thread | Remige: `ERROR`, the rest of the program goes on |

### A `remige` command that fails

```text
$ remige newsletter:send
2026-12-15 08:00:03,412 ERROR    remige: Comando newsletter:send fallito: smtp (smtp.example.com:587): timeout
```

("Command newsletter:send failed".) A Remige error (`MailError`, `ConfigError`, ...) has a
message that already says what to do: one line. Any other error (a bug, the database) also has
the traceback, to find the spot. `remige` exits with code `1` and closes the services, as
always.

With `LOG_FILE` the line goes to the file. Whoever ran the command sees on the terminal where to
look:

```text
$ remige newsletter:send
Comando fallito: i dettagli sono nel log (storage/logs/app.log).
```

("Command failed: the details are in the log".) With your own `logging` the line goes there, and
the terminal only says `Comando fallito: i dettagli sono nel log.`: Remige doesn't know where you
write.

The errors that come **before** the application exists stay a message on the standard error,
`Errore: ...`: `remige` run outside a project, or a `.env` that doesn't work (e.g. a wrong
`LOG_LEVEL`). There the log isn't on yet.

### A script, a thread

In a program of yours (`python send.py`), an error nobody handles stops the program. Python
would print the bare traceback on the standard error; with an `Application` created, it ends up
in the log:

```text
$ python send.py
2026-12-15 12:40:02,118 CRITICAL remige: Errore non gestito, il programma si ferma: smtp (smtp.example.com:587): timeout
Traceback (most recent call last):
  File "send.py", line 12, in <module>
    mailer.send(email)
  ...
remige.modules.mail.errors.MailError: smtp (smtp.example.com:587): timeout
```

("Unhandled error, the program stops".) `CRITICAL` because the program stops. A thread that
dies because of an error is `ERROR` (`Errore non gestito nel thread "name": ...`, "unhandled
error in the thread"): the rest of the program goes on.

It works with Python's hooks for unhandled errors, `sys.excepthook` and `threading.excepthook`,
which Remige sets when the `Application` is created:

- it sets them only if they are still Python's: a hook of yours, or of a tool like Sentry, stays
  as it is;
- Ctrl+C (`KeyboardInterrupt`) isn't an error: it stays as before;
- the traceback shows up once, in the log.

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
