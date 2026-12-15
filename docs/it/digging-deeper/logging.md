# Log

Il log è **sempre acceso**: Remige configura il `logging` della libreria standard di Python dalle
impostazioni, e puoi chiederlo nel costruttore come qualsiasi servizio, senza attivare niente.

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
| `logging.Logger` | `app_singleton` | nessuno: sempre acceso |

È un `logging.Logger` vero: `debug`, `info`, `warning`, `error`, `exception`, con i
segnaposto `%s` e `%d` (meglio delle f-string: il testo si compone solo se la riga viene
scritta).

```text
2026-12-11 09:15:02,114 INFO     negozio: Ordine 42 confermato
```

## Sempre acceso

Quando nasce, l'`Application` collega allo standard output due logger:

- **il logger dell'applicazione**, quello che ricevi con `logging.Logger`, che si chiama come
  `APP_NAME`;
- **il logger di Remige**, `remige`, con i suoi figli: `remige.mail`, `remige.queue`,
  `remige.schedule`.

Così si vedono anche le righe di Remige, con data, livello e nome, anche in un progetto appena
creato con `remige new` o avviato con `uvicorn main:api`. Le email di `MAIL_DRIVER=log`, per
esempio, si scrivono nel terminale:

```text
2026-12-15 10:00:00,001 INFO     negozio: Email (non inviata, MAIL_DRIVER=log)
  Da:         noreply@negozio.it
  A:          ada@example.com
  Oggetto:    Benvenuta!
```

`LogProvider` non serve più. Un progetto che lo elenca ancora tra i provider continua a
funzionare: puoi toglierlo quando vuoi.

## Usare il tuo logging

Se il `logging` di Python lo configuri già tu, Remige si fa da parte: le righe, le sue e quelle
dell'applicazione, vanno alla tua configurazione, **una volta sola**. Non importa se lo configuri
prima o dopo aver creato l'`Application`:

```python
import logging

logging.basicConfig(level=logging.INFO, format="%(levelname)s [%(name)s] %(message)s")
```

```text
INFO [negozio] Ordine 42 confermato
```

Succede lo stesso con un `dictConfig` sul logger radice, con una libreria che lo configura per
te, e con pytest (vedi [Nei test](#nei-test)).

Per dare invece ai servizi un logger tuo, registralo come qualsiasi servizio:

```python
app.instance(logging.Logger, logging.getLogger("negozio.ordini"))
```

## Impostazioni

| Impostazione | Default | Cosa fa |
|---|---|---|
| `LOG_NAME` | `APP_NAME`, oppure `app` | il nome del logger dell'applicazione |
| `LOG_LEVEL` | `DEBUG`; `INFO` con `APP_ENV=production` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` |
| `LOG_FILE` | nessuno | il file; senza, scrive sullo standard output |
| `LOG_FORMAT` | `%(asctime)s %(levelname)-8s %(name)s: %(message)s` | il [formato di `logging`](https://docs.python.org/3/library/logging.html#logrecord-attributes) |

Valgono per il logger dell'applicazione e per quello di Remige. Un `LOG_LEVEL` sbagliato ferma
l'avvio: `LOG_LEVEL 'VERBOSE' non valido. Ammessi: DEBUG, INFO, WARNING, ERROR, CRITICAL.`

Senza `LOG_LEVEL` il livello segue `APP_ENV`; se imposti `LOG_LEVEL`, vince sempre lui:

| Nel `.env` | Livello | Cosa vedi |
|---|---|---|
| niente `LOG_LEVEL`, `APP_ENV=local`, `APP_ENV=testing` o niente `APP_ENV` | `DEBUG` | tutto, anche i dettagli |
| niente `LOG_LEVEL`, `APP_ENV=production` | `INFO` | gli eventi e i problemi, senza i dettagli |
| `LOG_LEVEL=WARNING` (qualunque `APP_ENV`) | `WARNING` | quello che dice `LOG_LEVEL` |

Ogni `APP_ENV` diverso da `production` conta come sviluppo.

=== "Sviluppo, meno righe"

    ```ini title=".env"
    LOG_LEVEL=INFO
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

- `LogTransport` (con `MAIL_DRIVER=log`) scrive le email nel log dell'applicazione;
  `remige.mail` riceve le email inviate, salvate da `MAIL_DRIVER=file` o fermate da un
  listener, i server del failover che non rispondono e i destinatari rifiutati
  ([Email](mail.md#nel-log)).
- `remige.queue` riceve il racconto del worker: avvio, ogni job, arresto
  ([Code](queues.md)); `remige.schedule` quello dello scheduler: avvio, ogni attività, arresto
  ([Pianificazione](scheduling.md#9-log-ed-errori)). In corso a `DEBUG`, fatti a `INFO`, problemi a `WARNING` o
  `ERROR`.
- `remige.health` riceve la porta dei controlli di salute di `--health-port`.
- Gli errori di chiusura delle risorse a fine scope vanno nel logger `remige`.

## Errori con il traceback

Dentro un `except`, `log.exception(...)` aggiunge il traceback:

```python
try:
    self.pagamenti.addebita(cliente, importo)
except PagamentoRifiutato:
    self.log.exception("Pagamento rifiutato per %s", cliente)
    return False
```

Scrivi l'errore dove lo **gestisci**. Se invece lo rilanci con `raise`, non scriverlo: lo
scrive chi lo riceve (il worker, il server web, `remige`), e lo vedresti due volte.

## Errori che nessuno gestisce

Un'eccezione risale da una funzione a chi l'ha chiamata, finché qualcuno non la ferma con un
`except`. Se arriva in cima senza che nessuno l'abbia fermata, Remige la scrive nel log, nel
logger `remige`, con il traceback. Così nessun errore resta fuori dal log, e nessuno ci finisce
due volte:

| Dove | Chi scrive l'errore |
|---|---|
| un job in coda | il worker: `Job X: fallito ...` ([Code](queues.md)) |
| un'attività pianificata | lo scheduler: `Attività X: fallita ...` ([Pianificazione](scheduling.md#9-log-ed-errori)) |
| una richiesta web | il server web (uvicorn), con la risposta 500 |
| il tuo `except` | tu, se ti serve, con `log.exception(...)` |
| un comando `remige` | `remige`: `ERROR` |
| un tuo script, un tuo programma | Remige: `CRITICAL`, il programma si ferma |
| un thread | Remige: `ERROR`, il resto del programma continua |

### Un comando `remige` che fallisce

```text
$ remige newsletter:send
2026-12-15 08:00:03,412 ERROR    remige: Comando newsletter:send fallito: smtp (smtp.example.com:587): timeout
```

Un errore di Remige (`MailError`, `ConfigError`, ...) ha un messaggio che dice già cosa fare: una
riga sola. Ogni altro errore (un bug, il database) ha anche il traceback, per trovare il punto.
`remige` esce con codice `1` e chiude i servizi, come sempre.

Con `LOG_FILE` la riga va nel file. Chi ha lanciato il comando vede sul terminale dove guardare:

```text
$ remige newsletter:send
Comando fallito: i dettagli sono nel log (storage/logs/app.log).
```

Con il tuo `logging` la riga va lì, e il terminale dice solo `Comando fallito: i dettagli sono
nel log.`: Remige non sa dove scrivi.

Gli errori che arrivano **prima** che l'applicazione esista restano un messaggio sullo standard
error, `Errore: ...`: `remige` lanciato fuori da un progetto, o un `.env` che non va (es.
`LOG_LEVEL` sbagliato). Lì il log non è ancora acceso.

### Uno script, un thread

In un tuo programma (`python manda.py`), un errore che nessuno gestisce ferma il programma.
Python stamperebbe il traceback nudo sullo standard error; con un'`Application` creata, finisce
nel log:

```text
$ python manda.py
2026-12-15 12:40:02,118 CRITICAL remige: Errore non gestito, il programma si ferma: smtp (smtp.example.com:587): timeout
Traceback (most recent call last):
  File "manda.py", line 12, in <module>
    mailer.send(email)
  ...
remige.modules.mail.errors.MailError: smtp (smtp.example.com:587): timeout
```

`CRITICAL` perché il programma si ferma. Un thread che muore per un errore è `ERROR`
(`Errore non gestito nel thread "nome": ...`): il resto del programma continua.

Funziona con i ganci di Python per gli errori non gestiti, `sys.excepthook` e
`threading.excepthook`, che Remige imposta quando nasce l'`Application`:

- li imposta solo se sono ancora quelli di Python: un gancio tuo, o di uno strumento come
  Sentry, resta com'è;
- Ctrl+C (`KeyboardInterrupt`) non è un errore: resta come prima;
- il traceback compare una volta sola, nel log.

## Nei test

pytest configura il `logging` per catturare le righe, quindi Remige si fa da parte e `caplog` le
vede tutte, quelle dell'applicazione e quelle di Remige:

```python
import pytest


def test_conferma_scrive_nel_log(app: Application, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("INFO"), app.scope():
        app.resolve(Ordini).conferma(42)
    assert "Ordine 42 confermato" in caplog.text
```
