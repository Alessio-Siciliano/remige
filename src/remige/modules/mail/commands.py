"""Il comando ``remige mail:test``: invia un'email di prova, per vedere se la configurazione funziona."""

from __future__ import annotations

import argparse
from html import escape

from ...config import Config
from ...console import Command
from .mailer import Mailer
from .message import Message
from .transport import FileTransport, LogTransport


class MailTestCommand(Command):
    name = "mail:test"
    help = "Invia un'email di prova (subito, senza coda) per controllare MAIL_*"

    def __init__(self, mailer: Mailer, config: Config) -> None:
        self.mailer = mailer
        self.config = config

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("indirizzo", help="a chi inviarla, es. tu@example.com")
        parser.add_argument(
            "--subject", metavar="OGGETTO", help="l'oggetto (default: Email di prova da APP_NAME)"
        )

    def handle(self, args: argparse.Namespace) -> int:
        app_name = self.config.get_str("APP_NAME", "Remige")
        environment = escape(self.config.get_str("APP_ENV", "local"))
        message = Message(
            to=args.indirizzo,
            subject=args.subject or f"Email di prova da {app_name}",
            html=(
                f"<p>Se leggi questa email, l'invio di <strong>{escape(app_name)}</strong> funziona.</p>"
                f"<p>Ambiente: {environment}. Trasporto: {escape(self.mailer.transport.describe())}.</p>"
            ),
            tags=["mail:test"],
        )
        print(f"Invio a {args.indirizzo} con {self.mailer.transport.describe()}...")
        sent = self.mailer.send(message)
        if sent is None:
            print("Non inviata: un listener di MailSending l'ha fermata.")
            return 1
        if isinstance(self.mailer.transport, LogTransport | FileTransport):
            print("Fatto, ma non è partita davvero: per inviarla, MAIL_DRIVER=smtp.")
        else:
            print("Inviata. Se non arriva, guarda anche nello spam.")
        if self.mailer.to_override:
            print(
                f"MAIL_TO_OVERRIDE è attivo: è andata a {', '.join(str(a) for a in self.mailer.to_override)}."
            )
        print(f"Message-ID: {sent.message_id}")
        return 0


MAIL_COMMANDS: tuple[type[Command], ...] = (MailTestCommand,)
