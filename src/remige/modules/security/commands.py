"""``remige key:generate``: crea la chiave dell'applicazione e la scrive in ``.env``."""

from __future__ import annotations

import argparse
import os
import re
import secrets
from pathlib import Path

from ...console import Command

KEY_LINE = re.compile(r"^APP_KEY=(.*)$", re.MULTILINE)
PREVIOUS_LINE = re.compile(r"^APP_PREVIOUS_KEYS=(.*)$", re.MULTILINE)


def generate_key() -> str:
    """Una chiave nuova: 32 byte casuali, 43 caratteri sicuri in un ``.env``."""
    return secrets.token_urlsafe(32)


class KeyGenerateCommand(Command):
    name = "key:generate"
    help = "Crea la chiave dell'applicazione (APP_KEY) per firmare e cifrare, e la salva in .env"

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        group = parser.add_mutually_exclusive_group()
        group.add_argument("--show", action="store_true", help="la stampa soltanto, senza toccare .env")
        group.add_argument(
            "--rotate",
            action="store_true",
            help="ne crea una nuova e sposta la vecchia in APP_PREVIOUS_KEYS, ancora valida in lettura",
        )
        group.add_argument(
            "--force",
            action="store_true",
            help="sostituisce la chiave che c'è: quello che usava la vecchia non vale più",
        )

    def handle(self, args: argparse.Namespace) -> int:
        key = generate_key()
        if args.show:
            print(f"APP_KEY={key}")
            return 0

        env = Path(".env")
        text = env.read_text(encoding="utf-8") if env.is_file() else ""
        found = KEY_LINE.search(text)
        old = found[1].strip() if found else ""
        if old and not (args.force or args.rotate):
            print(
                "APP_KEY c'è già in .env: cambiarla invalida i link firmati e rende illeggibili i dati "
                "cifrati. Usa --rotate per tenere valida la vecchia in lettura, o --force per sostituirla."
            )
            return 1
        if args.rotate and not old:
            print("Non c'è una APP_KEY in .env da ruotare: lancia remige key:generate.")
            return 1

        if args.rotate:
            text = _add_previous(text, old)
        text = KEY_LINE.sub(f"APP_KEY={key}", text, count=1) if found else _append(text, f"APP_KEY={key}")
        env.write_text(text, encoding="utf-8")

        if args.rotate:
            print("Chiave nuova in APP_KEY; la vecchia è in APP_PREVIOUS_KEYS.")
            print("Toglila da lì quando i link firmati con la vecchia sono scaduti.")
        elif old:
            print(
                "Chiave sostituita in .env (APP_KEY): i link firmati e i dati cifrati con la vecchia "
                "non valgono più."
            )
        else:
            print("Chiave creata e salvata in .env (APP_KEY).")
        if "APP_KEY" in os.environ:
            print("Attenzione: la variabile d'ambiente APP_KEY ha la precedenza su .env.")
        return 0


def _add_previous(text: str, old: str) -> str:
    found = PREVIOUS_LINE.search(text)
    if found is None:
        return _append(text, f"APP_PREVIOUS_KEYS={old}")
    keys = [old, *(key.strip() for key in found[1].split(",") if key.strip())]
    return PREVIOUS_LINE.sub(f"APP_PREVIOUS_KEYS={','.join(keys)}", text, count=1)


def _append(text: str, line: str) -> str:
    if text and not text.endswith("\n"):
        text += "\n"
    return f"{text}{line}\n"


SECURITY_COMMANDS: tuple[type[Command], ...] = (KeyGenerateCommand,)
