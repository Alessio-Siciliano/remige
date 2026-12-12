"""Gli indirizzi email: :class:`Address`, con un nome facoltativo, controllato quando lo crei."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from email.utils import getaddresses

from .errors import InvalidMessage

#: i caratteri ammessi nella parte prima della @ senza virgolette (RFC 5322, "atext" e punti).
_LOCAL = re.compile(r"^[A-Za-z0-9!#$%&'*+/=?^_`{|}~.-]+$")
#: un'etichetta di dominio in ASCII (anche già in punycode, ``xn--...``).
_LABEL = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")

type Addresses = str | Address | Sequence[str | Address] | None
"""Quello che accettano ``to``, ``cc``, ``bcc`` e ``reply_to``: un indirizzo, una lista, o niente."""


@dataclass(frozen=True)
class Address:
    """Un indirizzo email, con un nome facoltativo: ``Address("ada@example.com", "Ada Lovelace")``.

    Di solito non serve crearlo a mano: ``Message`` accetta anche i testi
    (``"Ada Lovelace <ada@example.com>"``) e li trasforma in ``Address``.

    Il controllo avviene subito: un indirizzo senza ``@``, con spazi o con un dominio non valido
    dà :class:`InvalidMessage`. I domini con lettere accentate (``caffè.it``) vanno bene: all'invio
    diventano ``xn--caff-...`` (punycode), come vuole il protocollo.
    """

    email: str
    name: str = ""

    def __post_init__(self) -> None:
        email = self.email.strip() if isinstance(self.email, str) else self.email
        if not isinstance(email, str) or not email:
            raise InvalidMessage(f"Indirizzo email vuoto o non valido: {self.email!r}.")
        if not isinstance(self.name, str):
            raise InvalidMessage(f"Il nome di {email} dev'essere un testo, non {self.name!r}.")
        if any(char in self.name for char in "\r\n\0"):
            raise InvalidMessage(f"Il nome di {email} non può andare a capo.")
        local, at, domain = email.rpartition("@")
        if not at or not local or not domain:
            raise InvalidMessage(f"'{email}' non è un indirizzo email: manca la @ o una delle due parti.")
        if not local.isascii():
            raise InvalidMessage(
                f"'{email}': lettere accentate prima della @ non sono supportate (pochissimi server le "
                "accettano). Nel dominio invece vanno bene, es. mario@caffè.it."
            )
        if not _LOCAL.match(local) or local.startswith(".") or local.endswith(".") or ".." in local:
            raise InvalidMessage(
                f"'{email}' non è un indirizzo email valido: controlla la parte prima della @."
            )
        object.__setattr__(self, "email", f"{local}@{_domain(domain, email)}")
        object.__setattr__(self, "name", self.name.strip())

    @property
    def domain(self) -> str:
        """Il dominio, com'è stato scritto (``caffè.it``)."""
        return self.email.rpartition("@")[2]

    @property
    def ascii_email(self) -> str:
        """L'indirizzo da usare nel protocollo: il dominio in punycode (``mario@xn--caff-6na.it``)."""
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
        """Un solo indirizzo, da un testo (``"Ada <ada@example.com>"``) o da un ``Address``."""
        addresses = parse_addresses(value, "indirizzo")
        if len(addresses) != 1:
            raise InvalidMessage(f"Serve un solo indirizzo, non {len(addresses)}: {value!r}.")
        return addresses[0]


def parse_addresses(value: Addresses, field: str) -> tuple[Address, ...]:
    """Normalizza ``to``, ``cc``, ``bcc`` o ``reply_to`` in una tupla di :class:`Address`.

    Un testo può contenerne più d'uno, separati da virgole: ``"ada@example.com, bob@example.com"``.
    ``field`` è il nome del campo, per i messaggi di errore.
    """
    if value is None:
        return ()
    items: Sequence[object] = [value] if isinstance(value, str | Address) else value
    if isinstance(items, bytes | bytearray) or not isinstance(items, Sequence):
        raise InvalidMessage(f"{field}: serve un indirizzo o una lista di indirizzi, non {value!r}.")
    found: list[Address] = []
    for item in items:
        if isinstance(item, Address):
            found.append(item)
        elif isinstance(item, str):
            found.extend(_from_text(item, field))
        else:
            raise InvalidMessage(f"{field}: {item!r} non è un indirizzo email.")
    return tuple(found)


def _from_text(text: str, field: str) -> list[Address]:
    if any(char in text for char in "\r\n\0"):
        raise InvalidMessage(f"{field}: un indirizzo non può andare a capo: {text!r}.")
    if not text.strip():
        raise InvalidMessage(f"{field}: indirizzo vuoto.")
    pairs = getaddresses([text])
    if not pairs or any(not email for _, email in pairs):
        raise InvalidMessage(f"{field}: '{text}' non è un indirizzo email valido.")
    try:
        return [Address(email, name) for name, email in pairs]
    except InvalidMessage as exc:
        if "," in text and len(pairs) > 1:
            raise InvalidMessage(
                f"{exc} La virgola separa gli indirizzi: un nome con la virgola va tra virgolette, "
                'es. "Rossi, Mario" <mario@example.com>.'
            ) from None
        raise


def _domain(domain: str, email: str) -> str:
    try:
        ascii_domain = domain.encode("idna").decode("ascii")
    except UnicodeError:
        raise InvalidMessage(f"'{email}': il dominio '{domain}' non è valido.") from None
    if not all(_LABEL.match(label) for label in ascii_domain.split(".")):
        raise InvalidMessage(f"'{email}': il dominio '{domain}' non è valido.")
    return domain.lower()
