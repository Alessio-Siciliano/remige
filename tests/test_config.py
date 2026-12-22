"""Tests for Config: reading from .env and environment variables, typed reads."""

from __future__ import annotations

import ast
import os
import re
import stat
from pathlib import Path

import pytest

from remige import Application, Config, ConfigError
from remige.config import _KNOWN_SETTINGS, _SMTP_SETTINGS, parse_env_file, write_env_file

from .helpers import log_fields, log_lines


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


# -- misspelled setting names (#197) ------------------------------------------------------------

SOURCE = Path(__file__).resolve().parent.parent / "src" / "remige"
READS = {"get", "get_str", "get_int", "get_bool", "get_float", "get_path", "require"}


def test_a_misspelled_name_is_a_warning_with_the_right_one() -> None:
    with log_lines("remige") as lines, log_fields("remige") as fields:
        app = Application(
            config=Config({"LOG_LEVLE": "WARNING", "CACHE_TLL": "60", "APP_KEY": "secret-value"})
        )

    assert lines == [
        "WARNING CACHE_TLL is not a Remige setting: did you mean CACHE_TTL?",
        "WARNING LOG_LEVLE is not a Remige setting: did you mean LOG_LEVEL?",
    ]
    assert fields[1] == {"event.name": "remige.config.unknown_setting", "remige.config.setting": "LOG_LEVLE"}
    assert app.resolve(Config).get("LOG_LEVLE") == "WARNING"  # a warning, never an error
    assert "secret-value" not in str(lines)  # names only, never values


def test_the_application_settings_are_left_alone() -> None:
    config = Config(
        {
            "APP_SUPPORT_EMAIL": "help@example.com",  # Remige's prefix, but no name like it
            "APP_URL": "https://shop.example.com",
            "LOGNAME": "ada",  # a system variable, without Remige's prefix
            "STRIPE_KEY": "x",
            "MAIL_FAILOVER": "smtp,backup",
            "MAIL_BACKUP_HOST": "smtp2.example.com",  # the settings of a failover server are known
            "MAIL_BACKUP_INSECURE_LOGIN": "false",
        }
    )
    with log_lines("remige") as lines:
        Application(config=config)
    assert lines == []


def test_a_misspelled_failover_setting() -> None:
    with log_lines("remige") as lines:
        Application(
            config=Config({"MAIL_FAILOVER": "smtp, Backup", "MAIL_BACKUP_HOTS": "x", "MAIL_PROT": "25"})
        )
    assert lines == [
        "WARNING MAIL_BACKUP_HOTS is not a Remige setting: did you mean MAIL_BACKUP_HOST?",
        "WARNING MAIL_PROT is not a Remige setting: did you mean MAIL_PORT?",
    ]


def _settings_read_by_remige() -> set[str]:
    """The literal names passed to ``config.get*()``, ``config.require()`` and the mail's ``_setting()``."""
    found: set[str] = set()
    for file in SOURCE.rglob("*.py"):
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            arguments = node.args
            if isinstance(func, ast.Name) and func.id == "_setting":
                arguments = node.args[1:]
            elif not (
                isinstance(func, ast.Attribute) and func.attr in READS and "config" in ast.unparse(func.value)
            ):
                continue
            if arguments and isinstance(arguments[0], ast.Constant) and isinstance(arguments[0].value, str):
                found.add(arguments[0].value)
    return found


def test_the_known_settings_are_the_ones_remige_reads() -> None:
    assert _settings_read_by_remige() == _KNOWN_SETTINGS


# -- every setting is documented (#206) ---------------------------------------------------------

DOCS = Path(__file__).resolve().parent.parent / "docs" / "src" / "content" / "docs"
PAGE = Path("getting-started") / "configuration.md"
#: read by the ``remige`` command from the environment, not from ``Config``, and documented with them.
NOT_IN_CONFIG = {"REMIGE_APP"}


def _sections(page: Path) -> list[str]:
    """The ``##`` sections of a page, each with its text."""
    return re.split(r"\n(?=## )", page.read_text(encoding="utf-8"))[1:]


def _documented_settings(language_root: Path) -> set[str]:
    """The names in the first column of the tables of *All settings*, in a language's page.

    The section is found in the English page, and taken at the same place in the other one:
    the pages have the same sections, in the same order. ``MAIL_USERNAME`` / ``MAIL_PASSWORD``: both.
    """
    index = next(i for i, text in enumerate(_sections(DOCS / PAGE)) if text.startswith("## All settings\n"))
    section = _sections(language_root / PAGE)[index]
    first_cells = [row.split("|")[1] for row in section.splitlines() if row.startswith("| `")]
    return {name for cell in first_cells for name in re.findall(r"`([A-Z][A-Z0-9_]*)`", cell)}


@pytest.mark.parametrize("language_root", [DOCS, DOCS / "it"], ids=["en", "it"])
def test_every_setting_is_documented(language_root: Path) -> None:
    read = _KNOWN_SETTINGS | {f"MAIL_{field}" for field in _SMTP_SETTINGS} | NOT_IN_CONFIG
    documented = _documented_settings(language_root)
    assert read - documented == set(), "add them to the page, with their default and what they do"
    assert documented - read == set(), "Remige no longer reads them: remove them from the page"
