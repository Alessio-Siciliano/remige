"""Test del logger configurato dalle impostazioni."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from remige import Application, Config, ConfigError, LogProvider
from remige.modules.log import logger_from_config


def test_logger_su_file_con_livello(tmp_path: Path) -> None:
    file_log = tmp_path / "app.log"
    config = Config({"APP_NAME": "remige-test-log", "LOG_LEVEL": "warning", "LOG_FILE": str(file_log)})
    app = Application(providers=[LogProvider], config=config)

    log = app.resolve(logging.Logger)
    log.info("ignorato")
    log.warning("scritto")
    for handler in log.handlers:
        handler.close()

    assert log.name == "remige-test-log"
    righe = file_log.read_text(encoding="utf-8").splitlines()
    assert len(righe) == 1
    assert "WARNING" in righe[0]
    assert "scritto" in righe[0]


def test_riconfigurare_non_duplica_i_gestori() -> None:
    config = Config({"LOG_NAME": "remige-test-dup"})
    logger_from_config(config)
    log = logger_from_config(config)
    assert len([h for h in log.handlers if h.get_name() == "remige"]) == 1


def test_livello_non_valido() -> None:
    with pytest.raises(ConfigError):
        logger_from_config(Config({"LOG_LEVEL": "chiacchierone"}))


def test_errori_di_configurazione_fermano_l_avvio() -> None:
    with pytest.raises(ConfigError):
        Application(providers=[LogProvider], config=Config({"LOG_LEVEL": "chiacchierone"}))
