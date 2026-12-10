"""La conferma chiesta in produzione dai comandi che modificano il database."""

from __future__ import annotations

import sys

from ...config import Config


def production_confirmed(config: Config) -> bool:
    """Fuori dalla produzione non chiede nulla; con ``APP_ENV=production`` chiede conferma.

    Senza un terminale (un deploy automatico) non può chiedere: rifiuta, e serve ``--force``.
    """
    if config.get_str("APP_ENV", "local").lower() != "production":
        return True
    if not sys.stdin.isatty():
        print("Siamo in produzione (APP_ENV=production): usa --force per procedere.")
        return False
    risposta = input("Siamo in produzione (APP_ENV=production). Procedere? [s/N] ")
    return risposta.strip().lower() in ("s", "si", "sì", "y", "yes")
