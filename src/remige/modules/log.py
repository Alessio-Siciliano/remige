"""Log: il logger dell'applicazione, configurato dalle impostazioni.

Attivalo con :class:`LogProvider` e chiedi un ``logging.Logger`` nel costruttore::

    class Ordini:
        def __init__(self, log: logging.Logger) -> None:
            self.log = log

        def conferma(self, numero: int) -> None:
            self.log.info("Ordine %s confermato", numero)

È il ``logging`` della libreria standard: nessuna API nuova da imparare.

Impostazioni:

    ``LOG_NAME``    nome del logger (default: ``APP_NAME``, oppure ``app``)
    ``LOG_LEVEL``   ``DEBUG``, ``INFO`` (default), ``WARNING``, ``ERROR``
    ``LOG_FILE``    file in cui scrivere (default: lo standard error)
    ``LOG_FORMAT``  formato delle righe (default: data, livello, nome, messaggio)
"""

from __future__ import annotations

import logging
import sys

from ..config import Config
from ..exceptions import ConfigError
from ..provider import ServiceProvider

DEFAULT_FORMAT = "%(asctime)s %(levelname)-8s %(name)s: %(message)s"


class LogProvider(ServiceProvider):
    """Registra il ``logging.Logger`` dell'applicazione (singleton)."""

    def register(self) -> None:
        self.app.singleton(logging.Logger, logger_from_config)

    def boot(self) -> None:
        # Crea subito il servizio: un'impostazione sbagliata ferma l'avvio, non la prima richiesta.
        self.app.resolve(logging.Logger)


def logger_from_config(config: Config) -> logging.Logger:
    """Crea e configura il logger indicato dalle impostazioni ``LOG_*``."""
    name = config.get("LOG_NAME") or config.get("APP_NAME") or "app"
    level_name = config.get_str("LOG_LEVEL", "INFO").upper()
    level = logging.getLevelNamesMapping().get(level_name)
    if level is None:
        raise ConfigError(
            f"LOG_LEVEL '{level_name}' non valido. Ammessi: DEBUG, INFO, WARNING, ERROR, CRITICAL."
        )

    log_file = config.get("LOG_FILE")
    handler: logging.Handler = (
        logging.FileHandler(log_file, encoding="utf-8") if log_file else logging.StreamHandler(sys.stderr)
    )
    handler.setFormatter(logging.Formatter(config.get_str("LOG_FORMAT", DEFAULT_FORMAT)))
    handler.set_name("remige")

    logger = logging.getLogger(name)
    # Un logger con lo stesso nome può essere già stato configurato (es. un'altra Application nei
    # test): si sostituisce il gestore di Remige invece di duplicare ogni riga.
    for old in [h for h in logger.handlers if h.get_name() == "remige"]:
        logger.removeHandler(old)
        old.close()
    logger.addHandler(handler)
    logger.setLevel(level)
    logger.propagate = False
    return logger
