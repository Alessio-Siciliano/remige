"""Signer: signed and timed tokens, purposes and key rotation."""

from __future__ import annotations

from datetime import timedelta

import pytest

from remige.modules.security import BadSignature, Keys, SignatureExpired, Signer

KEY = "the-k-key-for-tests-0123456789-abcdef"
OTHER = "the-a-key-for-tests-0123456789-abcdef"


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def signer(clock: Clock) -> Signer:
    return Signer(Keys(KEY), clock=clock)


def test_signs_and_reads_back(signer: Signer) -> None:
    token = signer.sign("ada@example.com", purpose="confirm-email")
    assert token.count(".") == 2
    assert signer.unsign(token, purpose="confirm-email") == "ada@example.com"


def test_json_data(signer: Signer) -> None:
    data = {"id": 7, "roles": ["admin"], "name": "Àda"}
    assert signer.loads(signer.dumps(data, purpose="invite"), purpose="invite") == data


def test_signed_does_not_mean_secret(signer: Signer) -> None:
    import base64

    body = signer.dumps({"id": 7}, purpose="invite").split(".")[0]
    assert base64.urlsafe_b64decode(body + "==") == b'{"id":7}'


def test_another_purpose_is_not_valid(signer: Signer) -> None:
    token = signer.dumps({"id": 7}, purpose="confirm-email")
    with pytest.raises(BadSignature, match="Invalid signature."):
        signer.loads(token, purpose="reset-password")


def test_purpose_is_required(signer: Signer) -> None:
    with pytest.raises(ValueError, match="A purpose is needed: what the token is for"):
        signer.sign("x", purpose="")
    with pytest.raises(ValueError, match="A purpose is needed"):
        signer.unsign("a.b.c", purpose="")


def test_changed_or_forged(signer: Signer) -> None:
    token = signer.dumps({"id": 7}, purpose="invite")
    body, expires, mac = token.split(".")
    other_body = signer.dumps({"id": 1}, purpose="invite").split(".")[0]
    for forged in (
        f"{other_body}.{expires}.{mac}",
        f"{body}.9999999999.{mac}",
        f"{body}.{expires}.{mac[:-2]}AA",
        f"{body}.{expires}",
        "",
        "a.b.c.d",
    ):
        with pytest.raises(BadSignature):
            signer.loads(forged, purpose="invite")
    with pytest.raises(BadSignature, match="Invalid token."):
        signer.loads("a.b.c.d", purpose="invite")


def test_characters_we_never_write_are_an_invalid_token(signer: Signer) -> None:
    # a token from a URL may contain anything: always BadSignature, never TypeError (a 500)
    token = signer.dumps({"id": 7}, purpose="invite", expires_in=60)
    body, expires, mac = token.split(".")
    for forged in (
        f"{body}.{expires}.{mac[:-1]}\u00e9",  # outside ASCII in the signature
        f"{body}\u00e9.{expires}.{mac}",
        f"{body}.{expires[:-1]}١.{mac}",  # an Arabic digit: int() would read it
        f"{body}\x00.{expires}.{mac}",  # NUL: the base64 decoder would skip it
        f"{body}=.{expires}.{mac}",  # padding
        f"{body.replace('-', '+')}+.{expires}.{mac}",  # the other base64 alphabet
        f" {token}",
        f"{token}\n",
    ):
        with pytest.raises(BadSignature, match="Invalid token."):
            signer.loads(forged, purpose="invite")


def test_purpose_without_nul(signer: Signer) -> None:
    # NUL separates the purpose from the token in what is signed
    with pytest.raises(ValueError, match="The purpose can't contain the NUL character."):
        signer.sign("x", purpose="invite\x00")
    with pytest.raises(ValueError, match="The purpose can't contain the NUL character."):
        signer.unsign(signer.sign("x", purpose="invite"), purpose="invite\x00")


def test_another_key_is_not_valid(signer: Signer, clock: Clock) -> None:
    token = Signer(Keys(OTHER), clock=clock).sign("x", purpose="p")
    with pytest.raises(BadSignature):
        signer.unsign(token, purpose="p")


@pytest.mark.parametrize("duration", [3600, 3600.0, timedelta(hours=1)])
def test_expiry(signer: Signer, clock: Clock, duration: float | timedelta) -> None:
    token = signer.sign("x", purpose="reset-password", expires_in=duration)
    clock.now += 3599
    assert signer.unsign(token, purpose="reset-password") == "x"
    clock.now += 1
    with pytest.raises(SignatureExpired, match="Token expired."):
        signer.unsign(token, purpose="reset-password")


def test_expired_is_also_an_invalid_signature(signer: Signer, clock: Clock) -> None:
    token = signer.sign("x", purpose="p", expires_in=-1)
    with pytest.raises(BadSignature):  # a single except is enough for both
        signer.unsign(token, purpose="p")


def test_without_expiry_it_is_valid_forever(signer: Signer, clock: Clock) -> None:
    token = signer.sign("x", purpose="p")
    clock.now += 10 * 365 * 86400
    assert signer.unsign(token, purpose="p") == "x"


def test_key_rotation(clock: Clock) -> None:
    old = Signer(Keys(OTHER), clock=clock)
    old_token = old.sign("x", purpose="p")
    new = Signer(Keys(KEY, previous=(OTHER,)), clock=clock)
    assert new.unsign(old_token, purpose="p") == "x"  # the old one is valid for reading
    new_token = new.sign("x", purpose="p")
    assert Signer(Keys(KEY), clock=clock).unsign(new_token, purpose="p") == "x"  # signs with the new one
    with pytest.raises(BadSignature):
        old.unsign(new_token, purpose="p")
