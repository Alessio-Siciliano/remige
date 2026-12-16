"""The ``remige mail:test`` command: sends a test email, to see whether the configuration works."""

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
    help = "Send a test email (right away, without the queue) to check MAIL_*"

    def __init__(self, mailer: Mailer, config: Config) -> None:
        self.mailer = mailer
        self.config = config

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("address", help="who to send it to, e.g. you@example.com")
        parser.add_argument(
            "--subject", metavar="SUBJECT", help="the subject (default: Test email from APP_NAME)"
        )

    def handle(self, args: argparse.Namespace) -> int:
        app_name = self.config.get_str("APP_NAME", "Remige")
        environment = escape(self.config.get_str("APP_ENV", "local"))
        message = Message(
            to=args.address,
            subject=args.subject or f"Test email from {app_name}",
            html=(
                f"<p>If you are reading this email, sending from <strong>{escape(app_name)}</strong> "
                "works.</p>"
                f"<p>Environment: {environment}. Transport: {escape(self.mailer.transport.describe())}.</p>"
            ),
            tags=["mail:test"],
        )
        print(f"Sending to {args.address} with {self.mailer.transport.describe()}...")
        sent = self.mailer.send(message)
        if sent is None:
            print("Not sent: a MailSending listener stopped it.")
            return 1
        if isinstance(self.mailer.transport, LogTransport | FileTransport):
            print("Done, but it did not really leave: to send it, set MAIL_DRIVER=smtp.")
        else:
            print("Sent. If it does not arrive, check the spam folder too.")
        if self.mailer.to_override:
            print(f"MAIL_TO_OVERRIDE is on: it went to {', '.join(str(a) for a in self.mailer.to_override)}.")
        print(f"Message-ID: {sent.message_id}")
        return 0


MAIL_COMMANDS: tuple[type[Command], ...] = (MailTestCommand,)
