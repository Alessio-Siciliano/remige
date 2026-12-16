"""Hasher: password hashes with scrypt, their parameters and their checks."""

from __future__ import annotations

import pytest

from remige.exceptions import ConfigError
from remige.modules.security import Hasher

# the minimum cost: the tests stay fast
hasher = Hasher(n=1024)


def test_hash_and_verify() -> None:
    stored = hasher.hash("correct-horse-battery-staple")
    assert stored.startswith("$scrypt$n=1024,r=8,p=1$")
    assert hasher.verify("correct-horse-battery-staple", stored)
    assert not hasher.verify("correct-horse-battery-staplE", stored)
    assert not hasher.verify("", stored)


def test_every_hash_is_different() -> None:
    assert hasher.hash("same") != hasher.hash("same")


def test_password_with_accents_and_symbols() -> None:
    stored = hasher.hash("naïve café €uro 🔑")
    assert hasher.verify("naïve café €uro 🔑", stored)
    assert not hasher.verify("naive cafe euro", stored)


def test_user_that_does_not_exist(monkeypatch: pytest.MonkeyPatch) -> None:
    """With None a hash is computed anyway: the same time as a real user."""
    computed: list[str] = []
    original = Hasher.hash

    def count(self: Hasher, password: str) -> str:
        computed.append(password)
        return original(self, password)

    monkeypatch.setattr(Hasher, "hash", count)
    assert hasher.verify("something", None) is False
    assert computed == ["something"]


def test_verify_with_the_stored_parameters() -> None:
    """A password stored with other parameters verifies all the same, and needs a rehash."""
    old = Hasher(n=2048).hash("secret")
    assert hasher.verify("secret", old)
    assert hasher.needs_rehash(old)
    assert not hasher.needs_rehash(hasher.hash("secret"))
    assert Hasher(n=1024, r=4).needs_rehash(hasher.hash("secret"))


@pytest.mark.parametrize(
    "stored",
    [
        "",
        "secret",
        "$2b$12$abcdefghijklmnopqrstuv",  # bcrypt
        "$scrypt$n=1024,r=8,p=1$salt",
        "$scrypt$n=1024,r=8,p=1$sa lt$hash",
    ],
)
def test_hash_not_from_remige(stored: str) -> None:
    with pytest.raises(ValueError, match=r"Not a Remige password hash \(\$scrypt\$\.\.\.\)\."):
        hasher.verify("secret", stored)
    with pytest.raises(ValueError):
        hasher.needs_rehash(stored)


@pytest.mark.parametrize(
    "parameters", ["n=1000,r=8,p=1", "n=2097152,r=8,p=1", "n=1,r=8,p=1", "n=1024,r=0,p=1", "n=1024,r=8,p=17"]
)
def test_invalid_parameters(parameters: str) -> None:
    with pytest.raises(ValueError, match="Password hash with invalid parameters."):
        hasher.verify("secret", f"$scrypt${parameters}$c2FsZQ$aGFzaA")


@pytest.mark.parametrize("n", [512, 1000, 3000, 2**21])
def test_invalid_cost(n: int) -> None:
    with pytest.raises(
        ConfigError, match=f"HASH_SCRYPT_N must be a power of 2 between 1024 and 1048576, not {n}."
    ):
        Hasher(n=n)


def test_default() -> None:
    default = Hasher()
    assert (default.n, default.r, default.p) == (16384, 8, 1)
