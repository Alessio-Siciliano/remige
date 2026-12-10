"""Test di Config: lettura da .env e variabili d'ambiente, letture tipizzate."""

from __future__ import annotations

from pathlib import Path

import pytest

from remige import Application, Config, ConfigError
from remige.config import parse_env_file


def test_letture_tipizzate() -> None:
    config = Config({"PORTA": "8080", "DEBUG": "yes", "TTL": "1.5", "ROOT": "/tmp/x"})
    assert config.get_int("PORTA", 0) == 8080
    assert config.get_bool("DEBUG", False) is True
    assert config.get_float("TTL", None) == 1.5
    assert config.get_path("ROOT", ".") == Path("/tmp/x")
    assert config.get_str("MANCA", "default") == "default"
    assert config.get("MANCA") is None


def test_valori_non_validi_e_obbligatori_mancanti() -> None:
    config = Config({"PORTA": "ottanta", "DEBUG": "forse"})
    with pytest.raises(ConfigError, match="PORTA"):
        config.get_int("PORTA", 0)
    with pytest.raises(ConfigError, match="DEBUG"):
        config.get_bool("DEBUG", False)
    with pytest.raises(ConfigError, match="MAIL_HOST"):
        config.require("MAIL_HOST")


def test_parse_env_file() -> None:
    testo = """
    # commento
    export APP_NAME="La mia app"
    DATABASE_URL=sqlite:///db.sqlite3
    VUOTO=
    CON_COMMENTO=valore # commento
    SINGOLE='a # b'
    """
    assert parse_env_file(testo) == {
        "APP_NAME": "La mia app",
        "DATABASE_URL": "sqlite:///db.sqlite3",
        "VUOTO": "",
        "CON_COMMENTO": "valore",
        "SINGOLE": "a # b",
    }
    with pytest.raises(ConfigError):
        parse_env_file("RIGA_SENZA_UGUALE")


def test_le_variabili_d_ambiente_vincono_sul_file(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("A=dal-file\nB=dal-file\n", encoding="utf-8")
    config = Config.load(env, environ={"B": "dall-ambiente"})
    assert (config.get("A"), config.get("B")) == ("dal-file", "dall-ambiente")


def test_file_env_mancante_non_e_un_errore() -> None:
    assert Config.load("/non/esiste/.env", environ={}).get("A") is None


def test_l_application_rende_config_iniettabile() -> None:
    config = Config({"APP_NAME": "test"})
    app = Application(config=config)
    assert app.config is config
    assert app.resolve(Config) is config


def test_valori_vuoti_falsi_e_percorsi() -> None:
    config = Config({"VUOTO": " ", "SPENTO": "off", "CARTELLA": "dati/file"})
    assert config.get_int("VUOTO", 7) == 7
    assert config.get_bool("SPENTO", True) is False
    assert "SPENTO" in config
    assert "MANCANTE" not in config
    assert config.get_path("CARTELLA", "x") == Path("dati/file")
    assert config.get_path("MANCANTE", "default") == Path("default")


def test_numero_decimale_non_valido() -> None:
    with pytest.raises(ConfigError):
        Config({"TTL": "presto"}).get_float("TTL", None)
