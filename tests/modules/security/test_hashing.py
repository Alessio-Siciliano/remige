"""Hasher: password hashes with scrypt, their parameters and their checks."""

from __future__ import annotations

import pytest

from remige.exceptions import ConfigError
from remige.modules.security import Hasher

# the minimum cost: the tests stay fast
hasher = Hasher(n=1024)


def test_hash_and_verify() -> None:
    stored = hasher.hash("correct-horse-battery-staple")
    assert stored.startswith("$scrypt$n=1024,r=8,p=5$")
    assert hasher.verify("correct-horse-battery-staple", stored)
    assert not hasher.verify("correct-horse-battery-staplE", stored)
    assert not hasher.verify("", stored)


def test_every_hash_is_different() -> None:
    assert hasher.hash("same") != hasher.hash("same")


def test_password_with_accents_and_symbols() -> None:
    stored = hasher.hash("naïve café €uro 🔑")
    assert hasher.verify("naïve café €uro 🔑", stored)
    assert not hasher.verify("naive cafe euro", stored)


def test_password_with_half_a_surrogate_pair() -> None:
    # "\ud800" can come from JSON ('"\\ud800"'): it's a wrong password, not an error (a 500)
    stored = hasher.hash("secret")
    assert not hasher.verify("\ud800", stored)
    assert not hasher.verify("\ud800", None)  # the same answer for a user that doesn't exist
    assert hasher.verify("a\udfffb", hasher.hash("a\udfffb"))


def test_the_bytes_of_a_password_did_not_change() -> None:
    # a hash made before surrogatepass still verifies: for valid text the bytes are the same
    stored = "$scrypt$n=1024,r=8,p=1$c2FsdC1zYWx0LXNhbHQtcw$N-ETXH7VXoLrmqGuel-IMsYMzqtLuGC8dBm9whzaHQE"
    assert hasher.verify("naïve café €uro 🔑", stored)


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
        "$scrypt$n=1024,r=8,p=1$c2FsZQ$aGFzaA\n",  # a newline after the hash
    ],
)
def test_hash_not_from_remige(stored: str) -> None:
    with pytest.raises(ValueError, match=r"Not a Remige password hash \(\$scrypt\$\.\.\.\)\."):
        hasher.verify("secret", stored)
    with pytest.raises(ValueError):
        hasher.needs_rehash(stored)


@pytest.mark.parametrize(
    "parameters",
    [
        "n=1000,r=8,p=1",
        "n=1,r=8,p=1",
        "n=1024,r=0,p=1",
        "n=1024,r=8,p=17",
        "n=524288,r=8,p=1",  # 512 MiB
        "n=1048576,r=64,p=16",  # 8 GiB: a forged hash in the database
    ],
)
def test_invalid_parameters(parameters: str) -> None:
    with pytest.raises(ValueError, match="Password hash with invalid parameters."):
        hasher.verify("secret", f"$scrypt${parameters}$c2FsZQ$aGFzaA")


def test_the_most_memory_is_accepted() -> None:
    assert Hasher(n=2**18).n == 2**18  # 256 MiB, with r=8
    assert Hasher(n=2**21, r=1).n == 2**21  # 256 MiB too


@pytest.mark.parametrize("n", [512, 1000, 3000, 2**19])
def test_invalid_cost(n: int) -> None:
    with pytest.raises(
        ConfigError, match=f"HASH_SCRYPT_N must be a power of 2 between 1024 and 262144, not {n}."
    ):
        Hasher(n=n)


@pytest.mark.parametrize(("r", "p"), [(0, 1), (65, 1), (8, 0), (8, 17)])
def test_invalid_block_size_or_parallelism(r: int, p: int) -> None:
    with pytest.raises(
        ConfigError, match=f"scrypt needs r between 1 and 64 and p between 1 and 16, not r={r}, p={p}."
    ):
        Hasher(n=1024, r=r, p=p)


def test_default() -> None:
    # one of OWASP's settings: as strong as n=2**17 with p=1, with 16 MiB instead of 128
    default = Hasher()
    assert (default.n, default.r, default.p) == (16384, 8, 5)


def test_the_hashes_of_the_old_default_are_rehashed() -> None:
    old = Hasher(n=1024, p=1).hash("secret")  # before, p was 1
    assert hasher.verify("secret", old)
    assert hasher.needs_rehash(old)
