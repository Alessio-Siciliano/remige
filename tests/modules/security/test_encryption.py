from __future__ import annotations

import builtins
from typing import Any

import pytest

from remige.exceptions import ConfigError
from remige.modules.security import DecryptionError, Encrypter, Keys

CHIAVE = "k" * 40
ALTRA = "a" * 40

encrypter = Encrypter(Keys(CHIAVE))


def test_cifra_e_decifra() -> None:
    cifrato = encrypter.encrypt("sk_live_123 è segreto")
    assert "sk_live" not in cifrato
    assert encrypter.decrypt(cifrato) == "sk_live_123 è segreto"


def test_ogni_volta_diverso() -> None:
    assert encrypter.encrypt("uguale") != encrypter.encrypt("uguale")


def test_dati_json() -> None:
    dati = {"token": "abc", "scade": 1800000000}
    assert encrypter.decrypt_json(encrypter.encrypt_json(dati)) == dati


def test_modificato() -> None:
    cifrato = encrypter.encrypt("segreto")
    cambiato = cifrato[:-2] + ("AA" if not cifrato.endswith("AA") else "BB")
    with pytest.raises(DecryptionError, match="Impossibile decifrare"):
        encrypter.decrypt(cambiato)


@pytest.mark.parametrize("testo", ["", "corto", "non base64 è", "a"])
def test_non_valido(testo: str) -> None:
    with pytest.raises(DecryptionError, match="Testo cifrato non valido"):
        encrypter.decrypt(testo)


def test_rotazione_della_chiave() -> None:
    vecchio = Encrypter(Keys(ALTRA)).encrypt("segreto")
    nuovo = Encrypter(Keys(CHIAVE, previous=(ALTRA,)))
    assert nuovo.decrypt(vecchio) == "segreto"
    with pytest.raises(DecryptionError):
        encrypter.decrypt(vecchio)


def test_chiavi_diverse_per_firmare_e_cifrare() -> None:
    keys = Keys(CHIAVE)
    assert keys.derive("remige:firma") != keys.derive("remige:cifratura")


def test_senza_cryptography(monkeypatch: pytest.MonkeyPatch) -> None:
    importa = builtins.__import__

    def senza(name: str, *args: Any, **kwargs: Any) -> Any:
        if name.startswith("cryptography"):
            raise ImportError(name)
        return importa(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", senza)
    with pytest.raises(ConfigError, match=r'Encrypter usa cryptography: pip install "remige\[crypto\]"\.'):
        Encrypter(Keys(CHIAVE))
