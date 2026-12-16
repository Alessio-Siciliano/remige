"""The addresses: Address and parse_addresses."""

from __future__ import annotations

import pytest

from remige.modules.mail import Address, InvalidMessage
from remige.modules.mail.address import parse_addresses


def test_a_plain_address_and_one_with_a_name() -> None:
    assert Address("ada@example.com") == Address("ada@example.com", "")
    ada = Address("  ada@example.com ", " Ada Lovelace ")
    assert (ada.email, ada.name, str(ada)) == (
        "ada@example.com",
        "Ada Lovelace",
        "Ada Lovelace <ada@example.com>",
    )
    assert str(Address("a@x.com", "Lovelace, Ada")) == '"Lovelace, Ada" <a@x.com>'
    assert str(Address("a@x.com", 'The "boss"')) == '"The \\"boss\\"" <a@x.com>'


def test_the_domain_becomes_lowercase_and_punycode_when_sending() -> None:
    bob = Address("Bob@Caffè.IT")
    assert bob.email == "Bob@caffè.it"  # the part before the @ stays as it is
    assert bob.domain == "caffè.it"
    assert bob.ascii_email == "Bob@xn--caff-8oa.it"
    assert Address("root@localhost").ascii_email == "root@localhost"


@pytest.mark.parametrize(
    ("email", "error"),
    [
        ("", "Empty"),
        ("ada", "the @ or one of the two parts is missing"),
        ("@example.com", "the @ or one of the two parts is missing"),
        ("ada@", "the @ or one of the two parts is missing"),
        ("a da@example.com", "before the @"),
        (".ada@example.com", "before the @"),
        ("ada.@example.com", "before the @"),
        ("a..da@example.com", "before the @"),
        ("àda@example.com", "accented letters before the @"),
        ("ada@-example.com", "domain"),
        ("ada@example..com", "domain"),
        ("ada@example.com.", "domain"),
        ("ada@exa_mple.com", "domain"),
    ],
)
def test_invalid_addresses(email: str, error: str) -> None:
    with pytest.raises(InvalidMessage, match=error):
        Address(email)


def test_invalid_names() -> None:
    with pytest.raises(InvalidMessage, match="cannot contain line breaks"):
        Address("ada@example.com", "Ada\nBcc: everyone@example.com")
    with pytest.raises(InvalidMessage, match="must be a string"):
        Address("ada@example.com", 7)  # type: ignore[arg-type]
    with pytest.raises(InvalidMessage, match="Empty or invalid"):
        Address(None)  # type: ignore[arg-type]


def test_a_domain_idna_does_not_accept() -> None:
    with pytest.raises(InvalidMessage, match="domain"):
        Address("ada@" + "a" * 64 + ".com")


def test_parse_a_single_address() -> None:
    assert Address.parse("Ada <ada@example.com>") == Address("ada@example.com", "Ada")
    ada = Address("ada@example.com")
    assert Address.parse(ada) is ada
    with pytest.raises(InvalidMessage, match="Expected one address, not 2"):
        Address.parse("ada@example.com, bob@example.com")


def test_parse_addresses_accepts_strings_lists_and_address() -> None:
    assert parse_addresses(None, "to") == ()
    assert parse_addresses("ada@example.com, Bob <bob@example.com>", "to") == (
        Address("ada@example.com"),
        Address("bob@example.com", "Bob"),
    )
    assert parse_addresses(["ada@example.com", Address("bob@example.com")], "cc") == (
        Address("ada@example.com"),
        Address("bob@example.com"),
    )
    assert parse_addresses(('"Lovelace, Ada" <a@x.com>',), "to") == (Address("a@x.com", "Lovelace, Ada"),)


def test_parse_addresses_errors() -> None:
    with pytest.raises(InvalidMessage, match="put a name containing a comma in quotes"):
        parse_addresses("Lovelace, Ada <a@x.com>", "to")
    with pytest.raises(InvalidMessage, match=r"to: .* is not an email address"):
        parse_addresses([7], "to")  # type: ignore[list-item]
    with pytest.raises(InvalidMessage, match="expected an address or a list"):
        parse_addresses(b"ada@example.com", "to")  # type: ignore[arg-type]
    with pytest.raises(InvalidMessage, match="expected an address or a list"):
        parse_addresses(7, "to")  # type: ignore[arg-type]
    with pytest.raises(InvalidMessage, match="cannot contain line breaks"):
        parse_addresses("ada@example.com\r\nBcc: x@y.com", "to")
    with pytest.raises(InvalidMessage, match="bcc: empty address"):
        parse_addresses("  ", "bcc")
    with pytest.raises(InvalidMessage, match="is not a valid email address"):
        parse_addresses("<>", "to")
    with pytest.raises(InvalidMessage, match="the @ or one of the two parts is missing"):
        parse_addresses("ada", "to")
