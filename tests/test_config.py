"""Tests for Config: reading from .env and environment variables, typed reads."""

from __future__ import annotations

from pathlib import Path

import pytest

from remige import Application, Config, ConfigError
from remige.config import parse_env_file


def test_typed_reads() -> None:
    config = Config({"PORT": "8080", "DEBUG": "yes", "TTL": "1.5", "ROOT": "/tmp/x"})
    assert config.get_int("PORT", 0) == 8080
    assert config.get_bool("DEBUG", False) is True
    assert config.get_float("TTL", None) == 1.5
    assert config.get_path("ROOT", ".") == Path("/tmp/x")
    assert config.get_str("MISSING", "default") == "default"
    assert config.get("MISSING") is None


def test_invalid_values_and_missing_required_settings() -> None:
    config = Config({"PORT": "eighty", "DEBUG": "maybe"})
    with pytest.raises(ConfigError, match="'PORT' must be an integer, not 'eighty'"):
        config.get_int("PORT", 0)
    with pytest.raises(ConfigError, match="'DEBUG' must be true or false"):
        config.get_bool("DEBUG", False)
    with pytest.raises(ConfigError, match="The required setting 'MAIL_HOST' is missing"):
        config.require("MAIL_HOST")


def test_parse_env_file() -> None:
    text = """
    # comment
    export APP_NAME="My app"
    DATABASE_URL=sqlite:///db.sqlite3
    EMPTY=
    WITH_COMMENT=value # comment
    SINGLE_QUOTES='a # b'
    """
    assert parse_env_file(text) == {
        "APP_NAME": "My app",
        "DATABASE_URL": "sqlite:///db.sqlite3",
        "EMPTY": "",
        "WITH_COMMENT": "value",
        "SINGLE_QUOTES": "a # b",
    }
    with pytest.raises(ConfigError, match="line 1: expected KEY=value, found 'LINE_WITHOUT_EQUALS'"):
        parse_env_file("LINE_WITHOUT_EQUALS")


def test_environment_variables_win_over_the_file(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("A=from-file\nB=from-file\n", encoding="utf-8")
    config = Config.load(env, environ={"B": "from-environment"})
    assert (config.get("A"), config.get("B")) == ("from-file", "from-environment")


def test_missing_env_file_is_not_an_error() -> None:
    assert Config.load("/does/not/exist/.env", environ={}).get("A") is None


def test_the_application_makes_config_injectable() -> None:
    config = Config({"APP_NAME": "test"})
    app = Application(config=config)
    assert app.config is config
    assert app.resolve(Config) is config


def test_empty_values_false_values_and_paths() -> None:
    config = Config({"EMPTY": " ", "OFF": "off", "FOLDER": "data/file"})
    assert config.get_int("EMPTY", 7) == 7
    assert config.get_bool("OFF", True) is False
    assert "OFF" in config
    assert "MISSING" not in config
    assert config.get_path("FOLDER", "x") == Path("data/file")
    assert config.get_path("MISSING", "default") == Path("default")


def test_invalid_decimal_number() -> None:
    with pytest.raises(ConfigError, match="'TTL' must be a number, not 'soon'"):
        Config({"TTL": "soon"}).get_float("TTL", None)


@pytest.mark.parametrize("value", ["si", "sì"])
def test_italian_yes_is_not_a_boolean(value: str) -> None:
    with pytest.raises(ConfigError, match=f"'DEBUG' must be true or false .*not '{value}'"):
        Config({"DEBUG": value}).get_bool("DEBUG", False)
