"""Email addresses: :class:`Address`, with an optional name, checked when you create it."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from email.utils import getaddresses

from .errors import InvalidMessage

#: the characters allowed before the @ without quotes (RFC 5322, "atext" and dots).
_LOCAL = re.compile(r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~.-]+")
#: a domain label in ASCII (also already in punycode, ``xn--...``).
_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")

type Addresses = str | Address | Sequence[str | Address] | None
"""What ``to``, ``cc``, ``bcc`` and ``reply_to`` accept: an address, a list, or nothing."""


@dataclass(frozen=True)
class Address:
    """An email address, with an optional name: ``Address("ada@example.com", "Ada Lovelace")``.

    Usually you don't need to create one by hand: ``Message`` also accepts strings
    (``"Ada Lovelace <ada@example.com>"``) and turns them into ``Address``.

    The check happens right away: an address without ``@``, with spaces or with an invalid domain
    raises :class:`InvalidMessage`. Domains with accented letters (``caffè.it``) are fine: when sending
    they become ``xn--caff-...`` (punycode), as the protocol requires.
    """

    email: str
    name: str = ""

    def __post_init__(self) -> None:
        email = self.email.strip() if isinstance(self.email, str) else self.email
        if not isinstance(email, str) or not email:
            raise InvalidMessage(f"Empty or invalid email address: {self.email!r}.")
        if not isinstance(self.name, str):
            raise InvalidMessage(f"The name of {email} must be a string, not {self.name!r}.")
        if any(char in self.name for char in "\r\n\0"):
            raise InvalidMessage(f"The name of {email} cannot contain line breaks.")
        local, at, domain = email.rpartition("@")
        if not at or not local or not domain:
            raise InvalidMessage(
                f"'{email}' is not an email address: the @ or one of the two parts is missing."
            )
        if not local.isascii():
            raise InvalidMessage(
                f"'{email}': accented letters before the @ are not supported (very few servers accept "
                "them). In the domain they are fine, e.g. mario@caffè.it."
            )
        if not _LOCAL.fullmatch(local) or local.startswith(".") or local.endswith(".") or ".." in local:
            raise InvalidMessage(f"'{email}' is not a valid email address: check the part before the @.")
        object.__setattr__(self, "email", f"{local}@{_domain(domain, email)}")
        object.__setattr__(self, "name", self.name.strip())

    @property
    def domain(self) -> str:
        """The domain, as it was written (``caffè.it``)."""
        return self.email.rpartition("@")[2]

    @property
    def ascii_email(self) -> str:
        """The address to use in the protocol: the domain in punycode (``mario@xn--caff-6na.it``)."""
        local, _, domain = self.email.rpartition("@")
        return f"{local}@{domain.encode('idna').decode('ascii')}"

    def __str__(self) -> str:
        if not self.name:
            return self.email
        name = self.name
        if re.search(r'[(),.:;<>@\[\]"\\]', name):
            name = '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'
        return f"{name} <{self.email}>"

    @classmethod
    def parse(cls, value: str | Address) -> Address:
        """A single address, from a string (``"Ada <ada@example.com>"``) or from an ``Address``."""
        addresses = parse_addresses(value, "address")
        if len(addresses) != 1:
            raise InvalidMessage(f"Expected one address, not {len(addresses)}: {value!r}.")
        return addresses[0]


def parse_addresses(value: Addresses, field: str) -> tuple[Address, ...]:
    """Normalize ``to``, ``cc``, ``bcc`` or ``reply_to`` into a tuple of :class:`Address`.

    A string can hold more than one, separated by commas: ``"ada@example.com, bob@example.com"``.
    ``field`` is the name of the field, for error messages.
    """
    if value is None:
        return ()
    items: Sequence[object] = [value] if isinstance(value, str | Address) else value
    if isinstance(items, bytes | bytearray) or not isinstance(items, Sequence):
        raise InvalidMessage(f"{field}: expected an address or a list of addresses, not {value!r}.")
    found: list[Address] = []
    for item in items:
        if isinstance(item, Address):
            found.append(item)
        elif isinstance(item, str):
            found.extend(_from_text(item, field))
        else:
            raise InvalidMessage(f"{field}: {item!r} is not an email address.")
    return tuple(found)


def _from_text(text: str, field: str) -> list[Address]:
    if any(char in text for char in "\r\n\0"):
        raise InvalidMessage(f"{field}: an address cannot contain line breaks: {text!r}.")
    if not text.strip():
        raise InvalidMessage(f"{field}: empty address.")
    pairs = getaddresses([text])
    if not pairs or any(not email for _, email in pairs):
        raise InvalidMessage(f"{field}: '{text}' is not a valid email address.")
    try:
        return [Address(email, name) for name, email in pairs]
    except InvalidMessage as exc:
        if "," in text and len(pairs) > 1:
            raise InvalidMessage(
                f"{exc} A comma separates addresses: put a name containing a comma in quotes, "
                'e.g. "Lovelace, Ada" <ada@example.com>.'
            ) from None
        raise


def _domain(domain: str, email: str) -> str:
    try:
        ascii_domain = domain.encode("idna").decode("ascii")
    except UnicodeError:
        raise InvalidMessage(f"'{email}': the domain '{domain}' is not valid.") from None
    if not all(_LABEL.fullmatch(label) for label in ascii_domain.split(".")):
        raise InvalidMessage(f"'{email}': the domain '{domain}' is not valid.")
    return domain.lower()
