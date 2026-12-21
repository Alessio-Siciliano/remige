"""Tests for Config: reading from .env and environment variables, typed reads."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from remige import Application, Config, ConfigError
from remige.config import parse_env_file, write_env_file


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


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


@pytest.mark.skipif(os.name == "nt", reason="Windows has no Unix permissions")
def test_a_new_env_file_is_readable_only_by_its_owner(tmp_path: Path) -> None:
    # it holds APP_KEY and the passwords: on a shared server the other users can't read it
    env = tmp_path / ".env"
    write_env_file(env, "APP_KEY=secret\n")
    assert env.read_text() == "APP_KEY=secret\n"
    assert mode(env) == 0o600


@pytest.mark.skipif(os.name == "nt", reason="Windows has no Unix permissions")
def test_an_existing_env_file_keeps_its_permissions(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("APP_KEY=old\n")
    env.chmod(0o640)  # chosen by its owner: e.g. readable by the group of the web server
    write_env_file(env, "APP_KEY=new\n")
    assert env.read_text() == "APP_KEY=new\n"
    assert mode(env) == 0o640


def test_an_interrupted_write_leaves_the_old_file_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = tmp_path / ".env"
    env.write_text("APP_KEY=old\n")

    def disk_full(*args: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "replace", disk_full)
    with pytest.raises(OSError, match="No space left on device"):
        write_env_file(env, "APP_KEY=new\n")
    assert env.read_text() == "APP_KEY=old\n"
    assert sorted(path.name for path in tmp_path.iterdir()) == [".env"]  # no temporary file left


@pytest.mark.skipif(os.name == "nt", reason="links need special rights on Windows")
def test_a_linked_env_file_is_written_where_it_points(tmp_path: Path) -> None:
    secrets = tmp_path / "secrets"
    secrets.mkdir()
    (secrets / "shop.env").write_text("APP_KEY=old\n")
    env = tmp_path / ".env"
    env.symlink_to(secrets / "shop.env")
    write_env_file(env, "APP_KEY=new\n")
    assert env.is_symlink()  # the link stays
    assert (secrets / "shop.env").read_text() == "APP_KEY=new\n"
