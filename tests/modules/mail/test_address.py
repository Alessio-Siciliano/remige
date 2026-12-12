"""Gli indirizzi: Address e parse_addresses."""

from __future__ import annotations

import pytest

from remige.modules.mail import Address, InvalidMessage
from remige.modules.mail.address import parse_addresses


def test_un_indirizzo_semplice_e_con_il_nome() -> None:
    assert Address("ada@example.com") == Address("ada@example.com", "")
    ada = Address("  ada@example.com ", " Ada Lovelace ")
    assert (ada.email, ada.name, str(ada)) == (
        "ada@example.com",
        "Ada Lovelace",
        "Ada Lovelace <ada@example.com>",
    )
    assert str(Address("m@x.it", "Rossi, Mario")) == '"Rossi, Mario" <m@x.it>'
    assert str(Address("m@x.it", 'Il "capo"')) == '"Il \\"capo\\"" <m@x.it>'


def test_il_dominio_diventa_minuscolo_e_punycode_all_invio() -> None:
    bob = Address("Bob@Caffè.IT")
    assert bob.email == "Bob@caffè.it"  # la parte prima della @ resta com'è
    assert bob.domain == "caffè.it"
    assert bob.ascii_email == "Bob@xn--caff-8oa.it"
    assert Address("root@localhost").ascii_email == "root@localhost"


@pytest.mark.parametrize(
    ("email", "messaggio"),
    [
        ("", "vuoto"),
        ("ada", "manca la @"),
        ("@example.com", "manca la @"),
        ("ada@", "manca la @"),
        ("a da@example.com", "prima della @"),
        (".ada@example.com", "prima della @"),
        ("ada.@example.com", "prima della @"),
        ("a..da@example.com", "prima della @"),
        ("àda@example.com", "lettere accentate prima della @"),
        ("ada@-example.com", "dominio"),
        ("ada@example..com", "dominio"),
        ("ada@example.com.", "dominio"),
        ("ada@exa_mple.com", "dominio"),
    ],
)
def test_indirizzi_non_validi(email: str, messaggio: str) -> None:
    with pytest.raises(InvalidMessage, match=messaggio):
        Address(email)


def test_nomi_non_validi() -> None:
    with pytest.raises(InvalidMessage, match="andare a capo"):
        Address("ada@example.com", "Ada\nBcc: tutti@example.com")
    with pytest.raises(InvalidMessage, match="dev'essere un testo"):
        Address("ada@example.com", 7)  # type: ignore[arg-type]
    with pytest.raises(InvalidMessage, match="vuoto o non valido"):
        Address(None)  # type: ignore[arg-type]


def test_un_dominio_che_idna_non_accetta() -> None:
    with pytest.raises(InvalidMessage, match="dominio"):
        Address("ada@" + "a" * 64 + ".com")


def test_parse_un_solo_indirizzo() -> None:
    assert Address.parse("Ada <ada@example.com>") == Address("ada@example.com", "Ada")
    ada = Address("ada@example.com")
    assert Address.parse(ada) is ada
    with pytest.raises(InvalidMessage, match="un solo indirizzo, non 2"):
        Address.parse("ada@example.com, bob@example.com")


def test_parse_addresses_accetta_testi_liste_e_address() -> None:
    assert parse_addresses(None, "to") == ()
    assert parse_addresses("ada@example.com, Bob <bob@example.com>", "to") == (
        Address("ada@example.com"),
        Address("bob@example.com", "Bob"),
    )
    assert parse_addresses(["ada@example.com", Address("bob@example.com")], "cc") == (
        Address("ada@example.com"),
        Address("bob@example.com"),
    )
    assert parse_addresses(('"Rossi, Mario" <m@x.it>',), "to") == (Address("m@x.it", "Rossi, Mario"),)


def test_parse_addresses_errori() -> None:
    with pytest.raises(InvalidMessage, match="un nome con la virgola va tra virgolette"):
        parse_addresses("Rossi, Mario <m@x.it>", "to")
    with pytest.raises(InvalidMessage, match=r"to: .* non è un indirizzo email"):
        parse_addresses([7], "to")  # type: ignore[list-item]
    with pytest.raises(InvalidMessage, match="serve un indirizzo o una lista"):
        parse_addresses(b"ada@example.com", "to")  # type: ignore[arg-type]
    with pytest.raises(InvalidMessage, match="serve un indirizzo o una lista"):
        parse_addresses(7, "to")  # type: ignore[arg-type]
    with pytest.raises(InvalidMessage, match="andare a capo"):
        parse_addresses("ada@example.com\r\nBcc: x@y.it", "to")
    with pytest.raises(InvalidMessage, match="indirizzo vuoto"):
        parse_addresses("  ", "bcc")
    with pytest.raises(InvalidMessage, match="non è un indirizzo email valido"):
        parse_addresses("<>", "to")
    with pytest.raises(InvalidMessage, match="manca la @"):
        parse_addresses("ada", "to")
