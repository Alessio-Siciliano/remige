"""Log: sempre acceso, configurato dalle impostazioni.

Chiedi un ``logging.Logger`` nel costruttore, senza attivare niente::

    class Ordini:
        def __init__(self, log: logging.Logger) -> None:
            self.log = log

        def conferma(self, numero: int) -> None:
            self.log.info("Ordine %s confermato", numero)

È il ``logging`` della libreria standard: nessuna API nuova da imparare.

L'``Application``, quando nasce, collega a un'uscita il logger dell'applicazione e quello di
Remige (``remige`` e i suoi figli: ``remige.mail``, ``remige.queue``, ...). Così un'email di
``MAIL_DRIVER=log`` o l'errore di un job si vedono anche in un progetto appena creato.

Se il logging di Python è già configurato (``logging.basicConfig()``, un ``dictConfig`` sul logger
radice, pytest), l'uscita di Remige tace e le righe vanno a quella configurazione, una volta sola.

Un errore che nessuno gestisce finisce nel log anche lui: ``CRITICAL`` se ferma il programma,
``ERROR`` se ferma solo un thread (:func:`install_error_hooks`).

Impostazioni:

    ``LOG_NAME``            nome del logger dell'applicazione (default: ``APP_NAME``, oppure ``app``)
    ``LOG_LEVEL``           ``DEBUG``, ``INFO``, ``WARNING``, ``ERROR``, ``CRITICAL`` (default:
                            ``DEBUG``, oppure ``INFO`` con ``APP_ENV=production``)
    ``LOG_CHANNELS``        dove va il log: ``console``, ``file``, ``daily``, ``null``, separati da
                            virgola, ognuno con il suo livello minimo se serve (``daily:WARNING``).
                            Default: ``console``, oppure ``file`` se c'è ``LOG_FILE``
    ``LOG_FILE``            il file di ``file``; per ``daily`` il nome da cui nascono quelli datati
    ``LOG_RETENTION_DAYS``  ``daily``: quanti giorni tenere, oggi compreso (default: 14)
    ``LOG_FORMAT``          formato delle righe (default: data, livello, nome, messaggio)
"""

from __future__ import annotations

import logging
import os
import re
import sys
import threading
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from types import TracebackType
from typing import TextIO

from ..config import Config
from ..exceptions import ConfigError
from ..provider import ServiceProvider

DEFAULT_FORMAT = "%(asctime)s %(levelname)-8s %(name)s: %(message)s"

#: il logger di Remige: i moduli scrivono nei suoi figli (``remige.mail``, ``remige.queue``, ...).
REMIGE_LOGGER = "remige"

#: i canali che si possono scrivere in ``LOG_CHANNELS``.
CHANNELS = ("console", "file", "daily", "null")

#: quanti giorni tiene ``daily`` senza ``LOG_RETENTION_DAYS``.
DEFAULT_RETENTION_DAYS = 14

_LEVELS = "DEBUG, INFO, WARNING, ERROR, CRITICAL"

#: il nome delle uscite che collega Remige: le riconosce quando vanno sostituite.
_HANDLER_NAME = "remige"


class LogProvider(ServiceProvider):
    """Non serve più: il log è sempre acceso. Resta perché i progetti che lo elencano funzionino."""


def configure_logging(config: Config) -> logging.Logger:
    """Collega il log alle impostazioni ``LOG_*`` e restituisce il logger dell'applicazione.

    La chiama l'``Application`` quando nasce. Il logger dell'applicazione e quello di Remige
    ricevono gli stessi canali (``LOG_CHANNELS``). Un'impostazione sbagliata ferma l'avvio con
    un :class:`ConfigError`.
    """
    # tutte le impostazioni si controllano prima di aprire un file: un errore non lascia file aperti
    channels = _channels(config)
    handlers = [_handler(channel, config) for channel in channels]
    # il logger lascia passare quello che serve al canale più "chiacchierone"; ogni canale filtra il suo
    level = min(channel.level for channel in channels)
    app_logger = logging.getLogger(config.get("LOG_NAME") or config.get("APP_NAME") or "app")
    for logger in (logging.getLogger(REMIGE_LOGGER), app_logger):
        _attach(logger, handlers)
        logger.setLevel(level)
        # le righe proseguono verso il logger radice: se qualcuno l'ha configurato, vanno lì
        logger.propagate = True
    install_error_hooks()
    return app_logger


def install_error_hooks() -> None:
    """Fa finire nel log gli errori che nessuno gestisce, al posto del traceback nudo di Python.

    Python chiama ``sys.excepthook`` quando un'eccezione risale fino in cima senza che nessuno
    la fermi, e ``threading.excepthook`` quando succede in un thread: se il worker, il server
    web o un tuo ``except`` l'hanno gestita, non scattano. Quelli di Remige scrivono la riga nel
    logger ``remige``, con il traceback, una volta sola.

    Un gancio messo da altri (es. Sentry) resta com'è: Remige sostituisce solo quello di Python.
    """
    if sys.excepthook in (sys.__excepthook__, _unhandled):
        sys.excepthook = _unhandled
    if threading.excepthook in (threading.__excepthook__, _unhandled_in_thread):
        threading.excepthook = _unhandled_in_thread


def _unhandled(kind: type[BaseException], error: BaseException, traceback: TracebackType | None) -> None:
    """Il gancio di ``sys.excepthook``: il programma si ferma, quindi ``CRITICAL``."""
    if issubclass(kind, KeyboardInterrupt):  # Ctrl+C non è un errore: come prima
        sys.__excepthook__(kind, error, traceback)
        return
    logging.getLogger(REMIGE_LOGGER).critical(
        "Errore non gestito, il programma si ferma: %s",
        describe_error(error),
        exc_info=(kind, error, traceback),
    )


def _unhandled_in_thread(args: threading.ExceptHookArgs) -> None:
    """Il gancio di ``threading.excepthook``: si ferma solo il thread, quindi ``ERROR``."""
    if issubclass(args.exc_type, SystemExit):  # un thread che esce con sys.exit(): come Python, niente
        return
    name = args.thread.name if args.thread is not None else "?"
    error = args.exc_value if args.exc_value is not None else args.exc_type()
    logging.getLogger(REMIGE_LOGGER).error(
        'Errore non gestito nel thread "%s": %s',
        name,
        describe_error(error),
        exc_info=(args.exc_type, error, args.exc_traceback),
    )


def describe_error(error: BaseException) -> str:
    """``Tipo: messaggio``; per gli errori di Remige solo il messaggio, che spiega già cosa fare."""
    from ..exceptions import RemigeError

    if isinstance(error, RemigeError):
        return str(error)
    message = str(error)
    return f"{type(error).__name__}: {message}" if message else type(error).__name__


def _unless_configured(record: logging.LogRecord) -> bool:
    """Il filtro dell'uscita di Remige: scrive solo se nessuno ha configurato il logger radice.

    Si guarda a ogni riga, non una volta sola: un ``logging.basicConfig()`` chiamato dopo aver
    creato l'``Application`` prende il posto dell'uscita di Remige.
    """
    return not logging.getLogger().handlers


def where_errors_go() -> tuple[bool, list[str]]:
    """Dove finisce adesso una riga ``ERROR`` del logger ``remige``, secondo i canali di Remige.

    Restituisce se va sul terminale e in quali file (come scritti in ``LOG_FILE``; per ``daily``
    il file di oggi). Serve a ``remige`` per dire a chi ha lanciato un comando dove guardare.
    """
    logger = logging.getLogger(REMIGE_LOGGER)
    if not logger.isEnabledFor(logging.ERROR):
        return False, []
    handlers = [h for h in logger.handlers if h.get_name() == _HANDLER_NAME and h.level <= logging.ERROR]
    console = any(isinstance(h, _StdoutHandler) for h in handlers)
    return console, [h.path for h in handlers if isinstance(h, _FileHandler)]


@dataclass(frozen=True)
class _Channel:
    """Un canale di ``LOG_CHANNELS``: il nome e il livello minimo delle righe che scrive."""

    name: str
    level: int


def _channels(config: Config) -> list[_Channel]:
    """``LOG_CHANNELS``, controllato tutto: nomi, livelli, ``LOG_FILE`` e ``LOG_RETENTION_DAYS``.

    Senza ``LOG_CHANNELS`` il log va sul terminale, oppure in ``LOG_FILE`` se c'è: come prima
    che esistessero i canali.
    """
    default = _level(config)
    written = config.get_str("LOG_CHANNELS", "").strip()
    if not written:
        written = "file" if config.get("LOG_FILE") else "console"
    channels: list[_Channel] = []
    for part in (piece.strip() for piece in written.split(",")):
        if not part:
            continue  # "console," o "console,,daily": una virgola in più non fa danni
        name, colon, level_name = (text.strip() for text in part.partition(":"))
        name = name.lower()
        if name not in CHANNELS:
            raise ConfigError(f"LOG_CHANNELS: canale '{name}' non valido. Ammessi: {', '.join(CHANNELS)}.")
        if any(channel.name == name for channel in channels):
            raise ConfigError(f"LOG_CHANNELS: il canale {name} compare due volte.")
        level = default
        if colon:
            level = _parse_level(level_name, f"LOG_CHANNELS: livello '{level_name}' non valido per {name}.")
        channels.append(_Channel(name, level))
    names = [channel.name for channel in channels]
    if "null" in names and len(names) > 1:
        raise ConfigError("LOG_CHANNELS: null spegne il log, non va insieme ad altri canali.")
    for name in ("file", "daily"):
        if name in names and not config.get("LOG_FILE"):
            raise ConfigError(
                f"LOG_CHANNELS contiene {name}: serve LOG_FILE, il file in cui scrivere "
                "(es. LOG_FILE=storage/logs/app.log)."
            )
    if _retention_days(config) < 1:
        raise ConfigError("LOG_RETENTION_DAYS deve essere almeno 1 (il file di oggi).")
    return channels


def _level(config: Config) -> int:
    """``LOG_LEVEL``; senza, ``DEBUG`` in sviluppo (si vede tutto) e ``INFO`` in produzione."""
    production = config.get_str("APP_ENV", "local").lower() == "production"
    # una riga vuota nel .env (LOG_LEVEL=) vale come non scritta, come per ogni impostazione LOG_
    name = config.get("LOG_LEVEL") or ("INFO" if production else "DEBUG")
    return _parse_level(name, f"LOG_LEVEL '{name.upper()}' non valido.")


def _parse_level(name: str, error: str) -> int:
    """Il livello che si chiama ``name`` (maiuscolo o minuscolo); altrimenti ``error``."""
    level = logging.getLevelNamesMapping().get(name.strip().upper())
    if level is None:
        raise ConfigError(f"{error} Ammessi: {_LEVELS}.")
    return level


def _retention_days(config: Config) -> int:
    return config.get_int("LOG_RETENTION_DAYS", DEFAULT_RETENTION_DAYS)


def _handler(channel: _Channel, config: Config) -> logging.Handler:
    """L'uscita di un canale, con il suo livello e ``LOG_FORMAT``."""
    handler: logging.Handler
    if channel.name == "console":
        handler = _StdoutHandler()
    elif channel.name == "file":
        handler = _FileHandler(_log_file(config))
    elif channel.name == "daily":
        handler = _DailyFileHandler(_log_file(config), _retention_days(config))
    else:  # null: le righe non vanno da nessuna parte (senza, Python le stamperebbe sullo stderr)
        handler = logging.NullHandler()
    handler.setLevel(channel.level)
    handler.setFormatter(logging.Formatter(config.get("LOG_FORMAT") or DEFAULT_FORMAT))
    handler.addFilter(_unless_configured)
    handler.set_name(_HANDLER_NAME)
    return handler


def _log_file(config: Config) -> str:
    """``LOG_FILE``, dopo aver creato la sua cartella se manca (es. ``storage/logs``)."""
    path = config.get_str("LOG_FILE", "")
    folder = Path(path).parent
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ConfigError(f"LOG_FILE: non riesco a creare la cartella '{folder}': {exc.strerror}.") from None
    return path


class _FileHandler(logging.FileHandler):
    """Il canale ``file``: sempre lo stesso file. Ricorda il percorso come scritto in ``LOG_FILE``."""

    def __init__(self, path: str) -> None:
        super().__init__(path, encoding="utf-8")
        self._written = path

    @property
    def path(self) -> str:
        """Il file in cui scrive, come lo leggerebbe chi ha scritto ``LOG_FILE``."""
        return self._written


class _DailyFileHandler(_FileHandler):
    """Il canale ``daily``: un file per giorno, con la data nel nome, e cancella i più vecchi.

    ``LOG_FILE=storage/logs/app.log`` scrive in ``storage/logs/app-2026-12-15.log``. Il giorno
    dopo apre ``app-2026-12-16.log``: nessun file viene rinominato, quindi più processi (server
    web, worker, scheduler) possono scrivere insieme senza pestarsi i piedi. Un giorno senza
    righe non crea il file.

    Tiene ``retention_days`` giorni, oggi compreso: i file più vecchi si cancellano all'avvio e
    quando cambia il giorno. Solo i file con il nome giusto (``app-AAAA-MM-GG.log``): gli altri
    della cartella restano.
    """

    def __init__(self, path: str, retention_days: int) -> None:
        self._base = Path(path)
        self._days = retention_days
        self._day = date.today()
        self._pattern = re.compile(
            rf"{re.escape(self._base.stem)}-(\d{{4}}-\d\d-\d\d){re.escape(self._base.suffix)}"
        )
        logging.FileHandler.__init__(self, self._dated(self._day), encoding="utf-8", delay=True)
        self._prune()

    @property
    def path(self) -> str:
        return self._dated(self._day)

    def emit(self, record: logging.LogRecord) -> None:
        day = date.fromtimestamp(record.created)
        if day > self._day:  # mai indietro: una riga in ritardo di un thread resta nel file di oggi
            self._day = day
            if self.stream is not None:
                self.stream.close()
                self.stream = None  # FileHandler la riapre alla prossima riga
            self.baseFilename = os.path.abspath(self._dated(day))
            self._prune()
        super().emit(record)

    def _dated(self, day: date) -> str:
        return str(self._base.with_name(f"{self._base.stem}-{day.isoformat()}{self._base.suffix}"))

    def _prune(self) -> None:
        oldest = self._day - timedelta(days=self._days - 1)
        for file in self._base.parent.iterdir():
            found = self._pattern.fullmatch(file.name)
            if found and _day_of(found[1]) < oldest:
                file.unlink(missing_ok=True)  # un altro processo può averlo già cancellato


def _day_of(text: str) -> date:
    """La data nel nome di un file di ``daily``; una data impossibile (2026-13-45) non si tocca."""
    try:
        return date.fromisoformat(text)
    except ValueError:
        return date.max


class _StdoutHandler(logging.StreamHandler[TextIO]):
    """Scrive sullo standard output di adesso, non su quello di quando è nata.

    Se qualcuno sostituisce ``sys.stdout`` (un server che lo reindirizza, i test), le righe
    seguono. È come fa Python con ``logging.lastResort`` per lo standard error.
    """

    def __init__(self) -> None:
        super().__init__(sys.stdout)

    @property
    def stream(self) -> TextIO:
        return sys.stdout

    @stream.setter
    def stream(self, value: TextIO) -> None:
        pass  # segue sempre sys.stdout


def _attach(logger: logging.Logger, handlers: list[logging.Handler]) -> None:
    """Mette ``handlers`` su ``logger`` al posto di quelli messi prima da Remige.

    Un'altra ``Application`` nello stesso processo (i test, un comando lanciato dal codice) non
    raddoppia le righe.
    """
    for old in [h for h in logger.handlers if h.get_name() == _HANDLER_NAME]:
        logger.removeHandler(old)
        old.close()
    for handler in handlers:
        logger.addHandler(handler)
