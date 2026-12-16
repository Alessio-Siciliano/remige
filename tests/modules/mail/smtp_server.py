"""A fake SMTP server, in the tests' process: no real services, but smtplib really speaks SMTP.

It receives emails in memory (:attr:`FakeSmtpServer.messages`) and can reply with the errors the
tests need: a refused recipient, a sender not allowed, a busy server.
"""

from __future__ import annotations

import socketserver
import threading
from dataclasses import dataclass, field
from email import message_from_bytes, policy
from email.message import EmailMessage


@dataclass
class Received:
    """An email that reached the server: the envelope (sender and recipients) and the MIME text."""

    sender: str
    recipients: list[str]
    data: bytes

    @property
    def email(self) -> EmailMessage:
        parsed = message_from_bytes(self.data, policy=policy.default)
        assert isinstance(parsed, EmailMessage)
        return parsed


@dataclass
class FakeSmtpServer:
    """The server: :meth:`start`, then ``host`` and ``port`` to connect, and :meth:`stop`."""

    messages: list[Received] = field(default_factory=list)
    commands: list[str] = field(default_factory=list)
    connections: int = 0
    #: recipient → (code, text) to refuse it.
    reject_rcpt: dict[str, tuple[int, str]] = field(default_factory=dict)
    reject_mail: tuple[int, str] | None = None
    reject_data: tuple[int, str] | None = None
    noop: tuple[int, str] = (250, "OK")
    #: closes the connection after each accepted email, like a server that closes it when idle.
    hang_up: bool = False
    host: str = "127.0.0.1"
    port: int = 0

    def start(self) -> FakeSmtpServer:
        self._server = _Server((self.host, 0), _Handler)
        self._server.fake = self
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, args=(0.01,), daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join()


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True
    fake: FakeSmtpServer


class _Handler(socketserver.StreamRequestHandler):
    server: _Server

    def reply(self, code: int, *lines: str) -> None:
        text = lines or ("OK",)
        for index, line in enumerate(text):
            separator = " " if index == len(text) - 1 else "-"
            self.wfile.write(f"{code}{separator}{line}\r\n".encode())

    def handle(self) -> None:
        fake = self.server.fake
        fake.connections += 1
        self.reply(220, "fake smtp ready")
        sender: str | None = None
        recipients: list[str] = []
        while True:
            line = self.rfile.readline()
            if not line:
                return
            command = line.decode("utf-8", "replace").rstrip("\r\n")
            fake.commands.append(command)
            verb = command[:4].upper()
            if verb == "EHLO":
                self.reply(250, "fake-smtp", "8BITMIME", "SIZE 10000000")
            elif verb == "HELO":
                self.reply(250, "fake-smtp")
            elif verb == "MAIL":
                if fake.reject_mail:
                    self.reply(*fake.reject_mail)
                    continue
                sender = _address(command)
                recipients = []
                self.reply(250)
            elif verb == "RCPT":
                address = _address(command)
                if address in fake.reject_rcpt:
                    self.reply(*fake.reject_rcpt[address])
                    continue
                recipients.append(address)
                self.reply(250)
            elif verb == "DATA":
                if sender is None or not recipients:
                    self.reply(503, "MAIL and RCPT first")
                    continue
                self.reply(354, "go ahead, end with .")
                data = self._data()
                if fake.reject_data:
                    self.reply(*fake.reject_data)
                else:
                    fake.messages.append(Received(sender, recipients, data))
                    self.reply(250, "accepted")
                    if fake.hang_up:
                        return
                sender, recipients = None, []
            elif verb == "RSET":
                sender, recipients = None, []
                self.reply(250)
            elif verb == "NOOP":
                self.reply(*fake.noop)
            elif verb == "QUIT":
                self.reply(221, "bye")
                return
            else:
                self.reply(502, "unknown command")

    def _data(self) -> bytes:
        lines: list[bytes] = []
        while True:
            line = self.rfile.readline()
            if line in (b".\r\n", b""):
                break
            lines.append(line[1:] if line.startswith(b"..") else line)
        return b"".join(lines)


def _address(command: str) -> str:
    start, end = command.find("<"), command.find(">")
    return command[start + 1 : end]
