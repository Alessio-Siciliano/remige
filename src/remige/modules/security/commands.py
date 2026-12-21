"""``remige key:generate``: creates the application key and writes it in ``.env``."""

from __future__ import annotations

import argparse
import os
import re
import secrets
from pathlib import Path

from ...config import parse_env_file, write_env_file
from ...console import Command

KEY_LINE = re.compile(r"^APP_KEY=(.*)$", re.MULTILINE)
PREVIOUS_LINE = re.compile(r"^APP_PREVIOUS_KEYS=(.*)$", re.MULTILINE)


def generate_key() -> str:
    """A new key: 32 random bytes, 43 characters safe in a ``.env``."""
    return secrets.token_urlsafe(32)


class KeyGenerateCommand(Command):
    name = "key:generate"
    help = "Create the application key (APP_KEY) for signing and encrypting, and save it in .env"

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        group = parser.add_mutually_exclusive_group()
        group.add_argument("--show", action="store_true", help="only print it, without touching .env")
        group.add_argument(
            "--rotate",
            action="store_true",
            help="create a new one and move the old one to APP_PREVIOUS_KEYS, still valid for reading",
        )
        group.add_argument(
            "--force",
            action="store_true",
            help="replace the existing key: whatever used the old one is no longer valid",
        )

    def handle(self, args: argparse.Namespace) -> int:
        key = generate_key()
        if args.show:
            print(f"APP_KEY={key}")
            return 0

        env = Path(".env")
        text = env.read_text(encoding="utf-8") if env.is_file() else ""
        found = KEY_LINE.search(text)
        old = _value(found)
        if old and not (args.force or args.rotate):
            print(
                "Error: APP_KEY is already in .env: changing it invalidates the signed links and makes the "
                "encrypted data unreadable. Use --rotate to keep the old one valid for reading, or --force "
                "to replace it."
            )
            return 1
        if args.rotate and not old:
            print("Error: there's no APP_KEY in .env to rotate: run remige key:generate.")
            return 1

        if args.rotate:
            text = _add_previous(text, old)
        text = KEY_LINE.sub(f"APP_KEY={key}", text, count=1) if found else _append(text, f"APP_KEY={key}")
        write_env_file(env, text)

        if args.rotate:
            print("New key in APP_KEY; the old one is in APP_PREVIOUS_KEYS.")
            print("Remove it from there when the links signed with the old one have expired.")
        elif old:
            print(
                "Key replaced in .env (APP_KEY): the links signed and the data encrypted with the old one "
                "are no longer valid."
            )
        else:
            print("Key created and saved in .env (APP_KEY).")
        if "APP_KEY" in os.environ:
            print("Warning: the APP_KEY environment variable takes precedence over .env.")
        return 0


def _add_previous(text: str, old: str) -> str:
    found = PREVIOUS_LINE.search(text)
    if found is None:
        return _append(text, f"APP_PREVIOUS_KEYS={old}")
    keys = [old, *(key.strip() for key in _value(found).split(",") if key.strip())]
    return PREVIOUS_LINE.sub(f"APP_PREVIOUS_KEYS={','.join(keys)}", text, count=1)


def _value(line: re.Match[str] | None) -> str:
    """The value of a ``.env`` line, read as :class:`~remige.Config` reads it: without the quotes
    of ``APP_KEY="..."`` and without a ``# comment`` at the end."""
    return next(iter(parse_env_file(line[0]).values()), "") if line else ""


def _append(text: str, line: str) -> str:
    if text and not text.endswith("\n"):
        text += "\n"
    return f"{text}{line}\n"


SECURITY_COMMANDS: tuple[type[Command], ...] = (KeyGenerateCommand,)
