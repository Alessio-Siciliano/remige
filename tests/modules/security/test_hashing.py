from __future__ import annotations

import pytest

from remige.exceptions import ConfigError
from remige.modules.security import Hasher

# il costo minimo: i test restano veloci
hasher = Hasher(n=1024)


def test_hash_e_verify() -> None:
    salvata = hasher.hash("cavallo-batteria-graffetta")
    assert salvata.startswith("$scrypt$n=1024,r=8,p=1$")
    assert hasher.verify("cavallo-batteria-graffetta", salvata)
    assert not hasher.verify("cavallo-batteria-graffettA", salvata)
    assert not hasher.verify("", salvata)


def test_ogni_hash_e_diverso() -> None:
    assert hasher.hash("uguale") != hasher.hash("uguale")


def test_password_con_accenti_e_simboli() -> None:
    salvata = hasher.hash("però è €uro 🔑")
    assert hasher.verify("però è €uro 🔑", salvata)
    assert not hasher.verify("pero e euro", salvata)


def test_utente_che_non_esiste(monkeypatch: pytest.MonkeyPatch) -> None:
    """Con None si calcola comunque un hash: lo stesso tempo di un utente vero."""
    calcolati: list[str] = []
    originale = Hasher.hash

    def conta(self: Hasher, password: str) -> str:
        calcolati.append(password)
        return originale(self, password)

    monkeypatch.setattr(Hasher, "hash", conta)
    assert hasher.verify("qualcosa", None) is False
    assert calcolati == ["qualcosa"]


def test_verifica_con_i_parametri_salvati() -> None:
    """Una password salvata con altri parametri si verifica lo stesso, e va ricalcolata."""
    vecchia = Hasher(n=2048).hash("segreta")
    assert hasher.verify("segreta", vecchia)
    assert hasher.needs_rehash(vecchia)
    assert not hasher.needs_rehash(hasher.hash("segreta"))
    assert Hasher(n=1024, r=4).needs_rehash(hasher.hash("segreta"))


@pytest.mark.parametrize(
    "salvata",
    [
        "",
        "segreta",
        "$2b$12$abcdefghijklmnopqrstuv",  # bcrypt
        "$scrypt$n=1024,r=8,p=1$sale",
        "$scrypt$n=1024,r=8,p=1$sa le$hash",
    ],
)
def test_hash_non_di_remige(salvata: str) -> None:
    with pytest.raises(ValueError, match=r"Non è un hash di password di Remige \(\$scrypt\$\.\.\.\)\."):
        hasher.verify("segreta", salvata)
    with pytest.raises(ValueError):
        hasher.needs_rehash(salvata)


@pytest.mark.parametrize(
    "parametri", ["n=1000,r=8,p=1", "n=2097152,r=8,p=1", "n=1,r=8,p=1", "n=1024,r=0,p=1", "n=1024,r=8,p=17"]
)
def test_parametri_non_validi(parametri: str) -> None:
    with pytest.raises(ValueError, match="parametri non validi"):
        hasher.verify("segreta", f"$scrypt${parametri}$c2FsZQ$aGFzaA")


@pytest.mark.parametrize("n", [512, 1000, 3000, 2**21])
def test_costo_non_valido(n: int) -> None:
    with pytest.raises(
        ConfigError, match=f"HASH_SCRYPT_N deve essere una potenza di 2 tra 1024 e 1048576, non {n}"
    ):
        Hasher(n=n)


def test_default() -> None:
    default = Hasher()
    assert (default.n, default.r, default.p) == (16384, 8, 1)
